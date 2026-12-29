# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Agent push path (audit gap): the report endpoint must apply the same
consecutive-fails damping as the scheduler path — including the
"(failure n/m)" suppression suffix that the inline copy used to lack."""

import json
import logging
import time
from contextlib import contextmanager
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.check_engine import NOT_COLLECTED
from app.core.auth import require_agent, require_internal
from app.core.database import get_db
from app.core.time import utcnow_naive
from app.exception_scope import exception_state
from app.models import (
    MonitorAlertRule,
    MonitorCheck,
    MonitorException,
    MonitorHostFacts,
    MonitorObjectState,
    MonitorState,
)

from ._helpers import server_skip, standing_skip


@pytest.fixture()
def client_db(monkeypatch, db_engine):
    """TestClient against the real app on `db_engine`, auth bypassed and
    VictoriaMetrics writes stubbed out."""
    from app.core import victoria as victoria_mod
    from app.main import app

    factory = sessionmaker(bind=db_engine, autoflush=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_agent] = lambda: "srv-1"
    # Background alert dispatch opens its own session via database.SessionLocal;
    # point it at the same database so post-response tasks hit the test DB.
    import app.core.database as database_mod

    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(victoria_mod.victoria, "write", lambda lines: None)
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    yield TestClient(app), factory

    app.dependency_overrides.clear()


def _add_resources_check(factory, consecutive_fails: int, consecutive_oks: int = 2) -> str:
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-1",
                server_id="srv-1",
                name="Resources",
                check_type="agent_resources",
                config=json.dumps({"cpu_warn": 80, "cpu_crit": 95}),
                enabled=True,
                consecutive_fails=consecutive_fails,
                consecutive_oks=consecutive_oks,
            )
        )
        db.commit()
    return "chk-1"


def _report(cpu: float) -> dict:
    return {"resources": {"cpu_percent": cpu}}


def test_report_applies_consecutive_fails_damping(client_db):
    client, factory = client_db
    # consecutive_oks 1: recover on the first ok, as before the hold — this test is
    # about the fail damping; the hold has its own test below.
    _add_resources_check(factory, consecutive_fails=2, consecutive_oks=1)

    # 1st failing push: below the damping threshold -> stays ok (suppressed),
    # message carries the scheduler-path suffix.
    r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200
    assert r.json()["checksUpdated"] == 1
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert state.status == "ok"
        assert state.fail_count == 1
        assert "(failure 1/2)" in state.message

    # 2nd failing push: threshold reached -> critical.
    client.post("/agent/srv-1/report", json=_report(cpu=99))
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert state.status == "critical"
        assert state.fail_count == 2

    # Recovery push: back to ok, fail counter reset.
    client.post("/agent/srv-1/report", json=_report(cpu=5))
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert state.status == "ok"
        assert state.fail_count == 0


def test_report_holds_the_recovery_for_consecutive_oks(client_db, monkeypatch):
    # R-0424, push path: the same hold as the scheduler. A reported critical stays
    # critical on the first ok push; the recovery goes out with the second (column
    # default consecutive_oks 2). cooldown 0 as in the catch-up test below.
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)
    with factory() as db:
        db.add(
            MonitorAlertRule(
                id="r1",
                name="rule",
                channel="webhook",
                channel_config=json.dumps({"url": "https://hooks.example/x"}),
                cooldown_minutes=0,
            )
        )
        db.commit()

    from app import alerter

    dispatched: list[tuple] = []
    monkeypatch.setattr(
        alerter,
        "_dispatch",
        lambda rule, check, msg: (
            dispatched.append((check.id, msg["old_status"], msg["new_status"])) or (True, None)
        ),
    )

    assert client.post("/agent/srv-1/report", json=_report(cpu=99)).status_code == 200
    assert dispatched == [("chk-1", "ok", "critical")]

    assert client.post("/agent/srv-1/report", json=_report(cpu=5)).status_code == 200
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert (state.status, state.ok_count) == ("critical", 1)
        assert state.message.endswith(" (recovery 1/2)"), state.message
    assert len(dispatched) == 1

    assert client.post("/agent/srv-1/report", json=_report(cpu=5)).status_code == 200
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert (state.status, state.ok_count) == ("ok", 2)
        assert "recovery" not in state.message
    assert dispatched == [("chk-1", "ok", "critical"), ("chk-1", "critical", "ok")]


def test_report_rejects_foreign_server_key(client_db):
    client, _factory = client_db
    # The dependency override authenticates as srv-1; pushing for another
    # server id must be rejected (key/server binding).
    r = client.post("/agent/srv-2/report", json=_report(cpu=5))
    assert r.status_code == 403


def test_status_change_dispatches_alert_in_background(client_db, monkeypatch):
    """H6: a status change schedules the alert dispatch as a background task
    (off the request path). TestClient runs background tasks after the response,
    so the recorded dispatch proves the wiring without blocking the request."""
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)  # flips on the first fail
    with factory() as db:
        db.add(
            MonitorAlertRule(
                id="r1",
                name="rule",
                channel="webhook",
                channel_config=json.dumps({"url": "https://hooks.example/x"}),
            )
        )
        db.commit()

    from app import alerter

    dispatched: list[tuple] = []
    monkeypatch.setattr(
        alerter,
        "_dispatch",
        lambda rule, check, msg: (
            dispatched.append((check.id, msg["old_status"], msg["new_status"])) or (True, None)
        ),
    )

    r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200
    # Sent-state: the receiver-facing old status is the last REPORTED one;
    # pending/None (never reported) read as "ok" (alert-sent-state T3).
    assert dispatched == [("chk-1", "ok", "critical")]


def test_capped_limits_length_and_rejects_non_list(client_db, monkeypatch):
    # 3.76: cap array length so a huge report can't flood the service, and treat a
    # non-list (a malicious agent sending disks="x" or null) as empty rather than
    # iterating it as chars. R-0632: the handler caps with capped_objects of the
    # checkers, one limit for both paths.
    from app.checkers.agent import MAX_REPORT_ENTRIES
    from app.core import victoria as vm
    from app.routers import agent as agent_router

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))
    # The cap on the series names of a server (R-2006) is lower; this test is about the list.
    monkeypatch.setattr(agent_router, "MAX_SERIES_NAMES", 2 * MAX_REPORT_ENTRIES)

    disks = [{"mount": f"/m{i}", "fstype": "ext4", "percent": 1} for i in range(1000)]
    r = client.post("/agent/srv-1/report", json={"resources": {"disks": disks}})
    assert r.status_code == 200, r.text
    mounts = [
        line.split(",mount=", 1)[1].split(" ", 1)[0]
        for batch in writes
        for line in batch
        if line.startswith("monitor_agent_disk_percent,")
    ]
    assert mounts == [f"/m{i}" for i in range(MAX_REPORT_ENTRIES)]

    for value in (None, "string", {"a": 1}):
        writes.clear()
        report = {"resources": {"cpu_percent": 10, "disks": value, "temperatures": value}}
        r = client.post("/agent/srv-1/report", json=report)
        assert r.status_code == 200, r.text
        assert [line.rsplit(" ", 1)[0] for batch in writes for line in batch] == [
            "monitor_agent_cpu_percent,server_id=srv-1 value=10i"
        ], value


def test_malformed_report_metrics_do_not_500(client_db):
    # 4.47: a malformed metrics part (resources not a dict, a non-string tag value, a disks dict
    # instead of a list) must only cost the metrics, not 500 the whole request.
    client, _factory = client_db
    assert client.post("/agent/srv-1/report", json={"resources": []}).status_code == 200
    assert (
        client.post(
            "/agent/srv-1/report",
            json={"resources": {"temperatures": [{"sensor": 123, "temp_c": 50}]}},
        ).status_code
        == 200
    )
    assert (
        client.post("/agent/srv-1/report", json={"resources": {"disks": {"x": 1}}}).status_code
        == 200
    )


def test_report_batches_check_metrics_into_one_write(client_db, monkeypatch):
    # 5.20: per-check result metrics go through build_check_result_lines + a single victoria.write,
    # not one write_check_result POST per check.
    from app.core import victoria as victoria_mod

    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=0)
    # A second check so the test locks the N->1 property, not just "no write_check_result".
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-2",
                server_id="srv-1",
                name="Resources2",
                check_type="agent_resources",
                config=json.dumps({"cpu_warn": 80, "cpu_crit": 95}),
                enabled=True,
                consecutive_fails=0,
            )
        )
        db.commit()

    writes: list[list[str]] = []
    wcr_calls: list[dict] = []
    monkeypatch.setattr(victoria_mod.victoria, "write", lambda lines: writes.append(lines))
    monkeypatch.setattr(
        victoria_mod.victoria, "write_check_result", lambda **kw: wcr_calls.append(kw)
    )

    r = client.post("/agent/srv-1/report", json=_report(cpu=50))
    assert r.status_code == 200, r.text

    # The agent path no longer emits a per-check write_check_result POST.
    assert wcr_calls == []
    # Both checks' metrics land in exactly ONE write() batch (N checks -> 1 write), not one per check.
    check_batches = [b for b in writes if any("monitor_check_status" in line for line in b)]
    assert len(check_batches) == 1, writes
    status_lines = [line for line in check_batches[0] if "monitor_check_status" in line]
    assert len(status_lines) == 2, check_batches[0]


def _add_push_check(factory, check_id: str, check_type: str) -> None:
    with factory() as db:
        db.add(
            MonitorCheck(
                id=check_id,
                server_id="srv-1",
                name="Check",
                check_type=check_type,
                config=json.dumps({}),
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.commit()


def test_a_skipped_push_check_is_not_evaluated(client_db, monkeypatch):
    # R-1637: the push evaluates the checks that run; a skip in force keeps one out, its
    # column stays on, and it writes no status.
    from app.core import victoria as vm

    client, factory = client_db
    _add_push_check(factory, "chk-run", "system_state")
    _add_push_check(factory, "chk-skip", "system_state")
    with factory() as db:
        db.add(standing_skip("chk-skip"))
        db.commit()
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    r = client.post(
        "/agent/srv-1/report",
        json={"uptime_seconds": 3600, "system_state": {"reboot_required": True}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    assert _lines_of(writes, "chk-skip") == []
    with factory() as db:
        assert db.get(MonitorState, "chk-skip") is None
        assert db.get(MonitorState, "chk-run").status == "warning"


def test_a_window_keeps_the_checks_of_its_server_out_from_its_first_moment(client_db):
    # R-1903: the marks follow within a minute; a report before that must not rate a server
    # that is shutting down.
    client, factory = client_db
    _add_push_check(factory, "chk-run", "system_state")
    now = utcnow_naive()
    window = {"duration_kind": "once", "ends_at": now + timedelta(hours=1)}
    with factory() as db:
        db.add(server_skip("srv-1", id="later", starts_at=now + timedelta(minutes=5), **window))
        db.commit()
    body = {"uptime_seconds": 3600, "system_state": {"reboot_required": True}}

    assert client.post("/agent/srv-1/report", json=body).json()["checksUpdated"] == 1
    with factory() as db:
        db.get(MonitorException, "later").starts_at = now - timedelta(seconds=1)
        db.commit()
    assert client.post("/agent/srv-1/report", json=body).json()["checksUpdated"] == 0


def _lines_of(writes: list[list[str]], check_id: str) -> list[str]:
    """Every written line of one check, without the timestamp."""
    return [
        line.rsplit(" ", 1)[0]
        for batch in writes
        for line in batch
        if f",check_id={check_id}," in line
    ]


@pytest.mark.parametrize(
    ("check_type", "report", "status"),
    [
        pytest.param(
            "system_state",
            {"uptime_seconds": 3600, "system_state": {"reboot_required": True}},
            1,
            id="system-state-warning",
        ),
        pytest.param("system_state", {}, 0, id="system-state-not-evaluated"),
        pytest.param(
            "docker_health",
            {"docker": {"available": False, "error": "daemon_unreachable"}},
            1,
            id="docker-outage",
        ),
        # A result without even _details (metrics None): agent_resources without its block.
        pytest.param("agent_resources", {}, 3, id="resources-without-data"),
    ],
)
def test_push_check_without_measured_values_writes_its_status(
    client_db, monkeypatch, check_type, report, status
):
    # The status timeline of the desktop reads only monitor_check_status. A check whose result
    # carries no measured values wrote nothing, and its timeline stayed empty. Now it writes the
    # status point, and no duration: the push path has none, a flat 0 ms series says nothing.
    from app.core import victoria as vm

    client, factory = client_db
    _add_push_check(factory, "chk-x", check_type)
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    tags = f"check_id=chk-x,check_type={check_type},name=Check,server_id=srv-1"
    assert _lines_of(writes, "chk-x") == [f"monitor_check_status,{tags} value={status}i"]


def test_push_check_with_measured_values_writes_one_status_as_before(client_db, monkeypatch):
    # Next to a check without measured values: no second status line for either, and the
    # check with values keeps its duration and value lines. docker_health, since
    # agent_resources writes no measured values of its own (R-0633).
    from app.core import victoria as vm

    client, factory = client_db
    _add_push_check(factory, "chk-d", "docker_health")
    _add_push_check(factory, "chk-x", "system_state")
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    report = {
        "docker": {
            "available": True,
            "containers": [{"id": "abc123def456", "name": "web", "state": "running"}],
        },
        "system_state": {"oom_kills": 0},
    }
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 2
    tags = "check_id=chk-d,check_type=docker_health,name=Check,server_id=srv-1"
    assert _lines_of(writes, "chk-d") == [
        f"monitor_check_status,{tags} value=0i",
        f"monitor_check_duration_ms,{tags} value=0i",
        f"monitor_docker_ok,{tags} value=1i",
        f"monitor_docker_critical,{tags} value=0i",
        f"monitor_docker_warning,{tags} value=0i",
    ]
    tags = "check_id=chk-x,check_type=system_state,name=Check,server_id=srv-1"
    assert _lines_of(writes, "chk-x") == [f"monitor_check_status,{tags} value=0i"]


def test_cpu_and_memory_are_written_once_per_server(client_db, monkeypatch):
    # R-0633: the push handler writes CPU and RAM per server, and agent_resources wrote the
    # same names again with its check labels. Filtered by server_id, the metrics endpoint
    # returned two series of one label, and the desktop's list of current values broke on it.
    from app.core import victoria as vm

    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    r = client.post(
        "/agent/srv-1/report", json={"resources": {"cpu_percent": 50, "memory_percent": 40}}
    )
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    lines = [line.rsplit(" ", 1)[0] for batch in writes for line in batch]
    names = ("monitor_agent_cpu_percent,", "monitor_agent_memory_percent,")
    assert [line for line in lines if line.startswith(names)] == [
        "monitor_agent_cpu_percent,server_id=srv-1 value=50i",
        "monitor_agent_memory_percent,server_id=srv-1 value=40i",
    ]
    tags = "check_id=chk-1,check_type=agent_resources,name=Resources,server_id=srv-1"
    assert _lines_of(writes, "chk-1") == [f"monitor_check_status,{tags} value=0i"]


def test_swap_and_cpu_count_are_written_when_the_agent_reports_them(client_db, monkeypatch):
    # R-1076: the history divides load by cpu_count and shows swap; both came in the report
    # but only the checker read them. A host without swap reports no swap_percent (the
    # agent omits it), and then no series may appear.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    full = {"cpu_percent": 10, "swap_percent": 4.1, "load_1m": 0.5, "cpu_count": 8}
    r = client.post("/agent/srv-1/report", json={"resources": full})
    assert r.status_code == 200, r.text
    r = client.post("/agent/srv-1/report", json={"resources": {"cpu_percent": 20, "cpu_count": 2}})
    assert r.status_code == 200, r.text
    # The load grading ignores a count that is no positive integer; the series does too.
    for bad in (0, -2, 2.5):
        r = client.post("/agent/srv-1/report", json={"resources": {"cpu_count": bad}})
        assert r.status_code == 200, r.text

    lines = [line.rsplit(" ", 1)[0] for batch in writes for line in batch]
    assert [line for line in lines if line.startswith("monitor_agent_")] == [
        "monitor_agent_cpu_percent,server_id=srv-1 value=10i",
        "monitor_agent_swap_percent,server_id=srv-1 value=4.1",
        "monitor_agent_load_1m,server_id=srv-1 value=0.5",
        "monitor_agent_cpu_count,server_id=srv-1 value=8i",
        "monitor_agent_cpu_percent,server_id=srv-1 value=20i",
        "monitor_agent_cpu_count,server_id=srv-1 value=2i",
    ]


def test_network_counters_are_written_only_as_non_negative_integers(client_db, monkeypatch):
    # R-1105: byte counters since boot; the history takes their rate. A negative, fractional
    # or non-numeric value would read as a counter reset, so it writes no line.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    good = {"net_rx_bytes_total": 0, "net_tx_bytes_total": 18_000_000_000_000_000_000}
    r = client.post("/agent/srv-1/report", json={"resources": good})
    assert r.status_code == 200, r.text
    for bad in (-1, 2.5, "7", True, None):
        resources = {"net_rx_bytes_total": bad, "net_tx_bytes_total": bad}
        r = client.post("/agent/srv-1/report", json={"resources": resources})
        assert r.status_code == 200, r.text

    lines = [line.rsplit(" ", 1)[0] for batch in writes for line in batch]
    assert [line for line in lines if line.startswith("monitor_agent_net")] == [
        "monitor_agent_net_rx_bytes_total,server_id=srv-1 value=0i",
        # A uint64 beyond int64 goes in as float (format_line), not as a rejected batch.
        "monitor_agent_net_tx_bytes_total,server_id=srv-1 value=1.8e+19",
    ]


def test_resources_metrics_read_only_the_series_of_the_push_handler(client_db, monkeypatch):
    # R-0633: the series of the push handler carry no check_id; check_id="" leaves out the
    # check-labelled CPU/RAM copies the checker wrote before, which stay in VictoriaMetrics
    # until the retention ends. The status timeline still reads by check_id.
    from app.core import victoria as vm
    from app.main import app

    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)
    app.dependency_overrides[require_internal] = lambda: None
    queries: list[str] = []

    def fake_query_range(query, start, end, step):
        queries.append(query)
        return {"data": {"result": []}}

    monkeypatch.setattr(vm.victoria, "query_range", fake_query_range)

    r = client.get("/checks/chk-1/metrics")
    assert r.status_code == 200, r.text
    assert queries == [
        '{__name__=~"monitor_agent_cpu_percent_value|monitor_agent_memory_percent_value",'
        'server_id="srv-1",check_id=""}',
        '{__name__=~"monitor_agent_(disk_percent|temp).*_value",server_id="srv-1",check_id=""}',
        'monitor_check_status_value{check_id="chk-1"}',
    ]


def test_system_state_metrics_read_only_the_status_timeline(client_db, monkeypatch):
    # The push path writes no duration for system_state. Without its own entry in
    # CHECK_TYPE_METRICS the metrics endpoint would fall back to monitor_check_duration_ms.
    from app.core import victoria as vm
    from app.main import app

    client, factory = client_db
    _add_push_check(factory, "chk-x", "system_state")
    app.dependency_overrides[require_internal] = lambda: None
    queries: list[str] = []

    def fake_query_range(query, start, end, step):
        queries.append(query)
        return {"data": {"result": []}}

    monkeypatch.setattr(vm.victoria, "query_range", fake_query_range)

    r = client.get("/checks/chk-x/metrics")
    assert r.status_code == 200, r.text
    assert queries == ['monitor_check_status_value{check_id="chk-x"}']


def test_backup_metrics_read_the_guests_left_out_and_stopped_too(client_db, monkeypatch):
    # The counts the checker writes (R-1534) reach the history only by CHECK_TYPE_METRICS.
    from app.core import victoria as vm
    from app.main import app

    client, factory = client_db
    _add_push_check(factory, "chk-b", "proxmox_backup")
    app.dependency_overrides[require_internal] = lambda: None
    queries: list[str] = []

    def fake_query_range(query, start, end, step):
        queries.append(query)
        return {"data": {"result": []}}

    monkeypatch.setattr(vm.victoria, "query_range", fake_query_range)

    r = client.get("/checks/chk-b/metrics")
    assert r.status_code == 200, r.text
    asked = " ".join(queries)
    for count in ("ok", "missing", "outdated", "excluded", "stopped"):
        assert f"monitor_proxmox_backup_{count}_value" in asked


_CPU_LINE = "monitor_agent_cpu_percent,server_id=srv-1"


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        pytest.param(42, [f"{_CPU_LINE} value=42i"], id="int"),
        pytest.param(1.5, [f"{_CPU_LINE} value=1.5"], id="float"),
        # Beyond int64 but a finite float: format_line writes it as a float, without "i".
        pytest.param(2**63, [f"{_CPU_LINE} value=9.223372036854776e+18"], id="beyond-int64"),
        pytest.param("97", [], id="numeric-string"),
        pytest.param("3.14", [], id="float-string"),
        pytest.param("abc", [], id="string"),
        # A bool is no measured value: written as one it would inject into the line protocol.
        pytest.param(True, [], id="true"),
        pytest.param(False, [], id="false"),
        pytest.param(None, [], id="null"),
        pytest.param([1], [], id="list"),
        # inf/nan poison the whole VictoriaMetrics batch, as a number or as a string.
        pytest.param(float("inf"), [], id="inf"),
        pytest.param(float("nan"), [], id="nan"),
        pytest.param("inf", [], id="inf-string"),
        pytest.param("nan", [], id="nan-string"),
        # format_line rejects an int beyond the float range like inf (id: 401 digits otherwise).
        pytest.param(10**400, [], id="int-beyond-float-range"),
    ],
)
def test_report_writes_a_measured_value_only_as_a_json_number(client_db, monkeypatch, raw, want):
    # R-0632: the handler takes a measured value as the checkers do (agent_number): a JSON
    # number, no bool, finite as a float. Its own _num also took numeric strings, which
    # agent_resources does not rate, so the graph showed a value the check never saw.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    # The body as json.dumps writes it: httpx refuses NaN and Infinity, an agent's JSON may
    # still carry them.
    body = json.dumps({"resources": {"cpu_percent": raw, "memory_percent": 40}})
    r = client.post(
        "/agent/srv-1/report", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 200, r.text
    lines = [line.rsplit(" ", 1)[0] for batch in writes for line in batch]
    assert [line for line in lines if line.startswith(f"{_CPU_LINE} ")] == want
    # Only the value itself is missing, the rest of the report is written.
    assert "monitor_agent_memory_percent,server_id=srv-1 value=40i" in lines


def test_a_list_entry_that_is_no_object_costs_only_itself(client_db, monkeypatch, caplog):
    # R-0632: a string in disks raised AttributeError in the handler, and the extraction's
    # except dropped every metric of the report. capped_objects skips the entry instead.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    report = {
        "resources": {
            "cpu_percent": 10,
            "disks": ["x", {"mount": "/", "fstype": "ext4", "percent": 50}],
            "temperatures": ["y", {"sensor": "cpu", "temp_c": 40}],
        }
    }
    with caplog.at_level(logging.ERROR, logger="app.routers.agent"):
        r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert [line.rsplit(" ", 1)[0] for batch in writes for line in batch] == [
        f"{_CPU_LINE} value=10i",
        "monitor_agent_disk_percent,server_id=srv-1,mount=/ value=50i",
        "monitor_agent_temp,server_id=srv-1,sensor=cpu value=40i",
    ]
    assert not [
        rec
        for rec in caplog.records
        if "Metrik-Extraktion aus Agent-Report fehlgeschlagen" in rec.getMessage()
    ]


def test_a_text_field_that_is_no_string_counts_as_missing(client_db, monkeypatch):
    # R-0632: fstype, mount and sensor count only as a string, as in the checkers (entry_text).
    # A list as fstype raised TypeError in the EXCLUDED_FSTYPES lookup and cost every metric of
    # the report; a number as mount or sensor became its text.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    report = {
        "resources": {
            "cpu_percent": 10,
            "disks": [
                {"mount": "/data", "fstype": [], "percent": 40},
                {"mount": 5, "fstype": "ext4", "percent": 50},
            ],
            "temperatures": [{"sensor": 7, "temp_c": 30}],
        }
    }
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert [line.rsplit(" ", 1)[0] for batch in writes for line in batch] == [
        f"{_CPU_LINE} value=10i",
        "monitor_agent_disk_percent,server_id=srv-1,mount=/data value=40i",
        "monitor_agent_disk_percent,server_id=srv-1,mount=? value=50i",
        "monitor_agent_temp,server_id=srv-1,sensor=unknown value=30i",
    ]


def test_a_disk_without_mount_gets_its_own_series(client_db, monkeypatch):
    # R-0753: the push wrote a disk without a mount as mount=/, so its values went into the
    # root disk's series and disk_forecast (grouped by mount) mixed both fill rates. It is
    # named ? as in the checker (NO_MOUNT) and in disk_forecast.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    report = {
        "resources": {
            "disks": [
                {"fstype": "ext4", "percent": 70},
                {"mount": "/", "fstype": "ext4", "percent": 20},
            ],
        }
    }
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert [line.rsplit(" ", 1)[0] for batch in writes for line in batch] == [
        "monitor_agent_disk_percent,server_id=srv-1,mount=? value=70i",
        "monitor_agent_disk_percent,server_id=srv-1,mount=/ value=20i",
    ]


def _series_setup(monkeypatch):
    """Fresh series memory, a clock the test moves and the tag values of every written line."""
    from app.core import victoria as vm
    from app.routers import agent as agent_router

    clock = [1000.0]
    monkeypatch.setattr(agent_router, "_series_names", {})
    monkeypatch.setattr(agent_router, "_drops_logged", {})
    monkeypatch.setattr(agent_router, "_now", lambda: clock[0])
    written: list[str] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: written.extend(lines))
    return clock, written


def _tag(lines: list[str], measurement: str, tag: str) -> list[str]:
    head = f"{measurement},server_id=srv-1,{tag}="
    return [ln.split(" ", 1)[0][len(head) :] for ln in lines if ln.startswith(head)]


def _agent_records(caplog) -> list[logging.LogRecord]:
    """The route's own records: other loggers, the test client's HTTP one too, may add theirs."""
    return [rec for rec in caplog.records if rec.name == "app.routers.agent"]


def test_a_mount_or_sensor_name_over_the_length_cap_writes_no_series(
    client_db, monkeypatch, caplog
):
    # R-2006: a cut name would put two objects into one series, so the series is left out.
    from app.routers.agent import MAX_TAG_CHARS

    client, _factory = client_db
    _clock, written = _series_setup(monkeypatch)
    longest, too_long = "/" + "a" * (MAX_TAG_CHARS - 1), "/" + "b" * MAX_TAG_CHARS
    report = {
        "resources": {
            "disks": [
                {"mount": longest, "fstype": "ext4", "percent": 10},
                {"mount": too_long, "fstype": "ext4", "percent": 20},
            ],
            "temperatures": [
                {"sensor": "c" * MAX_TAG_CHARS, "temp_c": 40},
                {"sensor": "d" * (MAX_TAG_CHARS + 1), "temp_c": 50},
            ],
        }
    }
    with caplog.at_level(logging.WARNING, logger="app.routers.agent"):
        r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert _tag(written, "monitor_agent_disk_percent", "mount") == [longest]
    assert _tag(written, "monitor_agent_temp", "sensor") == ["c" * MAX_TAG_CHARS]
    assert [
        rec.getMessage().split(": ", 1)[1].split(" ", 1)[0] for rec in _agent_records(caplog)
    ] == [
        "mount",
        "sensor",
    ]


def test_a_server_writes_at_most_the_capped_number_of_names_per_kind(
    client_db, monkeypatch, caplog
):
    # R-2006: a server naming new mounts in every report would add series without end. Above the
    # cap a new name is left out, a name written before keeps writing, another server and the
    # other kind count apart, and the drop is logged once per hour.
    from app.routers import agent as agent_router
    from app.routers.agent import MAX_SERIES_NAMES

    client, _factory = client_db
    clock, written = _series_setup(monkeypatch)

    def disks(names):
        return {
            "resources": {"disks": [{"mount": n, "fstype": "ext4", "percent": 5} for n in names]}
        }

    first = [f"/m{i}" for i in range(MAX_SERIES_NAMES)]
    assert client.post("/agent/srv-1/report", json=disks(first)).status_code == 200
    assert _tag(written, "monitor_agent_disk_percent", "mount") == first

    written.clear()
    with caplog.at_level(logging.WARNING, logger="app.routers.agent"):
        report = disks(["/new", first[0]])
        report["resources"]["temperatures"] = [{"sensor": "cpu", "temp_c": 40}]
        assert client.post("/agent/srv-1/report", json=report).status_code == 200
        assert client.post("/agent/srv-1/report", json=disks(["/newer"])).status_code == 200
    assert _tag(written, "monitor_agent_disk_percent", "mount") == [first[0]]
    assert _tag(written, "monitor_agent_temp", "sensor") == ["cpu"]
    assert agent_router._series_name_written("srv-2", "mount", "/new")
    assert len(_agent_records(caplog)) == 1

    caplog.clear()
    clock[0] += 3601
    with caplog.at_level(logging.WARNING, logger="app.routers.agent"):
        assert client.post("/agent/srv-1/report", json=disks(["/newest"])).status_code == 200
    assert len(_agent_records(caplog)) == 1


def test_a_name_unseen_for_the_window_frees_its_place(client_db, monkeypatch):
    # R-2006: the cap counts the names of the last 24 hours; one no longer reported gives way.
    from app.routers.agent import MAX_SERIES_NAMES

    client, _factory = client_db
    clock, written = _series_setup(monkeypatch)

    def disks(names):
        return {
            "resources": {"disks": [{"mount": n, "fstype": "ext4", "percent": 5} for n in names]}
        }

    old = [f"/m{i}" for i in range(MAX_SERIES_NAMES)]
    assert client.post("/agent/srv-1/report", json=disks(old)).status_code == 200
    clock[0] += 12 * 3600
    assert client.post("/agent/srv-1/report", json=disks(old[:1])).status_code == 200
    clock[0] += 12 * 3600 + 1
    written.clear()
    assert client.post("/agent/srv-1/report", json=disks(["/fresh", old[0]])).status_code == 200
    assert _tag(written, "monitor_agent_disk_percent", "mount") == ["/fresh", old[0]]


def test_report_writes_only_filtered_and_sanitized_lines(client_db, monkeypatch):
    # 6.58: victoria.write was stubbed to a no-op, so the endpoint's line generation was untested:
    # the EXCLUDED_FSTYPES skip (a tmpfs mount would flood VictoriaMetrics) and the metricsWritten
    # counter. Capture the lines and assert on them instead of discarding them. R-0633: the SMART
    # series come only from the smart_health checker; the handler's own copy carried no check_id
    # and nothing read it. The sanitised device part is pinned by test_victoria::TestSafeMetricPart
    # and test_smart_checker.
    from app.core import victoria as vm

    client, _factory = client_db
    captured: list[str] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: captured.extend(lines))

    r = client.post(
        "/agent/srv-1/report",
        json={
            "resources": {
                "cpu_percent": 42,
                "disks": [
                    {"mount": "/t", "fstype": "tmpfs", "percent": 99},
                    {"mount": "/", "fstype": "ext4", "percent": 50},
                ],
            },
            "smart": [{"device": "sda;evil", "temp_c": 30}],
        },
    )
    assert r.status_code == 200, r.text
    joined = "\n".join(captured)

    # EXCLUDED_FSTYPES: the tmpfs mount is skipped; only the ext4 disk is written.
    disk_lines = [ln for ln in captured if ln.startswith("monitor_agent_disk_percent")]
    assert len(disk_lines) == 1, f"only the ext4 disk should be written: {disk_lines}"
    assert "mount=/t" not in joined, "tmpfs mount must be filtered out"

    # No SMART line from the handler (no smart_health check in this setup either).
    smart_lines = [ln for ln in captured if ln.startswith("monitor_smart_")]
    assert smart_lines == [], f"the handler must not write SMART lines: {smart_lines}"

    # metricsWritten reflects the actual lines written (no checks in this payload).
    assert r.json()["metricsWritten"] == len(captured)


def test_smart_series_still_come_from_the_smart_health_check(client_db, monkeypatch):
    # R-0633: without the handler's SMART lines, the smart_health checker stays the one source of
    # monitor_smart_* — with its check labels, which GET /checks/{id}/metrics filters on.
    from app.core import victoria as vm

    client, factory = client_db
    _add_push_check(factory, "chk-s", "smart_health")
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    report = {
        "smart": [
            {
                "device": "/dev/sda",
                "smart_passed": True,
                "temp_c": 38,
                "reallocated_sectors": 0,
                "pending_sectors": 0,
            }
        ]
    }
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    tags = "check_id=chk-s,check_type=smart_health,name=Check,server_id=srv-1"
    assert _lines_of(writes, "chk-s") == [
        f"monitor_check_status,{tags} value=0i",
        f"monitor_check_duration_ms,{tags} value=0i",
        f"monitor_smart_disks_ok,{tags} value=1i",
        f"monitor_smart_disks_warning,{tags} value=0i",
        f"monitor_smart_disks_critical,{tags} value=0i",
        f"monitor_smart_temp_dev_sda,{tags} value=38i",
        f"monitor_smart_reallocated_dev_sda,{tags} value=0i",
        f"monitor_smart_pending_dev_sda,{tags} value=0i",
    ]


def test_report_drops_only_the_value_beyond_the_float_range(client_db, monkeypatch):
    # An int beyond the float range used to raise in _num, and the extraction's except dropped
    # every line of the report, the valid ones too. Now only that value is missing.
    from app.core import victoria as vm

    client, _factory = client_db
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))

    r = client.post(
        "/agent/srv-1/report",
        json={
            "resources": {"cpu_percent": 10**400, "memory_percent": 50},
            "uptime_seconds": 2**63,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["metricsWritten"] == 2
    assert len(writes) == 1, writes
    # Without the timestamp; the uptime beyond int64 goes as a float, without "i".
    assert [line.rsplit(" ", 1)[0] for line in writes[0]] == [
        "monitor_agent_memory_percent,server_id=srv-1 value=50i",
        "monitor_agent_uptime_seconds,server_id=srv-1 value=9.223372036854776e+18",
    ]


def test_report_persists_agent_liveness(client_db, monkeypatch):
    # T2: every push upserts monitor_agent_liveness so agent_ping survives
    # service restarts (main.py rehydrates the in-memory map from it).
    from datetime import datetime

    import app.routers.agent as agent_router
    from app.models import MonitorAgentLiveness

    client, factory = client_db
    t1 = datetime(2026, 7, 19, 12, 0, 0)
    monkeypatch.setattr(agent_router, "utcnow_naive", lambda: t1)
    assert client.post("/agent/srv-1/report", json={}).status_code == 200
    with factory() as db:
        row = db.get(MonitorAgentLiveness, "srv-1")
        assert row is not None
        assert row.last_report_at == t1

    t2 = datetime(2026, 7, 19, 12, 5, 0)
    monkeypatch.setattr(agent_router, "utcnow_naive", lambda: t2)
    assert client.post("/agent/srv-1/report", json={}).status_code == 200
    with factory() as db:
        assert db.get(MonitorAgentLiveness, "srv-1").last_report_at == t2


def test_report_round_trips_hysteresis_memory(client_db):
    # T6 wiring: the push endpoint must read the previous state.details under
    # the row lock, feed them into evaluate() and store the new problems map —
    # otherwise the per-metric hysteresis silently dies while unit tests stay
    # green. cpu_warn is 80 here: 92 -> warning; 75 sits in the release band
    # (80-10=70) and must STAY warning; 65 clears it (consecutive_oks 1: at once).
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1, consecutive_oks=1)

    assert client.post("/agent/srv-1/report", json=_report(cpu=92)).status_code == 200
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert state.status == "warning"
        assert json.loads(state.details)["problems"] == {"cpu": "warning"}

    assert client.post("/agent/srv-1/report", json=_report(cpu=75)).status_code == 200
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="chk-1").one().status == "warning"

    assert client.post("/agent/srv-1/report", json=_report(cpu=65)).status_code == 200
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="chk-1").one().status == "ok"


def test_degenerate_report_keeps_hysteresis_memory(client_db):
    # T38: a push without a 'resources' block evaluates to unknown (details
    # None) — that must NOT wipe the stored problems map, or the next normal
    # report loses the release threshold and flaps ok despite the band.
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)

    assert client.post("/agent/srv-1/report", json=_report(cpu=92)).status_code == 200
    assert client.post("/agent/srv-1/report", json={}).status_code == 200
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-1").one()
        assert state.status == "unknown"
        assert json.loads(state.details)["problems"] == {"cpu": "warning"}

    # 75 sits in the release band (warn 80 - 10): with the memory intact the
    # metric must STAY warning instead of flipping ok.
    assert client.post("/agent/srv-1/report", json=_report(cpu=75)).status_code == 200
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="chk-1").one().status == "warning"


def test_push_without_transition_catches_up_discrepancy(client_db, monkeypatch):
    # T5 (alert-sent-state): a push whose status does NOT change still
    # dispatches when the state was never reported (e.g. suppressed while the
    # host was down) — and stays silent once the sent-state matches.
    # cooldown 0: the rule cooldown would otherwise damp the catch-up (both
    # reports are minutes apart in real life, milliseconds here).
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)
    with factory() as db:
        db.add(
            MonitorAlertRule(
                id="r1",
                name="rule",
                channel="webhook",
                channel_config=json.dumps({"url": "https://hooks.example/x"}),
                cooldown_minutes=0,
            )
        )
        db.commit()

    from app import alerter

    dispatched: list[tuple] = []
    monkeypatch.setattr(
        alerter,
        "_dispatch",
        lambda rule, check, msg: (
            dispatched.append((check.id, msg["old_status"], msg["new_status"])) or (True, None)
        ),
    )

    # Push 1 flips to critical and reports it (dispatch #1).
    assert client.post("/agent/srv-1/report", json=_report(cpu=99)).status_code == 200
    assert dispatched == [("chk-1", "ok", "critical")]

    # Simulate a suppressed report: the state stays critical but the sent-state
    # is rolled back to "ok" (as a maintenance/host-down window would leave it).
    with factory() as db:
        db.query(MonitorState).filter_by(check_id="chk-1").update({"notified_status": "ok"})
        db.commit()

    # Push 2: critical -> critical, no transition — but the discrepancy must
    # dispatch the catch-up report.
    assert client.post("/agent/srv-1/report", json=_report(cpu=99)).status_code == 200
    assert dispatched == [("chk-1", "ok", "critical"), ("chk-1", "ok", "critical")]

    # Push 3: sent-state now matches — silent.
    assert client.post("/agent/srv-1/report", json=_report(cpu=99)).status_code == 200
    assert len(dispatched) == 2


def test_status_transition_is_logged_on_the_push_path(client_db, caplog):
    # code-review-fixes T4 (B3): the scheduler path logs every transition, the
    # push path did not. A transition suppressed by maintenance or host-down left
    # no trace anywhere afterwards — MonitorAlertLog only records SENT
    # notifications, and `since` is overwritten by the next change.
    # Since harness 8a T4 both paths share check_engine.apply_result, so the line
    # carries the engine's logger name on the push path too — same message, same
    # one-line-per-transition rule.
    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)

    # First push creates the state row; neither path logs a transition there
    # (there is no previous status to transition FROM).
    with caplog.at_level(logging.INFO, logger="monitor.engine"):
        client.post("/agent/srv-1/report", json=_report(cpu=5))
    assert [
        r for r in caplog.records if r.name == "monitor.engine" and "->" in r.getMessage()
    ] == []

    # ok -> critical: exactly one transition line.
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="monitor.engine"):
        client.post("/agent/srv-1/report", json=_report(cpu=99))
    transitions = [
        r for r in caplog.records if r.name == "monitor.engine" and "->" in r.getMessage()
    ]
    assert len(transitions) == 1, [r.getMessage() for r in caplog.records]
    assert "ok -> critical" in transitions[0].getMessage()

    # A push without a status change stays silent, otherwise every report of a
    # healthy fleet would spam the log.
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="monitor.engine"):
        client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert [
        r for r in caplog.records if r.name == "monitor.engine" and "->" in r.getMessage()
    ] == []


@pytest.mark.parametrize(
    "flush_in_check",
    [
        pytest.param(True, id="error-inside-the-check"),
        pytest.param(False, id="error-at-the-savepoint-release"),
    ],
)
def test_a_database_error_costs_only_its_check(client_db, monkeypatch, caplog, flush_in_check):
    # R-0635: the checks of one report share a transaction. A database error in one of them
    # (a deadlock, a lock abort at FOR UPDATE, a failed flush) left the session needing a
    # rollback: every following check and the commit failed, and the report answered 500
    # without any result. A SAVEPOINT per check rolls back only the broken one. The broken
    # row fails either in a flush inside the check or only in the flush of the savepoint's
    # release; either way neither the check's status line nor its alert may come through.
    from app.core import victoria as vm
    from app.models import MonitorAgentLiveness
    from app.routers import agent as agent_router

    client, factory = client_db
    _add_push_check(factory, "chk-a", "agent_resources")
    _add_push_check(factory, "chk-b", "agent_resources")
    writes: list[list[str]] = []
    monkeypatch.setattr(vm.victoria, "write", lambda lines: writes.append(lines))
    dispatched: list[tuple[str, str, str]] = []
    monkeypatch.setattr(agent_router, "dispatch_alert_bg", lambda *alert: dispatched.append(alert))
    real_apply_result = agent_router.apply_result

    def apply_result_breaking_the_first_check(db, check, *args, **kwargs):
        result = real_apply_result(db, check, *args, **kwargs)
        if check.id == "chk-a":
            # last_report_at is NOT NULL: the insert fails, after the state of chk-a.
            db.add(MonitorAgentLiveness(server_id="broken", last_report_at=None))
            if flush_in_check:
                db.flush()
        return result

    monkeypatch.setattr(agent_router, "apply_result", apply_result_breaking_the_first_check)

    with caplog.at_level(logging.ERROR, logger="app.routers.agent"):
        r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="chk-a").first() is None
        assert db.query(MonitorState).filter_by(check_id="chk-b").one().status == "critical"
        assert db.query(MonitorAgentLiveness).filter_by(server_id="broken").first() is None
    assert _lines_of(writes, "chk-a") == []
    tags = "check_id=chk-b,check_type=agent_resources,name=Check,server_id=srv-1"
    assert _lines_of(writes, "chk-b") == [f"monitor_check_status,{tags} value=2i"]
    assert dispatched == [("chk-b", "pending", "critical")]
    failures = [r for r in caplog.records if r.getMessage().startswith("Auswertung von Check")]
    assert len(failures) == 1, [r.getMessage() for r in caplog.records]


@pytest.mark.parametrize(
    "flush_in_check",
    [
        pytest.param(True, id="error-inside-the-check"),
        pytest.param(False, id="error-at-the-savepoint-release"),
    ],
)
def test_only_the_saved_transition_is_logged(client_db, monkeypatch, caplog, flush_in_check):
    # As above, with both checks ok before: the broken check's savepoint is rolled back,
    # so its transition did not happen and gets no line; the other one gets exactly one.
    from app.models import MonitorAgentLiveness
    from app.routers import agent as agent_router

    client, factory = client_db
    _add_push_check(factory, "chk-a", "agent_resources")
    _add_push_check(factory, "chk-b", "agent_resources")
    client.post("/agent/srv-1/report", json=_report(cpu=5))
    with factory() as db:
        assert {s.check_id: s.status for s in db.query(MonitorState)} == {
            "chk-a": "ok",
            "chk-b": "ok",
        }
    real_apply_result = agent_router.apply_result

    def apply_result_breaking_the_first_check(db, check, *args, **kwargs):
        result = real_apply_result(db, check, *args, **kwargs)
        if check.id == "chk-a":
            db.add(MonitorAgentLiveness(server_id="broken", last_report_at=None))
            if flush_in_check:
                db.flush()
        return result

    monkeypatch.setattr(agent_router, "apply_result", apply_result_breaking_the_first_check)
    monkeypatch.setattr(agent_router, "dispatch_alert_bg", lambda *alert: None)

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="monitor.engine"):
        r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200, r.text
    transitions = [
        r.getMessage()
        for r in caplog.records
        if r.name == "monitor.engine" and "->" in r.getMessage()
    ]
    assert len(transitions) == 1, transitions
    assert "ok -> critical" in transitions[0]
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="chk-a").one().status == "ok"
        assert db.query(MonitorState).filter_by(check_id="chk-b").one().status == "critical"


def _add_docker_check(factory, consecutive_fails: int) -> str:
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-d",
                server_id="srv-1",
                name="Docker",
                check_type="docker_health",
                config=json.dumps({}),
                enabled=True,
                consecutive_fails=consecutive_fails,
            )
        )
        db.commit()
    return "chk-d"


def _docker_report(restart_count: int) -> dict:
    """A running container as the agent reports it since R-0419."""
    container = {
        "id": "abc123def456",
        "name": "web",
        "image": "nginx:1.27",
        "state": "running",
        "status": "Up 2 hours",
        "restart_policy": "always",
        "exit_code": 0,
        "oom_killed": False,
        "restart_count": restart_count,
        "health": "",
    }
    return {"docker": {"available": True, "error": None, "containers": [container]}}


def _stored_docker(factory) -> tuple[MonitorState, dict]:
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-d").one()
        db.expunge(state)
    return state, json.loads(state.details)


def test_report_feeds_previous_details_to_docker_health(client_db):
    # R-0419 T6: the restart counter is compared per container id with the stored
    # details of the previous push. Without them every push sees a first report and
    # a container that restarted between two pushes stays ok.
    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=1)

    assert client.post("/agent/srv-1/report", json=_docker_report(0)).status_code == 200
    _, details = _stored_docker(factory)
    assert details["containers"][0]["category"] == "ok"

    assert client.post("/agent/srv-1/report", json=_docker_report(1)).status_code == 200
    _, details = _stored_docker(factory)
    row = details["containers"][0]
    assert (row["category"], row["reason"], row["restart_count"]) == ("warning", "restarted", 1)


def _rerate(factory, check_id):
    """Rates the check again from its server's last report, as an exception's change does."""
    from app.routers.agent import rerate_push_check

    with factory() as db:
        rated, _ = rerate_push_check(db, db.get(MonitorCheck, check_id))
    assert rated


def test_a_rerating_keeps_the_restart_warning_of_the_report(client_db):
    # R-1930: rated again against the details the report was rated against, not against
    # those the report itself left: the restart stays a warning until the next report.
    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=1)
    client.post("/agent/srv-1/report", json=_docker_report(0))
    client.post("/agent/srv-1/report", json=_docker_report(1))

    _rerate(factory, "chk-d")

    state, details = _stored_docker(factory)
    assert details["containers"][0]["reason"] == "restarted"
    assert state.status == "warning"


def test_a_rerating_does_not_count_as_a_run_of_the_damping(client_db):
    # R-1930: two changes of an exception are no new measurements, the warning stays damped.
    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=3)
    client.post("/agent/srv-1/report", json=_docker_report(0))
    client.post("/agent/srv-1/report", json=_docker_report(1))

    _rerate(factory, "chk-d")
    _rerate(factory, "chk-d")

    state, _ = _stored_docker(factory)
    assert (state.status, state.fail_count) == ("ok", 1)


def test_a_report_drops_the_reports_too_old_to_rate_again(client_db, monkeypatch):
    # R-1930: a deleted server's last report does not stay in memory.
    client, _ = client_db
    from app.routers import agent as agent_router

    monkeypatch.setattr(
        agent_router,
        "_last_reports",
        {"srv-gone": (utcnow_naive() - timedelta(minutes=16), {}, {})},
    )

    assert client.post("/agent/srv-1/report", json=_docker_report(0)).status_code == 200

    assert list(agent_router._last_reports) == ["srv-1"]


def test_report_without_docker_block_clears_stored_containers(client_db):
    # The push path keeps stored details when a result carries none (T38); the
    # docker checker sends an empty list instead, so a stale container list from an
    # older push must not survive a report without the block.
    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=1)

    assert client.post("/agent/srv-1/report", json=_docker_report(0)).status_code == 200
    assert client.post("/agent/srv-1/report", json={}).status_code == 200
    state, details = _stored_docker(factory)
    assert state.status == "unknown"
    assert details == {"containers": []}


def test_single_restart_stays_damped_crash_loop_alerts(client_db):
    # Kevin 2026-10-17: the damping over consecutive_fails stays. One restart is
    # visible in the details only; a container restarting on every push (crash
    # loop) reaches the threshold and turns the check warning.
    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=2)  # the "Docker Host" template

    assert client.post("/agent/srv-1/report", json=_docker_report(0)).status_code == 200

    # One restart: reason restarted in the details, the status stays ok.
    assert client.post("/agent/srv-1/report", json=_docker_report(1)).status_code == 200
    state, details = _stored_docker(factory)
    assert details["containers"][0]["reason"] == "restarted"
    assert (state.status, state.fail_count) == ("ok", 1)

    # No further restart: the counter resets, nothing was ever alerted.
    assert client.post("/agent/srv-1/report", json=_docker_report(1)).status_code == 200
    state, details = _stored_docker(factory)
    assert details["containers"][0]["reason"] is None
    assert (state.status, state.fail_count) == ("ok", 0)

    # Crash loop: a restart on each of consecutive_fails pushes -> warning.
    assert client.post("/agent/srv-1/report", json=_docker_report(2)).status_code == 200
    assert _stored_docker(factory)[0].status == "ok"
    assert client.post("/agent/srv-1/report", json=_docker_report(3)).status_code == 200
    state, details = _stored_docker(factory)
    assert details["containers"][0]["reason"] == "restarted"
    assert (state.status, state.fail_count) == ("warning", 2)


def _docker_flood_report() -> dict:
    """500 containers with names up to the agent text cap of 500 (R-0508). The 20 dead and
    20 paused ones have names of a length that makes each problem text 499 characters, so
    both lists in the message are full after join_capped (two entries, 1000 characters)."""

    def container(i: int, state: str, name_len: int) -> dict:
        return {"id": f"{i:012x}", "name": f"c{i:03d}".ljust(name_len, "x"), "state": state}

    dead = [container(i, "dead", 499 - len(": dead")) for i in range(20)]
    paused = [container(i, "paused", 499 - len(": paused")) for i in range(20, 40)]
    running = [container(i, "running", 500) for i in range(40, 500)]
    return {"docker": {"available": True, "error": None, "containers": dead + paused + running}}


def test_report_cuts_a_long_docker_message_to_2000_characters(client_db):
    # R-0517: the push path stores the message through apply_result, which cuts it to 2000
    # characters including the "…"; the details keep every container.
    from app.checkers.plugins import DockerHealthChecker

    client, factory = client_db
    _add_docker_check(factory, consecutive_fails=1)
    report = _docker_flood_report()
    # Guard: what the checker returns for this report is longer than the cut.
    _, uncut, _ = DockerHealthChecker().evaluate({}, report)
    assert len(uncut) > 2000

    assert client.post("/agent/srv-1/report", json=report).status_code == 200
    state, details = _stored_docker(factory)
    assert state.status == "critical"
    assert state.message == uncut[:1999] + "…"
    assert state.message.startswith("Container problems: ")
    assert len(details["containers"]) == 500


# --- host facts (R-0421) ----------------------------------------------------------


def _host(**overrides) -> dict:
    """The report's host block as the agent sends it since R-0421."""
    return {
        "os": "linux",
        "platform": "ubuntu",
        "platform_version": "24.04",
        "virtualization": {"system": "kvm", "role": "guest"},
        "subsystems": ["docker", "zfs"],
        **overrides,
    }


# What _host() leaves in monitor_host_facts, in the shape of _stored_facts.
_STORED = {
    "os": "linux",
    "platform": "ubuntu",
    "platform_version": "24.04",
    "virt_system": "kvm",
    "virt_role": "guest",
    "subsystems": ["docker", "zfs"],
}


def _stored_facts(factory) -> dict | None:
    """The stored host facts of srv-1, one key per column, subsystems decoded."""
    with factory() as db:
        row = db.get(MonitorHostFacts, "srv-1")
        if row is None:
            return None
        return {
            "os": row.os,
            "platform": row.platform,
            "platform_version": row.platform_version,
            "virt_system": row.virt_system,
            "virt_role": row.virt_role,
            "subsystems": json.loads(row.subsystems),
        }


def _facts_updated_at(factory):
    with factory() as db:
        return db.get(MonitorHostFacts, "srv-1").updated_at


def test_report_stores_the_host_facts(client_db):
    client, factory = client_db
    r = client.post("/agent/srv-1/report", json={"host": _host()})
    assert r.status_code == 200, r.text
    assert _stored_facts(factory) == _STORED


def test_report_drops_unknown_os_and_subsystems(client_db):
    # Only values a suggestion can be made from are kept; the rest of the block counts.
    client, factory = client_db
    host = _host(os="openbsd", subsystems=["kubernetes", "docker", "lxc"])
    assert client.post("/agent/srv-1/report", json={"host": host}).status_code == 200
    assert _stored_facts(factory) == {**_STORED, "os": None, "subsystems": ["docker"]}


def test_report_stores_the_host_facts_of_a_freebsd_jail(client_db):
    # The FreeBSD agent (R-1247): gopsutil's platform is kern.ostype and the
    # lowercased kern.osrelease, and a jail reports itself as jail/guest.
    client, factory = client_db
    host = _host(
        os="freebsd",
        platform="freebsd",
        platform_version="15.0-release-p2",
        virtualization={"system": "jail", "role": "guest"},
        subsystems=["zfs"],
    )
    assert client.post("/agent/srv-1/report", json={"host": host}).status_code == 200
    assert _stored_facts(factory) == {
        "os": "freebsd",
        "platform": "freebsd",
        "platform_version": "15.0-release-p2",
        "virt_system": "jail",
        "virt_role": "guest",
        "subsystems": ["zfs"],
    }


def test_report_cuts_host_strings_to_64_chars(client_db):
    client, factory = client_db
    host = _host(
        platform="p" * 1000,
        platform_version="9" * 65,
        virtualization={"system": "s" * 64, "role": "r" * 5000},
    )
    assert client.post("/agent/srv-1/report", json={"host": host}).status_code == 200
    assert _stored_facts(factory) == {
        **_STORED,
        "platform": "p" * 64,
        "platform_version": "9" * 64,
        "virt_system": "s" * 64,
        "virt_role": "r" * 64,
    }


def test_report_bounds_a_flooded_subsystem_list(client_db):
    # subsystems is a Text column without a limit. Whatever list the agent sends, what
    # lands there is at most the three known names, each once, in a fixed order —
    # long names that merely start with one, and entries that are lists or objects,
    # included.
    client, factory = client_db
    flood = [f"docker{'x' * 100}{i}" for i in range(9_990)]
    flood += ["proxmox", "zfs", "docker", "zfs", "proxmox", "docker", ["docker"], {"zfs": 1}]
    flood += [None, 7]
    assert len(flood) == 10_000

    r = client.post("/agent/srv-1/report", json={"host": _host(subsystems=flood)})
    assert r.status_code == 200, r.text
    with factory() as db:
        assert db.get(MonitorHostFacts, "srv-1").subsystems == '["docker", "zfs", "proxmox"]'


def test_report_stores_empty_host_strings_as_null(client_db):
    # Bare metal and Windows report "" for the virtualization (agent, T1): unknown,
    # not a value.
    client, factory = client_db
    host = _host(os="", platform="", platform_version="", virtualization={"system": "", "role": ""})
    assert client.post("/agent/srv-1/report", json={"host": host}).status_code == 200
    assert _stored_facts(factory) == {
        **_STORED,
        "os": None,
        "platform": None,
        "platform_version": None,
        "virt_system": None,
        "virt_role": None,
    }


@pytest.mark.parametrize(
    "overrides,dropped",
    [
        ({"os": ["linux"]}, {"os": None}),
        ({"platform": 42}, {"platform": None}),
        ({"platform_version": {"v": "24.04"}}, {"platform_version": None}),
        ({"virtualization": ["kvm", "guest"]}, {"virt_system": None, "virt_role": None}),
        ({"virtualization": {"system": True, "role": "guest"}}, {"virt_system": None}),
        # Neither a string nor an object is a list, though `in` works on both: on
        # the string as a substring test, on the object as a key test.
        ({"subsystems": "docker zfs proxmox"}, {"subsystems": []}),
        ({"subsystems": {"docker": True}}, {"subsystems": []}),
    ],
)
def test_wrong_host_field_type_drops_only_that_field(client_db, overrides, dropped):
    client, factory = client_db
    r = client.post("/agent/srv-1/report", json={"host": _host(**overrides)})
    assert r.status_code == 200, r.text
    assert _stored_facts(factory) == {**_STORED, **dropped}


@pytest.mark.parametrize(
    "report", [{}, {"host": None}, {"host": "linux"}, {"host": ["linux"]}, {"host": 1}]
)
def test_report_without_a_host_object_stores_nothing(client_db, report):
    client, factory = client_db
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    assert _stored_facts(factory) is None


def test_every_report_moves_host_facts_updated_at(client_db, monkeypatch):
    # updated_at is when the agent last reported, not when the facts last changed,
    # so it is set on every report: the column's onupdate only fires with an UPDATE,
    # and unchanged facts would not emit one.
    from datetime import datetime, timedelta

    import app.template_suggestions as suggestions

    client, factory = client_db
    t1 = datetime(2026, 10, 17, 12, 0, 0)
    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t1)
    assert client.post("/agent/srv-1/report", json={"host": _host()}).status_code == 200
    assert _facts_updated_at(factory) == t1

    t2 = t1 + timedelta(minutes=5)
    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t2)
    assert client.post("/agent/srv-1/report", json={"host": _host()}).status_code == 200
    assert _stored_facts(factory) == _STORED
    assert _facts_updated_at(factory) == t2

    # Changed facts replace the stored ones.
    t3 = t2 + timedelta(minutes=5)
    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t3)
    host = _host(platform_version="26.04", subsystems=[])
    assert client.post("/agent/srv-1/report", json={"host": host}).status_code == 200
    changed = {**_STORED, "platform_version": "26.04", "subsystems": []}
    assert _stored_facts(factory) == changed
    assert _facts_updated_at(factory) == t3

    # A report without the block (an older agent) leaves them as they are.
    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t3 + timedelta(minutes=5))
    assert client.post("/agent/srv-1/report", json={}).status_code == 200
    assert _stored_facts(factory) == changed
    assert _facts_updated_at(factory) == t3


@contextmanager
def _refusing_host_facts(factory):
    """An insert into monitor_host_facts fails its flush with an IntegrityError."""
    with factory() as db:
        if db.get_bind().dialect.name == "postgresql":
            # Dropped in the finally below, as the shared database keeps it otherwise; SQLSTATE
            # 23000 surfaces as the IntegrityError SQLite's RAISE(ABORT) gives.
            db.execute(
                text(
                    "CREATE FUNCTION refuse_host_facts() RETURNS trigger LANGUAGE plpgsql "
                    "AS $$ BEGIN RAISE EXCEPTION 'refused' USING ERRCODE = '23000'; END $$"
                )
            )
            db.execute(
                text(
                    "CREATE TRIGGER refuse_host_facts BEFORE INSERT ON monitor_host_facts "
                    "FOR EACH ROW EXECUTE FUNCTION refuse_host_facts()"
                )
            )
        else:
            db.execute(
                text(
                    "CREATE TRIGGER refuse_host_facts BEFORE INSERT ON monitor_host_facts "
                    "BEGIN SELECT RAISE(ABORT, 'refused'); END"
                )
            )
        db.commit()
    try:
        yield
    finally:
        with factory() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("DROP TRIGGER refuse_host_facts ON monitor_host_facts"))
                db.execute(text("DROP FUNCTION refuse_host_facts()"))
            else:
                db.execute(text("DROP TRIGGER refuse_host_facts"))
            db.commit()


def test_failed_host_facts_store_is_only_logged(client_db, caplog):
    # Like the liveness: its own commit, rolled back and logged on failure, so it
    # costs the report nothing — the same session still evaluates the checks after.
    # The failure has to come from the flush: a failed flush leaves the session
    # unusable until the rollback (PendingRollbackError on the check query), where a
    # failed SELECT on SQLite would not.
    from app.models import MonitorAgentLiveness

    client, factory = client_db
    _add_resources_check(factory, consecutive_fails=1)
    with (
        _refusing_host_facts(factory),
        caplog.at_level(logging.ERROR, logger="app.template_suggestions"),
    ):
        r = client.post("/agent/srv-1/report", json={**_report(cpu=5), "host": _host()})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    assert r.json()["checksUpdated"] == 1
    failures = [rec for rec in caplog.records if rec.name == "app.template_suggestions"]
    assert len(failures) == 1, caplog.messages
    # The type and the server, no traceback: an agent can trigger this on every report.
    assert "srv-1" in failures[0].getMessage()
    assert "IntegrityError" in failures[0].getMessage()
    assert failures[0].exc_info is None
    assert _stored_facts(factory) is None
    with factory() as db:
        assert db.get(MonitorAgentLiveness, "srv-1") is not None
        assert db.query(MonitorState).filter_by(check_id="chk-1").one().status == "ok"


def test_report_refused_for_a_nul_leaves_host_facts_alone(client_db, monkeypatch):
    # The store runs after the NUL check: a refused report is no report, its host
    # block included. The NUL sits in an entry the filter drops anyway, so a store
    # run before the check would succeed and change the facts.
    from datetime import datetime, timedelta

    import app.template_suggestions as suggestions

    client, factory = client_db
    t1 = datetime(2026, 10, 17, 12, 0, 0)
    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t1)
    assert client.post("/agent/srv-1/report", json={"host": _host()}).status_code == 200

    monkeypatch.setattr(suggestions, "utcnow_naive", lambda: t1 + timedelta(minutes=5))
    host = _host(platform_version="26.04", subsystems=["zfs\x00"])
    r = client.post("/agent/srv-1/report", json={"host": host})
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "host", "subsystems", 0]
    assert _stored_facts(factory) == _STORED
    assert _facts_updated_at(factory) == t1


def _liveness_rows(factory) -> int:
    from app.models import MonitorAgentLiveness

    with factory() as db:
        return db.query(MonitorAgentLiveness).count()


def test_a_report_over_the_size_limit_is_413_before_the_route(client_db, monkeypatch):
    client, factory = client_db
    monkeypatch.setattr("app.core.middleware.REPORT_BODY_LIMIT", 64)
    body = json.dumps({"resources": {"cpu_percent": 10.0}, "pad": "x" * 64}).encode()

    r = client.post(
        "/agent/srv-1/report", content=body, headers={"Content-Type": "application/json"}
    )

    assert r.status_code == 413
    assert _liveness_rows(factory) == 0


def test_a_chunked_report_is_cut_off_at_the_size_limit(client_db, monkeypatch):
    client, factory = client_db
    monkeypatch.setattr("app.core.middleware.REPORT_BODY_LIMIT", 64)
    body = json.dumps({"resources": {"cpu_percent": 10.0}, "pad": "x" * 64}).encode()

    def chunks():
        # Without a Content-Length: only counting while reading catches it.
        for i in range(0, len(body), 16):
            yield body[i : i + 16]

    r = client.post(
        "/agent/srv-1/report", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert "content-length" not in {k.lower() for k in r.request.headers}
    assert r.status_code == 413
    assert _liveness_rows(factory) == 0


def test_a_report_at_the_size_limit_is_taken(client_db, monkeypatch):
    client, factory = client_db
    body = json.dumps({"resources": {"cpu_percent": 10.0}}).encode()
    monkeypatch.setattr("app.core.middleware.REPORT_BODY_LIMIT", len(body))

    r = client.post(
        "/agent/srv-1/report", content=body, headers={"Content-Type": "application/json"}
    )

    assert r.status_code == 200, r.text
    assert _liveness_rows(factory) == 1


def test_a_checker_text_the_database_cannot_store_is_replaced(client_db, monkeypatch):
    # R-1366, push path: the report itself may carry no NUL and no lone surrogate (refused at
    # the boundary), but the state write takes whatever a checker makes of it. A checker text
    # with both reaches message and details with U+FFFD in their place, and the check is
    # stored like any other instead of costing its result.
    import app.routers.agent as agent_router

    client, factory = client_db
    _add_push_check(factory, "chk-x", "system_state")

    class _Text:
        def evaluate(self, config, report, prev_details=None):
            details = {"why\x00": ["a\ud800b", {"x": "\U0001f600\udfff"}]}
            return "critical", "down\x00 at\ud800\U0001f600", {"_details": details}

    monkeypatch.setattr(agent_router, "get_checker", lambda _ct: _Text())

    r = client.post("/agent/srv-1/report", json={"system_state": {"oom_kills": 0}})

    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 1
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-x").one()
    assert state.status == "critical"
    assert state.message == "down\ufffd at\ufffd\U0001f600"
    assert json.loads(state.details) == {"why\ufffd": ["a\ufffdb", {"x": "\U0001f600\ufffd"}]}


# --- no_rating exceptions in force on the push (R-1885, R-1826) ---------------------------

_DATA = "srv-1/mount//data"


def _add_mounts_check(factory) -> None:
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-res",
                server_id="srv-1",
                name="Resources",
                check_type="agent_resources",
                config=json.dumps({}),
                enabled=True,
                consecutive_fails=1,
                consecutive_oks=1,
            )
        )
        db.commit()


def _exception(**columns) -> MonitorException:
    """A no_rating exception on the /data mount of chk-res, as the API stores it."""
    return MonitorException(
        **{
            "id": "exc-1",
            "scope_kind": "object",
            "server_id": "srv-1",
            "check_id": "chk-res",
            "object_kind": "mount",
            "object_pattern": "/data",
            "effect": "no_rating",
            "duration_kind": "permanent",
            "origin": "api",
            **columns,
        }
    )


def _push_mount(client, mount="/data", **disk) -> None:
    disk = {"mount": mount, "fstype": "ext4", "percent": 97, **disk}
    report = {
        "resources": {
            "cpu_percent": 10,
            "disks": [{k: v for k, v in disk.items() if v is not None}],
        }
    }
    r = client.post("/agent/srv-1/report", json=report)
    assert r.status_code == 200, r.text


def _data_mount(factory) -> tuple[str, str, str | None]:
    """(check status, /data status, what excluded /data)."""
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-res").one()
        row = db.query(MonitorObjectState).filter_by(check_id="chk-res", object_key=_DATA).one()
        return state.status, row.status, row.excluded


def _ended(factory, exc_id="exc-1") -> tuple:
    with factory() as db:
        row = db.get(MonitorException, exc_id)
        return row.ended_at is not None, row.ended_by, row.ended_by_id, row.ended_reason


@pytest.mark.parametrize(
    ("start", "end", "excluded"),
    [(-60, 60, True), (60, 120, False), (-120, -60, False)],
    ids=["within", "not-started", "expired"],
)
def test_a_timed_no_rating_exception_excludes_the_object_only_within_its_window(
    client_db, start, end, excluded
):
    client, factory = client_db
    _add_mounts_check(factory)
    now = utcnow_naive()
    with factory() as db:
        db.add(
            _exception(
                duration_kind="once",
                starts_at=now + timedelta(minutes=start),
                ends_at=now + timedelta(minutes=end),
            )
        )
        db.commit()

    _push_mount(client)

    if excluded:
        assert _data_mount(factory) == ("ok", NOT_COLLECTED, "exc-1")
    else:
        assert _data_mount(factory) == ("critical", "critical", None)


def _add_condition_object(factory, status: str) -> None:
    """The object a condition reads: a service of another check of srv-1 (not a push type,
    so the report does not rate it) that ran just now."""
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-web",
                server_id="srv-1",
                name="Web",
                check_type="http",
                config=json.dumps({"url": "http://192.0.2.10/"}),
                enabled=True,
            )
        )
        db.add(
            MonitorObjectState(
                check_id="chk-web",
                object_key="srv-1/service/backup.service",
                kind="service",
                name="backup.service",
                status=status,
                reason="",
                since=utcnow_naive(),
                fail_count=0,
                stable=True,
            )
        )
        # The check ran just now: the condition reads a fresh value.
        db.add(MonitorState(check_id="chk-web", status="ok", last_check=utcnow_naive()))
        db.commit()


@pytest.mark.parametrize(("status", "excluded"), [("warning", True), ("ok", False), (None, False)])
def test_a_conditional_no_rating_exception_excludes_the_object_only_while_it_holds(
    client_db, status, excluded
):
    # None: the object the condition reads does not exist, so the exception rests and the
    # mount is rated (ADR 0004 §6.4).
    client, factory = client_db
    _add_mounts_check(factory)
    if status is not None:
        _add_condition_object(factory, status)
    with factory() as db:
        db.add(
            _exception(
                cond_check_id="chk-web",
                cond_object_key="srv-1/service/backup.service",
                cond_field="status",
                cond_value="warning",
            )
        )
        db.commit()

    _push_mount(client)

    if excluded:
        assert _data_mount(factory) == ("ok", NOT_COLLECTED, "exc-1")
    else:
        assert _data_mount(factory) == ("critical", "critical", None)


@pytest.mark.parametrize(
    ("bound", "disk"),
    [("97", {}), ("97", {"percent": 97.0}), ('"97"', {"mount": "/other"})],
    ids=["same", "same-as-float", "object-not-reported"],
)
def test_a_bound_exception_holds_while_the_object_keeps_its_value(client_db, bound, disk):
    client, factory = client_db
    _add_mounts_check(factory)
    with factory() as db:
        db.add(_exception(bound_metric="used", bound_value=bound))
        db.commit()

    _push_mount(client, **disk)

    assert _ended(factory) == (False, None, None, None)
    if "mount" not in disk:
        assert _data_mount(factory) == ("ok", NOT_COLLECTED, "exc-1")


@pytest.mark.parametrize(
    ("bound", "disk", "reason", "rated"),
    [
        ("97", {"percent": 98}, "bound_changed", "critical"),
        ('"97"', {}, "bound_changed", "critical"),
        ("not json", {}, "bound_changed", "critical"),
        ("97", {"percent": None}, "bound_missing", "ok"),
    ],
    ids=["other-value", "text-for-a-number", "unreadable", "no-value"],
)
def test_a_bound_exception_ends_for_good_and_the_object_is_rated_in_the_same_run(
    client_db, bound, disk, reason, rated
):
    client, factory = client_db
    _add_mounts_check(factory)
    with factory() as db:
        db.add(_exception(bound_metric="used", bound_value=bound))
        db.commit()

    _push_mount(client, **disk)

    assert _ended(factory) == (True, "system", None, reason)
    assert _data_mount(factory) == (rated, rated, None)
    with factory() as db:
        assert exception_state(db.get(MonitorException, "exc-1"), utcnow_naive()) == (
            "ended",
            reason,
        )

    # Ended for good: the value back at the bound one rates the object all the same.
    _push_mount(client)
    assert _data_mount(factory) == ("critical", "critical", None)


def test_an_ended_binding_hands_the_object_to_the_next_exception_in_force(client_db):
    client, factory = client_db
    _add_mounts_check(factory)
    with factory() as db:
        db.add(_exception(bound_metric="used", bound_value="90"))
        db.add(_exception(id="exc-2", object_pattern="/d*"))
        db.commit()

    _push_mount(client)

    assert _ended(factory)[3] == "bound_changed"
    assert _ended(factory, "exc-2") == (False, None, None, None)
    assert _data_mount(factory) == ("ok", NOT_COLLECTED, "exc-2")


def test_a_binding_the_report_breaks_keeps_an_end_set_after_it_loaded(client_db, monkeypatch):
    # A user ends the exception between the report loading it and the report ending it
    # for good: the user's end stands with its attribution, and the report ends nothing.
    import app.routers.agent as agent_mod

    client, factory = client_db
    _add_mounts_check(factory)
    with factory() as db:
        db.add(_exception(bound_metric="used", bound_value="90"))
        db.commit()
    loaded = agent_mod.load_rating_exceptions

    def load_then_end_by_a_user(db, check_id, now, cluster):
        rows = loaded(db, check_id, now, cluster)
        with factory() as other:
            row = other.get(MonitorException, "exc-1")
            row.ended_at, row.ended_by, row.ended_by_id = utcnow_naive(), "alice", "u-1"
            other.commit()
        return rows

    monkeypatch.setattr(agent_mod, "load_rating_exceptions", load_then_end_by_a_user)

    _push_mount(client)

    assert _ended(factory) == (True, "alice", "u-1", None)


def _add_probe_check(factory) -> None:
    rules = [
        {"field": "queue", "op": "gt", "value": 10, "level": "warning"},
        {"field": "errors", "op": "gt", "value": 0, "level": "critical"},
    ]
    config = {"sensor": "http", "interval_s": 300, "fields": ["queue", "errors"], "rules": rules}
    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-p",
                server_id="srv-1",
                name="Probe",
                check_type="probe",
                config=json.dumps(config),
                enabled=True,
                consecutive_fails=1,
                consecutive_oks=1,
            )
        )
        db.add(
            MonitorException(
                id="exc-r",
                scope_kind="rule",
                server_id="srv-1",
                check_id="chk-p",
                rule_key="errors.critical",
                effect="no_rating",
                duration_kind="permanent",
                origin="api",
            )
        )
        db.commit()


@pytest.mark.parametrize(
    ("values", "status"),
    [({"queue": 20, "errors": 5}, "warning"), ({"queue": 1, "errors": 5}, "ok")],
    ids=["another-rule-fires", "only-the-excepted-rule-would"],
)
def test_a_rule_exception_takes_its_rule_out_of_the_probes_rating(client_db, values, status):
    client, factory = client_db
    _add_probe_check(factory)
    result = {
        "ts": int(time.time()),
        "duration_ms": 12,
        "status": "ok",
        "values": values,
        "error": "",
    }

    r = client.post("/agent/srv-1/report", json={"probes": {"chk-p": result}})

    assert r.status_code == 200, r.text
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-p").one()
        details = json.loads(state.details)
    assert state.status == status
    assert "gt 0" not in state.message
    assert details["excepted"] == [{"key": "errors.critical", "exception": "exc-r"}]
    assert "errors.critical" not in details["firing"]


# --- an exception that begins between two reports (R-1903) ------------------------------
# Its window opens or its condition comes true without a request: the problem it takes out
# is not OK again, so no recovery goes out and the bell says what closed the alarm.


@pytest.fixture
def bell(client_db, monkeypatch):
    """What the reports of client_db's server send: bell.alerts the dispatches, bell.posts
    the (status, title) the bell's catch-up posts."""
    from types import SimpleNamespace

    from app import alerter
    from app.routers import agent as agent_router

    out = SimpleNamespace(alerts=[], posts=[])
    monkeypatch.setattr(agent_router, "dispatch_alert_bg", lambda *a: out.alerts.append(a))
    monkeypatch.setattr(alerter, "SERVER_HUB_URL", "http://hub:8080")
    monkeypatch.setattr(alerter, "INTERNAL_API_KEY", "secret")

    def post(payload, label):
        out.posts.append((payload["new_status"], payload["title"]))
        return True

    monkeypatch.setattr(alerter, "post_hub_event", post)
    return out


def _reported(factory, bell, check_id) -> None:
    """The alarm the check just raised, as the alerter leaves it; a recovery is held for a
    second healthy run."""
    assert [a[0] for a in bell.alerts] == [check_id]
    bell.alerts.clear()
    with factory() as db:
        state = db.get(MonitorState, check_id)
        state.notified_status = state.hub_status = "critical"
        db.get(MonitorCheck, check_id).consecutive_oks = 2
        db.commit()


def _state_of(factory, check_id) -> tuple[str, str]:
    with factory() as db:
        state = db.get(MonitorState, check_id)
        return state.status, state.notified_status


def _caught_up(bell) -> list[tuple[str, str]]:
    from app.bell_catch_up import catch_up_bell

    catch_up_bell()
    catch_up_bell()
    return bell.posts


@pytest.mark.parametrize("effect", ["no_rating", "skip"])
def test_a_window_that_opens_over_a_reported_problem_sends_no_recovery(client_db, bell, effect):
    client, factory = client_db
    _add_mounts_check(factory)
    _push_mount(client)
    _reported(factory, bell, "chk-res")

    now = utcnow_naive()
    with factory() as db:
        window = {"starts_at": now, "ends_at": now + timedelta(hours=1)}
        db.add(_exception(effect=effect, duration_kind="once", **window))
        db.commit()
    for _ in range(3):
        _push_mount(client)

    assert _data_mount(factory) == ("ok", NOT_COLLECTED, "exc-1")
    assert _state_of(factory, "chk-res") == ("ok", "ok")
    assert bell.alerts == []
    assert _caught_up(bell) == [("ok", "[AdminHelper Monitor] Resources: closed by an exception")]

    # Its end rates the object again, and what is still wrong is a new problem.
    with factory() as db:
        db.get(MonitorException, "exc-1").ends_at = utcnow_naive()
        db.commit()
    _push_mount(client)
    assert _data_mount(factory) == ("critical", "critical", None)
    assert [a[0] for a in bell.alerts] == ["chk-res"]


def test_a_window_over_one_of_two_problems_leaves_the_other_reported(client_db, bell):
    client, factory = client_db
    _add_mounts_check(factory)
    full = [{"mount": m, "fstype": "ext4", "percent": 97} for m in ("/data", "/srv")]
    report = {"resources": {"cpu_percent": 10, "disks": full}}
    client.post("/agent/srv-1/report", json=report)
    _reported(factory, bell, "chk-res")
    with factory() as db:
        db.add(_exception())
        db.commit()

    client.post("/agent/srv-1/report", json=report)
    assert _state_of(factory, "chk-res") == ("critical", "critical")

    # The other one gets better on its own: held, then a recovery like any other.
    full[1]["percent"] = 10
    client.post("/agent/srv-1/report", json=report)
    assert (_state_of(factory, "chk-res"), bell.alerts) == (("critical", "critical"), [])
    client.post("/agent/srv-1/report", json=report)
    assert _state_of(factory, "chk-res") == ("ok", "critical")
    assert [a[0] for a in bell.alerts] == ["chk-res"]
    assert _exception_closed(factory, "chk-res") is False


def test_a_window_over_a_healthy_object_leaves_a_real_recovery_alone(client_db, bell):
    client, factory = client_db
    _add_mounts_check(factory)
    _push_mount(client)
    _reported(factory, bell, "chk-res")
    disks = [{"mount": m, "fstype": "ext4", "percent": 10} for m in ("/data", "/srv")]
    with factory() as db:
        db.add(_exception(object_pattern="/srv"))
        db.add(
            MonitorObjectState(
                check_id="chk-res",
                object_key="srv-1/mount//srv",
                kind="mount",
                name="/srv",
                status="ok",
                reason="",
                since=utcnow_naive(),
                fail_count=0,
                stable=True,
            )
        )
        db.commit()

    for held in (True, False):
        client.post("/agent/srv-1/report", json={"resources": {"cpu_percent": 10, "disks": disks}})
        assert _state_of(factory, "chk-res") == ("critical" if held else "ok", "critical")
    assert [a[0] for a in bell.alerts] == ["chk-res"]


def _exception_closed(factory, check_id) -> bool:
    from app.bell_catch_up import _an_exception_closed

    with factory() as db:
        return _an_exception_closed(db, db.get(MonitorState, check_id))


def test_a_rule_exception_that_begins_over_a_reported_problem_sends_no_recovery(client_db, bell):
    client, factory = client_db
    _add_probe_check(factory)
    with factory() as db:
        db.get(MonitorException, "exc-r").enabled = False
        db.commit()

    def push(seconds: int) -> None:
        result = {
            "ts": int(time.time()) - 60 + seconds,
            "duration_ms": 12,
            "status": "ok",
            "values": {"queue": 1, "errors": 5},
            "error": "",
        }
        r = client.post("/agent/srv-1/report", json={"probes": {"chk-p": result}})
        assert r.status_code == 200, r.text

    push(0)
    _reported(factory, bell, "chk-p")
    with factory() as db:
        db.get(MonitorException, "exc-r").enabled = True
        db.commit()
    push(10)
    push(20)

    assert (_state_of(factory, "chk-p"), bell.alerts) == (("ok", "ok"), [])
    assert _caught_up(bell) == [("ok", "[AdminHelper Monitor] Probe: closed by an exception")]


def test_a_skip_of_an_object_goes_before_a_no_rating_of_it(client_db):
    client, factory = client_db
    _add_mounts_check(factory)
    with factory() as db:
        db.add_all([_exception(id="a-rating"), _exception(id="b-skip", effect="skip")])
        db.commit()
    _push_mount(client)
    assert _data_mount(factory) == ("ok", NOT_COLLECTED, "b-skip")


def test_a_check_whose_evaluation_raises_is_rated_unknown(client_db, monkeypatch, caplog):
    # R-1958: the state kept claiming its last result; the others are rated as before.
    from app.routers import agent as agent_router

    client, factory = client_db
    _add_push_check(factory, "chk-a", "agent_resources")
    _add_push_check(factory, "chk-b", "agent_resources")
    real_get_checker = agent_router.get_checker
    calls = {"n": 0}

    class RaisingOnce:
        def __init__(self, inner):
            self.inner = inner

        def evaluate(self, *args):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("report data /secret")
            return self.inner.evaluate(*args)

    monkeypatch.setattr(agent_router, "get_checker", lambda t: RaisingOnce(real_get_checker(t)))

    with caplog.at_level(logging.ERROR, logger="app.routers.agent"):
        r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200, r.text
    assert r.json()["checksUpdated"] == 2
    with factory() as db:
        states = {s.check_id: s for s in db.query(MonitorState).all()}
    rated = sorted((s.status, s.message) for s in states.values())
    assert [status for status, _ in rated] == ["critical", "unknown"]
    assert rated[1][1] == "Evaluation failed: RuntimeError"


def test_a_check_with_a_broken_config_is_rated_unknown(client_db):
    # The unknown in place of the rating must not read what failed the rating.
    client, factory = client_db
    _add_push_check(factory, "chk-a", "agent_resources")
    with factory() as db:
        db.get(MonitorCheck, "chk-a").config = "not json"
        db.commit()

    r = client.post("/agent/srv-1/report", json=_report(cpu=99))
    assert r.status_code == 200, r.text
    with factory() as db:
        st = db.query(MonitorState).filter_by(check_id="chk-a").one()
    assert (st.status, st.message) == ("unknown", "Evaluation failed: JSONDecodeError")
