# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The agent's load gate (R-1268): a collector it held back leaves its checks as they were,
with a note and without the throttle's time limit, for 15 minutes from the gate's begin as
long as self.load_shed says the gate is active, and unknown after that (R-1400);
agent_resources warns from its begin, and the gate's state is a metric."""

import json
from datetime import timedelta

import pytest

from app.core import victoria as victoria_mod
from app.core.time import utcnow_naive
from app.models import MonitorState

from .test_agent_report_v4 import _add_check, _post, _set_state, _state

RATED_LONG_AGO = timedelta(hours=2)


@pytest.fixture()
def client_db(client_db):
    # In pysqlite's legacy mode a SELECT runs outside any transaction, so the router's
    # SAVEPOINT opens one and its RELEASE commits it: a note written without the closing
    # commit would still land. PEP 249 mode keeps an outer transaction open, as Postgres does.
    _, factory = client_db
    with factory.kw["bind"].connect() as conn:
        conn.connection.driver_connection.autocommit = False
    return client_db


@pytest.fixture()
def written(monkeypatch):
    lines = []
    monkeypatch.setattr(victoria_mod.victoria, "write", lambda batch: lines.extend(batch))
    return lines


def _since(ago):
    return (utcnow_naive() - ago).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gate(ago=timedelta(minutes=10), **block):
    return {"active": True, "over": ["load"], "since": _since(ago), **block}


def _shed(*collectors, gate=None, reason="load"):
    entry = {"throttled": True, "reason": reason}
    own = {"collectors": {name: dict(entry) for name in collectors}}
    if gate is not None:
        own["load_shed"] = gate
    return {"resources": {"cpu_percent": 10.0}, "self": own}


def _last_check(factory, check_id):
    with factory() as db:
        return db.query(MonitorState).filter_by(check_id=check_id).one().last_check


def _details(factory, check_id):
    with factory() as db:
        return json.loads(db.query(MonitorState).filter_by(check_id=check_id).one().details)


def test_a_shed_collector_spares_its_checks_beyond_the_throttle_limit(client_db):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", RATED_LONG_AGO)
    rated = _last_check(factory, "chk-docker")

    body = _post(client, _shed("docker", gate=_gate()))

    assert body["checksUpdated"] == 0
    assert _state(factory, "chk-docker") == (
        "ok",
        "All 3 containers healthy (skipped: load shedding)",
    )
    assert _last_check(factory, "chk-docker") == rated


def test_the_note_is_replaced_and_goes_with_the_next_rating(client_db):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy (skipped: minimum spacing)")

    _post(client, _shed("docker", gate=_gate()))
    _post(client, _shed("docker", gate=_gate()))

    assert _state(factory, "chk-docker")[1] == "All 3 containers healthy (skipped: load shedding)"

    running = {"self": {"collectors": {"docker": {"throttled": False}}}}
    body = _post(client, running)

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-docker") == ("unknown", "No Docker data in report")


def test_a_shed_collector_spares_no_check_without_a_rating(client_db):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")

    body = _post(client, _shed("docker", gate=_gate()))

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-docker") == ("unknown", "No Docker data in report")


@pytest.mark.parametrize(
    ("ago", "kept"),
    [
        pytest.param(timedelta(minutes=14, seconds=50), True, id="14-min"),
        pytest.param(timedelta(minutes=15, seconds=5), False, id="15-min"),
        pytest.param(timedelta(hours=26), False, id="26-h"),
        pytest.param(-timedelta(hours=1), True, id="since-ahead"),
    ],
)
def test_a_held_check_goes_unknown_15_minutes_into_the_shedding(client_db, ago, kept):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", RATED_LONG_AGO)
    _add_check(factory, "chk-probe", "probe", {"module": "http"})
    _set_state(factory, "chk-probe", "critical", "HTTP 503", RATED_LONG_AGO)
    rated = _last_check(factory, "chk-docker")

    gate = _gate(ago)
    body = _post(client, _shed("docker", "probes", gate=gate))

    if kept:
        assert body["checksUpdated"] == 0
        assert _state(factory, "chk-docker")[0] == "ok"
        assert _last_check(factory, "chk-docker") == rated
        return
    begin = f"{gate['since'][:10]} {gate['since'][11:16]}"
    unmeasured = f"Not measured: load shedding since {begin} UTC"
    assert body["checksUpdated"] == 2
    assert _state(factory, "chk-docker") == ("unknown", unmeasured)
    assert _state(factory, "chk-probe") == ("unknown", unmeasured)
    assert _last_check(factory, "chk-docker") > rated


def test_an_unmeasured_check_is_rated_again_once_the_shedding_ends(client_db):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", RATED_LONG_AGO)

    _post(client, _shed("docker", gate=_gate(timedelta(minutes=20))))
    _post(client, _shed("docker", gate=_gate(timedelta(minutes=25))))
    assert _state(factory, "chk-docker")[0] == "unknown"

    running = {"self": {"collectors": {"docker": {"throttled": False}}}}
    body = _post(client, running)

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-docker") == ("unknown", "No Docker data in report")


def test_the_limit_leaves_the_checks_of_running_collectors_alone(client_db):
    client, factory = client_db
    _add_check(factory, "chk-zfs", "zfs_health")
    _set_state(factory, "chk-zfs", "ok", "Pool healthy", RATED_LONG_AGO)

    body = _post(client, _shed("docker", gate=_gate(timedelta(hours=1))))

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-zfs") == ("unknown", "No ZFS data in report")


def test_shed_probes_spare_the_probe_checks(client_db):
    client, factory = client_db
    _add_check(factory, "chk-probe", "probe", {"module": "http"})
    _set_state(factory, "chk-probe", "critical", "HTTP 503", RATED_LONG_AGO)

    body = _post(client, _shed("probes", gate=_gate()))

    assert body["checksUpdated"] == 0
    assert _state(factory, "chk-probe") == ("critical", "HTTP 503 (skipped: load shedding)")


@pytest.mark.parametrize(
    ("gate", "reason"),
    [
        pytest.param(None, "load", id="no-block"),
        pytest.param(_gate(active=False), "load", id="inactive"),
        pytest.param(_gate(active="true"), "load", id="active-text"),
        pytest.param(_gate(since=None), "load", id="no-since"),
        pytest.param(_gate(since="12.11.2026 10:00"), "load", id="since-garbage"),
        pytest.param(_gate(since=1762900000), "load", id="since-number"),
        pytest.param(_gate(), "busy", id="other-reason"),
        pytest.param(_gate(), None, id="no-reason"),
    ],
)
def test_without_an_active_gate_the_throttle_limit_holds(client_db, gate, reason):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", timedelta(minutes=46))

    body = _post(client, _shed("docker", gate=gate, reason=reason))

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-docker") == ("unknown", "No Docker data in report")


def test_a_shed_collector_spares_only_its_own_checks(client_db):
    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", RATED_LONG_AGO)
    _add_check(factory, "chk-zfs", "zfs_health")
    _set_state(factory, "chk-zfs", "ok", "Pool healthy", RATED_LONG_AGO)

    body = _post(client, _shed("zfs", gate=_gate()))

    assert body["checksUpdated"] == 1
    assert _state(factory, "chk-zfs") == ("ok", "Pool healthy (skipped: load shedding)")
    assert _state(factory, "chk-docker") == ("unknown", "No Docker data in report")


@pytest.mark.parametrize(
    ("block", "line"),
    [
        pytest.param(_gate(), "monitor_agent_load_shed,server_id=srv-1 value=1i", id="active"),
        pytest.param(
            {"active": False, "over": [], "values": {}},
            "monitor_agent_load_shed,server_id=srv-1 value=0i",
            id="inactive",
        ),
        pytest.param({"active": "yes"}, None, id="active-text"),
        pytest.param({}, None, id="empty"),
        pytest.param(["active"], None, id="list"),
    ],
)
def test_the_gate_state_is_a_metric(client_db, written, block, line):
    client, _ = client_db

    _post(client, {"self": {"load_shed": block}})

    lines = [row.rsplit(" ", 1)[0] for row in written if row.startswith("monitor_agent_load_shed")]
    assert lines == ([line] if line else [])


def test_a_report_without_the_block_writes_no_gate_metric(client_db, written):
    client, _ = client_db

    _post(client, {"resources": {"cpu_percent": 10.0}, "self": {"collectors": {}}})

    assert not [row for row in written if row.startswith("monitor_agent_load_shed")]


@pytest.mark.parametrize(
    ("ago", "minutes"),
    [
        pytest.param(timedelta(seconds=20), 0, id="0-min"),
        pytest.param(timedelta(minutes=30, seconds=5), 30, id="30-min"),
        pytest.param(timedelta(hours=26), 26 * 60, id="26-h"),
        pytest.param(-timedelta(hours=1), 0, id="since-ahead"),
    ],
)
def test_agent_resources_warns_from_the_begin_of_shedding(client_db, ago, minutes):
    client, factory = client_db
    _add_check(factory, "chk-res", "agent_resources", {"cpu_warn": 80, "cpu_crit": 95})

    gate = _gate(ago)
    _post(client, _shed("docker", gate=gate))

    begin = f"{gate['since'][:10]} {gate['since'][11:16]}"
    assert _state(factory, "chk-res") == (
        "warning",
        f"Load shedding since {begin} UTC ({minutes} min)",
    )
    assert _details(factory, "chk-res").get("problems", {}) == {"load_shed": "warning"}


def test_agent_resources_keeps_a_critical_status_while_shedding(client_db):
    client, factory = client_db
    _add_check(factory, "chk-res", "agent_resources", {"cpu_warn": 80, "cpu_crit": 95})

    report = _shed("docker", gate=_gate())
    report["resources"]["cpu_percent"] = 99.0
    _post(client, report)

    rated, message = _state(factory, "chk-res")
    assert rated == "critical"
    assert message.startswith("CPU 99.0% (>=95%)")
    assert "Load shedding since" in message
    assert _details(factory, "chk-res")["problems"] == {
        "cpu": "critical",
        "load_shed": "warning",
    }


@pytest.mark.parametrize(
    "gate",
    [
        pytest.param(_gate(timedelta(hours=1), active=False), id="inactive"),
        pytest.param(_gate(timedelta(hours=1), since="yesterday"), id="since-garbage"),
        pytest.param(None, id="no-block"),
    ],
)
def test_agent_resources_does_not_warn_without_an_active_gate(client_db, gate):
    client, factory = client_db
    _add_check(factory, "chk-res", "agent_resources", {"cpu_warn": 80, "cpu_crit": 95})

    _post(client, _shed("docker", gate=gate))

    assert _state(factory, "chk-res") == ("ok", "CPU 10.0%")
    assert "load_shed" not in _details(factory, "chk-res").get("problems", {})


def test_a_rerating_keeps_a_check_unmeasured_by_the_load_gate(client_db):
    # R-1930: an exception's change rates the check again from the same report, unmeasured
    # as the report rated it, not "no data".
    from app.models import MonitorCheck
    from app.routers.agent import rerate_push_check

    client, factory = client_db
    _add_check(factory, "chk-docker", "docker_health")
    _set_state(factory, "chk-docker", "ok", "All 3 containers healthy", RATED_LONG_AGO)
    _post(client, _shed("docker", gate=_gate(timedelta(minutes=20))))
    status, message = _state(factory, "chk-docker")
    assert status == "unknown" and message.startswith("Not measured: load shedding")

    with factory() as db:
        rated, _ = rerate_push_check(db, db.get(MonitorCheck, "chk-docker"))

    assert rated
    assert _state(factory, "chk-docker") == (status, message)
