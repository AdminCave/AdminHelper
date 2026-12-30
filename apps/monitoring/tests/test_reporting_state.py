# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""What a check reports while an exception mutes some of its objects or rules (R-1903): the
report is rated a second time without them and damped on its own (MonitorState.reporting);
the state, its colour and its objects stay those of the whole check."""

import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app import alerter, objects
from app.bell_catch_up import catch_up_bell
from app.core.time import utcnow_naive
from app.models import MonitorCheck, MonitorException, MonitorObjectState, MonitorState
from app.routers import agent as agent_router

CHECK = "chk-res"
BAD, GOOD = 97, 10


@pytest.fixture()
def world(client_db, monkeypatch):
    """A resources check of two disks that takes two runs to raise and two to clear, and the
    bell: push(data=…, srv=…) sends a report, events() what the bell got since."""
    client, factory = client_db
    posts = []
    monkeypatch.setattr(alerter, "SERVER_HUB_URL", "http://hub:8080")
    monkeypatch.setattr(alerter, "INTERNAL_API_KEY", "secret")
    monkeypatch.setattr(alerter, "post_hub_event", lambda p, label: posts.append(p) or True)

    def add_check(ident, check_type, config):
        with factory() as db:
            db.add(
                MonitorCheck(
                    id=ident,
                    server_id="srv-1",
                    name=ident,
                    check_type=check_type,
                    config=json.dumps(config),
                    severity="critical",
                    consecutive_fails=2,
                    consecutive_oks=2,
                )
            )
            db.commit()

    def report(body, runs=1):
        for _ in range(runs):
            r = client.post("/agent/srv-1/report", json=body)
            assert r.status_code == 200, r.text

    def push(runs=1, **disks):
        disks = [{"mount": f"/{m}", "fstype": "ext4", "percent": p} for m, p in disks.items()]
        report({"resources": {"cpu_percent": 10, "disks": disks}}, runs)

    def mute(ident="mute", mount="/data", **kw):
        """A no_notify exception on a mount, stored as if its window had just opened."""
        scope = {"scope_kind": "object", "object_kind": "mount", "object_pattern": mount}
        values = {"check_id": CHECK, "effect": "no_notify", "duration_kind": "permanent", **scope}
        with factory() as db:
            db.add(MonitorException(id=ident, server_id="srv-1", origin="api", **{**values, **kw}))
            db.commit()

    def end(ident="mute"):
        with factory() as db:
            db.get(MonitorException, ident).ended_at = utcnow_naive()
            db.commit()

    def events():
        catch_up_bell()
        out = [(p["new_status"], p["title"].split("] ")[1]) for p in posts]
        world.bodies = [p["body"] for p in posts]
        posts.clear()
        return out

    def state(ident=CHECK):
        """(status of the check, last reported status)"""
        with factory() as db:
            row = db.get(MonitorState, ident)
            return row.status, row.notified_status

    def reporting(ident=CHECK):
        with factory() as db:
            text = db.get(MonitorState, ident).reporting
            return None if text is None else json.loads(text)

    add_check(CHECK, "agent_resources", {})
    world = SimpleNamespace(
        client=client, factory=factory, add_check=add_check, report=report, push=push,
        mute=mute, end=end, events=events, state=state, reporting=reporting, bodies=[],
    )  # fmt: skip
    return world


_RAISED = [("critical", f"CRITICAL: {CHECK}")]
_CLEARED = [("ok", f"RECOVERY: {CHECK}")]
_CLOSED = [("ok", f"{CHECK}: closed by an exception")]


def test_without_an_exception_nothing_is_kept_apart(world):
    world.push(runs=2, data=BAD, srv=GOOD)
    assert (world.state(), world.reporting()) == (("critical", "critical"), None)
    assert world.events() == _RAISED


def test_a_muted_disk_is_shown_and_not_reported_the_other_is(world):
    world.mute()
    world.push(runs=3, data=BAD, srv=GOOD)
    assert world.state() == ("critical", "ok")
    assert world.events() == []
    with world.factory() as db:
        muted = db.get(MonitorObjectState, (CHECK, "srv-1/mount//data"))
        assert (muted.status, muted.excluded) == ("critical", None)

    # The other one takes its own two runs, though the check has long been critical.
    world.push(data=BAD, srv=BAD)
    assert world.events() == []
    assert world.reporting()["fail_count"] == 1
    world.push(data=BAD, srv=BAD)
    assert world.events() == _RAISED
    assert "/srv" in world.bodies[0] and "/data" not in world.bodies[0]

    # And its own two to clear, while the check stays critical.
    world.push(data=BAD, srv=GOOD)
    assert world.events() == []
    world.push(data=BAD, srv=GOOD)
    assert (world.events(), world.state()) == (_CLEARED, ("critical", "ok"))
    assert "/data" not in world.bodies[0]


def test_an_exception_over_one_of_two_reported_disks_changes_nothing(world):
    """The other has failed as long as the check: it neither counts as back nor is it
    reported a second time."""
    world.push(runs=5, data=BAD, srv=BAD)
    assert world.events() == _RAISED

    world.mute()
    world.push(runs=3, data=BAD, srv=BAD)
    assert (world.events(), world.state()) == ([], ("critical", "critical"))
    assert world.reporting()["status"] == "critical"

    world.push(runs=2, data=BAD, srv=GOOD)
    assert (world.events(), world.state()) == (_CLEARED, ("critical", "ok"))


def test_an_exception_over_the_reported_disk_closes_the_alarm_and_its_end_raises_it(world):
    world.push(runs=2, data=BAD, srv=GOOD)
    assert world.events() == _RAISED

    now = utcnow_naive()
    world.mute(duration_kind="once", starts_at=now, ends_at=now + timedelta(hours=1))
    world.push(data=BAD, srv=GOOD)
    # At once and without a recovery: nothing is OK again.
    assert (world.state(), world.events()) == (("critical", "ok"), _CLOSED)
    world.push(runs=2, data=BAD, srv=GOOD)
    assert world.events() == []

    world.end()
    world.push(data=BAD, srv=GOOD)
    # It has been bad all along: no run is counted anew.
    assert (world.events(), world.reporting()) == (_RAISED, None)


def test_a_window_over_a_healthy_disk_keeps_no_recovery_quiet(world):
    world.push(runs=2, data=GOOD, srv=BAD)
    assert world.events() == _RAISED

    world.mute()
    world.push(data=GOOD, srv=GOOD)
    assert world.events() == []
    world.push(data=GOOD, srv=GOOD)
    assert world.events() == _CLEARED


def test_what_another_exception_gives_back_is_reported_at_once(world):
    world.mute("one", "/data")
    world.mute("two", "/srv")
    world.push(runs=3, data=BAD, srv=BAD)
    assert (world.events(), world.reporting()["status"]) == ([], "ok")

    world.end("two")
    world.push(data=BAD, srv=BAD)
    assert world.events() == _RAISED
    assert "/srv" in world.bodies[0] and "/data" not in world.bodies[0]


def test_another_exception_leaves_the_counters_of_the_rest(world):
    """One over a healthy disk begins as a third disk fails: that one takes its own two runs,
    though the check has been critical for long."""
    world.mute()
    world.push(runs=4, data=BAD, srv=GOOD, tmp=GOOD)

    world.mute("two", "/srv")
    world.push(data=BAD, srv=GOOD, tmp=BAD)
    assert world.reporting()["muted"] == ["srv-1/mount//data", "srv-1/mount//srv"]
    assert (world.reporting()["fail_count"], world.events()) == (1, [])
    world.push(data=BAD, srv=GOOD, tmp=BAD)
    assert world.events() == _RAISED


def test_a_condition_that_does_not_hold_mutes_nothing(world):
    condition = {"cond_check_id": CHECK, "cond_object_key": "srv-1/mount//srv"}
    world.mute(**condition, cond_field="status", cond_value="critical")
    world.push(runs=2, data=BAD, srv=GOOD)
    assert (world.events(), world.reporting()) == (_RAISED, None)


def test_a_no_rating_of_the_same_disk_goes_first(world):
    world.mute()
    world.mute("rating", effect="no_rating")
    world.push(runs=2, data=BAD, srv=GOOD)
    with world.factory() as db:
        assert db.get(MonitorObjectState, (CHECK, "srv-1/mount//data")).excluded == "rating"
    assert (world.state()[0], world.events()) == ("ok", [])


def test_a_run_not_measured_goes_on_from_what_was_reported(world, monkeypatch):
    world.mute()
    world.push(runs=2, data=BAD, srv=BAD)
    assert world.events() == _RAISED

    with monkeypatch.context() as m:
        m.setattr(agent_router, "_unmeasured", lambda *a: "Not measured")
        # A second exception begins meanwhile: only a rating tells what it mutes.
        world.mute("late", "/srv")
        world.push(data=BAD, srv=BAD)
        rest = world.reporting()
        assert (rest["muted"], rest["last_raw_status"]) == (["srv-1/mount//data"], "unknown")
        assert rest["status"] == "critical"
        assert world.events() == []

    world.push(data=BAD, srv=BAD)
    assert world.reporting()["muted"] == ["srv-1/mount//data", "srv-1/mount//srv"]
    assert (world.state(), world.events()) == (("critical", "ok"), _CLOSED)


def test_a_check_switched_on_again_starts_without_the_old_counts(world):
    world.mute()
    world.push(runs=2, data=BAD, srv=BAD)
    assert world.events() == _RAISED
    assert world.client.post(f"/checks/{CHECK}/toggle").status_code == 200
    assert world.client.post(f"/checks/{CHECK}/toggle").status_code == 200
    assert world.reporting() is None
    world.events()

    world.push(data=BAD, srv=BAD)
    assert (world.reporting()["fail_count"], world.events()) == (1, [])


@pytest.fixture()
def probe(world):
    """A probe with two rules, the critical one firing and reported: push(at, queue) sends its
    run `at` seconds later, mute(…) an exception over that rule."""
    rules = [
        {"field": "queue", "op": "gt", "value": 10, "level": "warning"},
        {"field": "errors", "op": "gt", "value": 0, "level": "critical"},
    ]
    config = {"sensor": "http", "interval_s": 300, "fields": ["queue", "errors"], "rules": rules}
    world.add_check("chk-p", "probe", config)
    began = int(time.time()) - 100

    def push(at, queue=1, status="ok"):
        result = {"ts": began + at, "duration_ms": 1, "status": status, "error": ""}
        result["values"] = {"queue": queue, "errors": 5}
        world.report({"probes": {"chk-p": result}})

    push(0)
    push(10)
    assert world.events() == [("critical", "CRITICAL: chk-p")]
    with world.factory() as db:
        key = json.loads(db.get(MonitorState, "chk-p").details)["firing"][0]
    rule = {"scope_kind": "rule", "object_kind": None, "object_pattern": None, "rule_key": key}
    return SimpleNamespace(
        push=push, key=key, mute=lambda **kw: world.mute(check_id="chk-p", **rule, **kw)
    )


@pytest.mark.parametrize("effect", ["no_notify", "no_rating"])
def test_an_exception_that_begins_in_a_run_without_a_rating_reports_no_recovery(
    world, probe, effect
):
    """The sensor is refused as it begins: the first run that rates takes the rule out."""
    probe.mute(effect=effect)
    probe.push(20, status="denied")
    assert (world.events(), world.reporting("chk-p")) == ([], None)
    probe.push(30)
    assert world.events() == [("ok", "chk-p: closed by an exception")]
    probe.push(40)
    assert world.events() == []


def test_a_muted_rule_of_a_probe_is_rated_and_not_reported(world, probe):
    push, key = probe.push, probe.key
    probe.mute()
    push(20)
    assert world.events() == [("ok", "chk-p: closed by an exception")]
    details = world.client.get("/checks/chk-p").json()["state"]["details"]
    assert details["muted"] == [{"key": key, "exception": "mute"}]
    assert (details["firing"], "excepted" in details) == ([key], False)

    # The same run sent again counts once, for what is reported too.
    push(30, 20)
    push(30, 20)
    assert (world.events(), world.reporting("chk-p")["fail_count"]) == ([], 1)
    push(40, 20)
    assert world.events() == [("warning", "WARNING: chk-p")]
    assert world.state("chk-p") == ("critical", "warning")

    # A report without its result tells nothing of the rule.
    world.report({"probes": {}})
    assert (world.reporting("chk-p")["muted"], world.events()) == ([key], [])


_OVER_DATA = {
    "scope_kind": "object",
    "scope_value": CHECK,
    "object_kind": "mount",
    "object_pattern": "/data",
    "effect": "no_notify",
    "duration_kind": "permanent",
    "reason": "swap on friday",
}


def test_one_that_moves_to_another_check_gives_back_what_it_muted(world):
    world.push(runs=2, data=BAD, srv=GOOD)
    exception = world.client.post("/exceptions", json=_OVER_DATA).json()["id"]
    assert world.state() == ("critical", "ok")
    world.events()

    world.add_check("chk-2", "agent_resources", {})
    moved = {**_OVER_DATA, "scope_value": "chk-2"}
    assert world.client.put(f"/exceptions/{exception}", json=moved).status_code == 200
    assert (world.reporting(), world.state()) == (None, ("critical", "critical"))
    assert _RAISED[0] in world.events()


@pytest.mark.parametrize("rerated", [True, False])
@pytest.mark.parametrize("effect", ["no_notify", "no_rating"])
def test_one_changed_to_the_reported_disk_closes_the_alarm(world, effect, rerated):
    """The exception stays the same one, what it takes out does not. Without the last report
    (the service restarted) the next one tells."""
    body = {**_OVER_DATA, "effect": effect}
    exception = world.client.post("/exceptions", json={**body, "object_pattern": "/srv"}).json()
    world.push(runs=2, data=BAD, srv=GOOD)
    assert world.events() == _RAISED
    if not rerated:
        agent_router._last_reports.clear()
    assert world.client.put(f"/exceptions/{exception['id']}", json=body).status_code == 200
    seen = world.events()
    for _ in range(3):
        world.push(data=BAD, srv=GOOD)
        seen += world.events()
    assert seen == _CLOSED


@pytest.mark.parametrize("rerated", [True, False])
def test_what_a_changed_one_gives_back_is_reported_at_once(world, rerated):
    exception = world.client.post("/exceptions", json=_OVER_DATA).json()["id"]
    world.push(runs=4, data=BAD, srv=GOOD)
    assert world.events() == []
    if not rerated:
        agent_router._last_reports.clear()
    changed = {**_OVER_DATA, "object_pattern": "/srv"}
    assert world.client.put(f"/exceptions/{exception}", json=changed).status_code == 200
    if not rerated:
        assert world.events() == []
        world.push(data=BAD, srv=GOOD)
    assert world.events() == _RAISED


def test_what_a_report_leaves_out_stays_muted(world):
    """Reports without disks tell nothing of them: neither is the muted one given back nor
    does it begin anew with the next that names it."""
    world.mute()
    world.push(runs=2, data=BAD, srv=BAD)
    assert world.events() == _RAISED
    muted = world.reporting()["muted"]
    world.report({"resources": {"cpu_percent": 10}})
    assert (world.reporting()["muted"], world.events()) == (muted, [])
    world.push(runs=2, data=BAD, srv=BAD)
    assert (world.reporting()["muted"], world.events()) == (muted, [])
    # A complete one without the disk: it is gone, not muted, and the other goes on.
    cpu_and_memory = {"cpu_percent": 10, "memory_percent": 10}
    disks = [{"mount": "/srv", "fstype": "ext4", "percent": BAD}]
    world.report({"resources": {**cpu_and_memory, "disks": disks}})
    assert (world.reporting()["muted"], world.events()) == ([], [])


@pytest.fixture()
def services(world):
    """A services check that hears only of the units that are not well: failed(…) sends a
    report that names them, mute(unit) an exception over one."""
    world.add_check("svc", "service_process", {"mode": "auto"})

    def failed(*units, inactive=()):
        world.report({"systemd": {"failed": list(units), "enabled_inactive": list(inactive)}})

    def mute(unit, ident="mute"):
        world.mute(ident, check_id="svc", object_kind="service", object_pattern=unit)

    return SimpleNamespace(failed=failed, mute=mute)


def test_a_muted_unit_that_is_well_again_is_no_longer_held_as_muted(world, services):
    """Its exception ended while it was well: a new failure takes its own two runs, however
    long another muted unit has been down."""
    services.mute("b.service")
    services.mute("a.service", "two")
    for units in [("a.service", "b.service")] * 2 + [("b.service",)]:
        services.failed(*units)
    assert world.reporting("svc")["muted"] == ["srv-1/service/b.service"]
    world.end("two")
    services.failed("b.service")
    assert world.events() == []

    services.failed("a.service", "b.service")
    assert (world.events(), world.reporting("svc")["fail_count"]) == ([], 1)
    services.failed("a.service", "b.service")
    assert world.events() == [("critical", "CRITICAL: svc")]


def test_a_muted_unit_that_recovers_reports_nothing_of_its_own(world, services):
    """Another unit is down for its first run as it does: that one is neither reported with
    the status nor with the runs of the muted one."""
    services.mute("b.service")
    for _ in range(3):
        services.failed("b.service")
    services.failed("b.service", inactive=["a.service"])
    assert (world.state("svc"), world.events()) == (("critical", "ok"), [])
    services.failed(inactive=["c.timer"])
    assert (world.reporting("svc")["muted"], world.reporting("svc")["fail_count"]) == ([], 2)
    assert world.events() == [("warning", "WARNING: svc")]


def test_a_muted_unit_that_recovers_leaves_the_first_run_of_another_unreported(world, services):
    services.mute("b.service")
    for _ in range(3):
        services.failed("b.service")
    services.failed(inactive=["a.service"])
    assert (world.reporting("svc")["fail_count"], world.events()) == (1, [])


@pytest.mark.parametrize("cut", [False, True])
def test_units_of_ever_new_names_do_not_add_up(world, services, monkeypatch, cut):
    """Whether the report tells that the others are well or its list was cut (an entry that
    is none): what is kept of them ends with the rows of the check."""
    monkeypatch.setattr(objects, "MAX_ROWS", 30)
    services.mute("run-*")
    for n in range(12):
        units = [f"run-{n}-{i}.service" for i in range(10)]
        body = {"failed": units, "enabled_inactive": None if cut else []}
        world.report({"systemd": body})
    # Its own ten, and next to them at most what the check has rows for.
    assert len(world.reporting("svc")["muted"]) <= (40 if cut else 10)
    services.failed()
    assert world.reporting("svc")["muted"] == []


def test_one_that_matches_no_object_leaves_the_check_as_it_is(world):
    world.mute(mount="/gone")
    world.push(runs=2, data=BAD, srv=GOOD)
    assert (world.reporting(), world.events()) == (None, _RAISED)


def test_through_the_api_it_holds_at_once_and_marks_its_object(world):
    world.push(runs=2, data=BAD, srv=GOOD)
    assert world.events() == _RAISED
    body = _OVER_DATA
    r = world.client.post("/exceptions", json=body)
    assert r.status_code == 201, r.text
    assert (r.json()["affected"], r.json()["state"]) == (1, "active")
    assert (world.state(), world.events()) == (("critical", "ok"), _CLOSED)

    objects = {o["name"]: o for o in world.client.get("/objects").json()}
    assert objects["/srv"]["exception"] is None
    shown = objects["/data"]
    # Its colour, its values and its place stay: only the notification is off.
    assert (shown["status"], next(iter(objects))) == ("critical", "/data")
    assert any(m["value"] == BAD for m in shown["metrics"])
    mark = {k: shown["exception"][k] for k in ("id", "effect", "scopeKind", "reason")}
    assert mark == {
        "id": r.json()["id"],
        "effect": "no_notify",
        "scopeKind": "object",
        "reason": "swap on friday",
    }

    assert world.client.delete(f"/exceptions/{r.json()['id']}").status_code == 204
    assert (world.state(), world.events()) == (("critical", "critical"), _RAISED)
