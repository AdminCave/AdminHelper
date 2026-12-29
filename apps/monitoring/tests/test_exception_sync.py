# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The checks follow the exceptions that come and go by themselves (R-1903): a skip with a
duration, or of a check type, a server or a tag, stops and starts them without a request."""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app import bell_catch_up, exception_sync
from app import scheduler as sched
from app.check_engine import apply_result
from app.core import database
from app.exception_scope import check_runs, load_muting
from app.models import (
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
)
from app.template_sync import apply_scheduler_actions

from ._helpers import server_skip, standing_skip
from .test_check_engine_concurrency import DB_URL, pg_sessionmaker  # noqa: F401

# A Monday, half an hour before the nightly window below.
EVENING = datetime(2026, 11, 23, 21, 30)
DAY = timedelta(days=1)
# 22:00 to 06:00 UTC, every day.
NIGHTLY = {
    "duration_kind": "weekly",
    "weekdays": json.dumps(list(range(7))),
    "start_time": "22:00",
    "duration_minutes": 480,
    "timezone": "UTC",
}


class _Clock:
    now = EVENING

    def __call__(self):
        return self.now


@pytest.fixture()
def clock(monkeypatch):
    """The time the sync and the scheduler's due dates read."""
    clock = _Clock()

    class _Datetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now.replace(tzinfo=UTC) if tz else clock.now

    monkeypatch.setattr(exception_sync, "utcnow_naive", clock)
    monkeypatch.setattr(sched, "datetime", _Datetime)
    return clock


@pytest.fixture()
def jobs(monkeypatch):
    """The scheduler, paused: next_run(check id) is when the check's job runs next (naive
    UTC), None without a job."""
    paused = BackgroundScheduler(timezone="UTC", executors=sched.executors())
    paused.start(paused=True)
    monkeypatch.setattr(sched, "scheduler", paused)
    monkeypatch.setattr(sched, "loaded_at", None)  # load_all_checks sets it for the process

    def next_run(check_id):
        job = paused.get_job(f"mon_{check_id}")
        return None if job is None else job.next_run_time.replace(tzinfo=None)

    yield next_run
    paused.shutdown(wait=False)


@pytest.fixture()
def db(monkeypatch, db_engine, clock, jobs):
    factory = sessionmaker(bind=db_engine, autoflush=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    session = factory()
    yield session
    session.close()


def _check(db, id="c1", *, server_id="srv-1", check_type="http", interval="5m", state=None, **kw):
    """A check that runs, scheduled, with a state when one is given."""
    db.add(
        MonitorCheck(
            id=id,
            server_id=server_id,
            name=id,
            check_type=check_type,
            config="{}",
            interval=interval,
            severity="critical",
            consecutive_fails=3,
            consecutive_oks=2,
            enabled=True,
            created_at=EVENING - DAY,
            **kw,
        )
    )
    db.flush()
    if state is not None:
        db.add(MonitorState(check_id=id, since=EVENING - DAY, **state))
    db.commit()
    sched.add_check(id, interval, check_type)


def _mark(db, id="c1"):
    return db.query(MonitorCheck.skipped_by).filter(MonitorCheck.id == id).scalar()


def _state(db, id="c1"):
    db.expire_all()
    return db.get(MonitorState, id)


def _at(clock, db, when):
    clock.now = when
    exception_sync.settle(db)


def test_a_window_stops_a_check_and_starts_it_again(db, clock, jobs):
    _check(db, state={"status": "critical", "notified_status": "critical", "fail_count": 5})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()

    _at(clock, db, EVENING)
    assert (_mark(db), jobs("c1") is not None) == (None, True)

    _at(clock, db, EVENING + timedelta(minutes=31))
    assert (_mark(db), jobs("c1")) == ("window", None)
    # The problem reported before the window is closed; what is there after it is reported.
    assert (_state(db).status, _state(db).notified_status) == ("critical", "ok")

    morning = EVENING + timedelta(hours=8, minutes=31)
    _at(clock, db, morning)
    assert _mark(db) is None
    assert jobs("c1") is not None
    state = _state(db)
    assert (state.status, state.since, state.notified_status) == ("unknown", morning, "ok")
    assert db.get(MonitorCheck, "c1").updated_at == morning


def test_after_a_window_nothing_is_left_of_what_a_muted_disk_left_to_report(db, clock, jobs):
    """A "do not report" of one disk rates the others apart (MonitorState.reporting): what it
    last said is as old as the state, and no problem is reported from it."""
    rest = {"status": "critical", "message": "", "muted": ["srv-1/mount//data"]}
    _check(db, state={"status": "critical", "notified_status": "critical"})
    _state(db).reporting = json.dumps(rest)
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()
    _at(clock, db, EVENING + timedelta(hours=1))
    assert _state(db).notified_status == "ok"
    _at(clock, db, EVENING + timedelta(hours=9))
    assert _state(db).to_report()[0] == "unknown"


def test_a_daily_check_with_a_nightly_window_runs_and_reports(db, clock, jobs):
    # Its period begun anew each morning, it would never run; its failures forgotten each
    # night, it would never reach three.
    last = EVENING - timedelta(hours=22)
    _check(db, interval="24h", state={"status": "ok", "notified_status": "ok", "last_check": last})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()
    # Due during the first night.
    db.get(MonitorState, "c1").last_check = EVENING + timedelta(hours=3) - DAY
    db.commit()

    decisions = []
    for night in range(4):
        _at(clock, db, EVENING + night * DAY + timedelta(minutes=31))
        assert jobs("c1") is None
        morning = EVENING + night * DAY + timedelta(hours=8, minutes=31)
        _at(clock, db, morning)
        due = jobs("c1")
        assert morning <= due <= morning + timedelta(minutes=1), f"night {night}: due {due}"
        # The run of that morning fails.
        check, state = db.get(MonitorCheck, "c1"), _state(db)
        decisions.append(apply_result(db, check, state, "critical", "down", None, due)[2])
        db.commit()

    assert decisions == ["skip", "skip", "notify", "notify"]


def test_a_check_not_yet_due_keeps_its_phase(db, clock, jobs):
    last = EVENING - timedelta(hours=1)
    _check(db, interval="24h", state={"status": "ok", "last_check": last})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()

    _at(clock, db, EVENING + timedelta(minutes=31))
    _at(clock, db, EVENING + timedelta(hours=8, minutes=31))
    assert jobs("c1") == last + DAY


def test_a_check_made_during_a_window_and_never_run_counts_from_its_making(db, clock, jobs):
    _check(db, interval="24h")
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()

    _at(clock, db, EVENING + timedelta(minutes=31))
    morning = EVENING + timedelta(hours=8, minutes=31)
    _at(clock, db, morning)
    assert morning <= jobs("c1") <= morning + timedelta(minutes=1)


def test_the_heartbeat_waits_a_full_period_after_a_window(db, clock, jobs):
    # Run at once, it would rate the last report from before the window as silence.
    _check(db, check_type="agent_ping", state={"status": "ok", "last_check": EVENING})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()

    _at(clock, db, EVENING + timedelta(minutes=31))
    assert jobs("c1") is None
    before = datetime.now(UTC).replace(tzinfo=None)
    _at(clock, db, EVENING + timedelta(hours=8, minutes=31))
    assert jobs("c1") >= before + timedelta(minutes=5)


def test_a_restart_in_and_after_a_window_loses_nothing(db, clock, jobs, monkeypatch):
    _check(db, state={"status": "ok", "last_check": EVENING})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()

    def restart(when):
        """What the service does at start, in its order, with an empty scheduler."""
        sched.scheduler.remove_all_jobs()
        clock.now = when
        exception_sync.sync_exceptions(starting=True)
        sched.load_all_checks()

    # Down as the window opened: the start stops the check before it is scheduled.
    restart(EVENING + timedelta(hours=1))
    assert (_mark(db), jobs("c1")) == ("window", None)
    restart(EVENING + timedelta(hours=2))
    assert (_mark(db), jobs("c1")) == ("window", None)
    # Down as it closed.
    restart(EVENING + timedelta(hours=9))
    db.rollback()
    assert _mark(db) is None
    assert jobs("c1") is not None


def test_a_check_a_template_sync_took_the_job_of_gets_it_back(db, clock, jobs):
    # The template sync read the check as held, the window ended, then it applied what it
    # had collected: the marks agree, and the check would never run again.
    last = EVENING - timedelta(hours=1)
    _check(db, interval="24h", state={"status": "ok", "last_check": last})
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()
    _at(clock, db, EVENING + timedelta(minutes=31))
    _at(clock, db, EVENING + timedelta(hours=8, minutes=31))
    apply_scheduler_actions([("remove", "c1", None, None)])
    assert jobs("c1") is None

    exception_sync.sync_exceptions()
    assert jobs("c1") == last + DAY


def test_only_a_check_that_runs_by_the_scheduler_gets_a_job_back(db, clock, jobs):
    _check(db, "pushed", server_id="srv-2", check_type="agent_resources")
    _check(db, "off", server_id="srv-2")
    _check(db, "held")
    _check(db, "odd", server_id="srv-2")
    db.get(MonitorCheck, "odd").interval = "7m"
    db.add_all([standing_skip("off"), server_skip("srv-1")])
    db.commit()
    for id in ("off", "held", "odd"):
        sched.remove_check(id)

    exception_sync.sync_exceptions()
    assert sched.scheduled_checks() == set()


def test_a_tag_that_comes_and_goes_stops_and_starts_the_checks_of_its_server(db, clock, jobs):
    _check(db)
    _check(db, "c2", server_id="srv-2")
    db.add(
        MonitorException(
            id="lab",
            scope_kind="tag",
            tag="lab",
            effect="skip",
            duration_kind="permanent",
            origin="api",
        )
    )
    db.commit()
    exception_sync.settle(db)
    assert (_mark(db), _mark(db, "c2")) == (None, None)

    db.add(MonitorServerTag(server_id="srv-1", tag="lab"))
    db.commit()
    exception_sync.settle(db)
    assert (_mark(db), _mark(db, "c2")) == ("lab", None)
    assert (jobs("c1"), jobs("c2") is not None) == (None, True)

    db.query(MonitorServerTag).delete()
    db.commit()
    exception_sync.settle(db)
    assert (_mark(db), jobs("c1") is not None) == (None, True)


def test_a_check_made_under_a_skip_is_taken_out_with_the_next_sync(db, clock, jobs):
    db.add(server_skip("srv-1"))
    db.commit()
    exception_sync.settle(db)
    _check(db)
    assert jobs("c1") is not None

    exception_sync.settle(db)
    assert (_mark(db), jobs("c1")) == ("window", None)


def test_a_mark_whose_exception_is_gone_is_cleared(db, clock, jobs):
    # Its row deleted (server cleanup, retention), the check would stay silent and be listed
    # as running.
    _check(db, skipped_by="gone")
    sched.remove_check("c1")

    exception_sync.settle(db)
    assert (_mark(db), jobs("c1") is not None) == (None, True)


@pytest.mark.parametrize("off", ["switch", "column"])
def test_a_window_over_a_check_that_is_off_changes_its_mark_only(db, clock, jobs, off):
    _check(db, state={"status": "ok", "fail_count": 0})
    if off == "switch":
        db.add(standing_skip("c1"))
    else:
        db.get(MonitorCheck, "c1").enabled = False
    db.add(server_skip("srv-1", **NIGHTLY))
    db.commit()
    sched.remove_check("c1")

    _at(clock, db, EVENING + timedelta(minutes=31))
    assert _mark(db) == "window"
    _at(clock, db, EVENING + timedelta(hours=9))
    assert (_mark(db), jobs("c1"), _state(db).status) == (None, None, "ok")
    assert not check_runs(db, db.get(MonitorCheck, "c1"))


def test_a_skip_that_takes_over_from_another_starts_nothing(db, clock, jobs):
    # The narrower one ends, the wider still holds the check.
    _check(db, state={"status": "ok"})
    own = {"scope_kind": "check", "server_id": None, "check_id": "c1"}
    ends = {"duration_kind": "once", "starts_at": EVENING, "ends_at": EVENING + timedelta(hours=1)}
    narrow = server_skip("srv-1", id="narrow", **ends)
    for key, value in own.items():
        setattr(narrow, key, value)
    db.add_all([narrow, server_skip("srv-1")])
    db.commit()

    _at(clock, db, EVENING)
    assert _mark(db) == "narrow"
    _at(clock, db, EVENING + timedelta(hours=2))
    assert (_mark(db), jobs("c1"), _state(db).status) == ("window", None, "ok")


def test_one_check_that_fails_keeps_no_other_from_following(db, clock, jobs, monkeypatch):
    for id in ("c1", "c2", "c3"):
        _check(db, id)
    db.add(server_skip("srv-1"))
    db.commit()
    real = exception_sync.lock_state

    def lock_state(db, check_id):
        if check_id == "c2":
            raise RuntimeError("boom")
        return real(db, check_id)

    monkeypatch.setattr(exception_sync, "lock_state", lock_state)
    exception_sync.settle(db)
    assert [_mark(db, id) for id in ("c1", "c2", "c3")] == ["window", None, "window"]

    monkeypatch.setattr(exception_sync, "lock_state", real)
    exception_sync.settle(db)
    assert _mark(db, "c2") == "window"


def test_a_request_settles_so_many_checks_and_leaves_the_rest_to_the_job(
    db, clock, jobs, monkeypatch
):
    monkeypatch.setattr(exception_sync, "REQUEST_MAX", 2)
    hurried = []
    monkeypatch.setattr(exception_sync, "hurry_exception_sync", lambda: hurried.append(True))
    for id in ("c1", "c2", "c3"):
        _check(db, id)
    db.add(server_skip("srv-1"))
    db.commit()

    exception_sync.settle_after_change(db)
    assert ([_mark(db, id) for id in ("c1", "c2", "c3")], hurried) == (
        ["window", "window", None],
        [True],
    )
    exception_sync.settle_after_change(db)
    assert (_mark(db, "c3"), hurried) == ("window", [True])


def test_the_job_is_brought_forward(jobs, clock):
    sched.schedule_exception_sync()
    sched.hurry_exception_sync()
    job = sched.scheduler.get_job("system:exceptions")
    assert job.next_run_time.replace(tzinfo=None) == EVENING
    assert (job.executor, job.max_instances) == (sched.SYSTEM_EXECUTOR, 1)

    sched.scheduler.remove_job("system:exceptions")
    sched.hurry_exception_sync()  # not scheduled yet: nothing to bring forward


@pytest.fixture()
def posts(monkeypatch):
    """What the bell gets: (status, title) of each event."""
    from app import alerter

    posts = []
    monkeypatch.setattr(alerter, "SERVER_HUB_URL", "http://hub:8080")
    monkeypatch.setattr(alerter, "INTERNAL_API_KEY", "secret")
    monkeypatch.setattr(
        alerter,
        "post_hub_event",
        lambda payload, label: posts.append((payload["new_status"], payload["title"])) or True,
    )
    return posts


def test_the_bell_closes_the_alarm_of_a_check_a_window_stopped_once(db, clock, jobs, posts):
    problem = {"status": "critical", "notified_status": "critical", "hub_status": "critical"}
    _check(db, state=problem)
    db.add(server_skip("srv-1"))
    db.commit()

    exception_sync.settle(db)
    assert posts == []
    bell_catch_up.catch_up_bell()
    bell_catch_up.catch_up_bell()
    assert posts == [("ok", "[AdminHelper Monitor] c1: closed by an exception")]


def _unrated(scope_kind="server", **kw):
    """A no_rating of whole checks (R-1903), permanent unless a duration is given."""
    scope = {} if scope_kind == "tag" else {"server_id": "srv-1"}
    scope = {"check_type": "http"} if scope_kind == "check_type" else scope
    values = {"id": "calm", "effect": "no_rating", "origin": "api", "duration_kind": "permanent"}
    return MonitorException(scope_kind=scope_kind, **{**values, **scope, **kw})


@pytest.mark.parametrize(
    "scope",
    [
        {"scope_kind": "check", "check_id": "c1"},
        {"scope_kind": "check_type"},
        {"scope_kind": "check_type", "tag": "lab"},
        {"scope_kind": "server"},
        {"scope_kind": "tag", "tag": "lab"},
    ],
    ids=["check", "check_type", "check_type_with_a_tag", "server", "tag"],
)
def test_a_no_rating_closes_the_report_and_leaves_the_state(db, clock, jobs, scope):
    reported = {"status": "critical", "notified_status": "critical", "fail_count": 5}
    _check(db, state=reported)
    _check(db, "far", server_id="srv-2", check_type="dns", state=reported)
    db.add(MonitorServerTag(server_id="srv-1", tag="lab"))
    db.add(_unrated(**scope, **NIGHTLY))
    db.commit()

    _at(clock, db, EVENING)
    assert _state(db).notified_status == "critical"

    _at(clock, db, EVENING + timedelta(minutes=31))
    state = _state(db)
    assert (state.status, state.notified_status, state.fail_count) == ("critical", "ok", 5)
    # It goes on running: rated as ever, only not shown and not reported.
    assert (_mark(db), jobs("c1") is not None) == (None, True)
    assert _state(db, "far").notified_status == "critical"


def test_a_no_rating_that_ends_meanwhile_closes_no_report(db, clock, jobs, monkeypatch):
    """Ended between the pick and the lock: the problem stands reported, once."""
    _check(db, state={"status": "critical", "notified_status": "critical"})
    monkeypatch.setattr(exception_sync, "_reported_unrated", lambda *a: ["c1"])
    exception_sync.settle(db)
    assert _state(db).notified_status == "critical"


def test_after_a_no_rating_the_next_run_reports_what_is_there(db, clock, jobs):
    _check(db, state={"status": "critical", "notified_status": "critical", "fail_count": 5})
    db.add(_unrated(**NIGHTLY))
    db.commit()
    _at(clock, db, EVENING + timedelta(minutes=31))

    check = db.get(MonitorCheck, "c1")
    decision = apply_result(db, check, _state(db), "critical", "down", None, EVENING + DAY)[2]
    # Already bad for as many runs as it takes: nothing is damped again.
    assert decision == "notify"


def test_the_bell_closes_the_alarm_of_a_check_no_longer_rated_once(db, clock, jobs, posts):
    problem = {"status": "critical", "notified_status": "critical", "hub_status": "critical"}
    _check(db, state=problem)
    db.add(_unrated())
    db.commit()

    exception_sync.settle(db)
    assert posts == []
    # Muted as well as not rated: the alarm must not wait for the end of the exception.
    bell_catch_up.catch_up_bell()
    bell_catch_up.catch_up_bell()
    assert posts == [("ok", "[AdminHelper Monitor] c1: closed by an exception")]


def test_a_no_rating_while_its_own_check_is_down_does_not_swing(db, clock, jobs):
    """Its condition reads the state as rated, not as shown: else the exception would switch
    itself off and on again with every run."""
    _check(db, state={"status": "critical", "notified_status": "critical", "last_check": EVENING})
    db.add(
        MonitorObjectState(
            check_id="c1",
            object_key="srv-1/host/c1",
            kind="host",
            name="c1",
            status="critical",
            reason="",
            since=EVENING,
            fail_count=3,
            stable=True,
        )
    )
    condition = {"cond_check_id": "c1", "cond_object_key": "srv-1/host/c1"}
    db.add(_unrated(**condition, cond_field="status", cond_value="critical"))
    db.commit()

    for minutes in range(3):
        _at(clock, db, EVENING + timedelta(minutes=minutes))
        muting = load_muting(db, clock.now)
        assert [e.id for e in muting.exceptions] == ["calm"]
        assert (_state(db).status, _state(db).notified_status) == ("critical", "ok")


def test_without_an_exception_the_sync_costs_three_small_queries(db, clock, jobs, db_engine):
    for i in range(20):
        _check(db, f"c{i}")
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(db_engine, "before_cursor_execute", record)
    try:
        exception_sync.settle(db)
    finally:
        event.remove(db_engine, "before_cursor_execute", record)
    assert len(statements) == 3


def test_syncs_run_one_at_a_time(db, clock, jobs, monkeypatch):
    """A second one waits until the first is through: it would work from the exceptions it
    read before the change the other follows."""
    entered, release, order = threading.Event(), threading.Event(), []
    real = exception_sync._differing

    def _differing(session, now):
        order.append(threading.current_thread().name)
        if len(order) == 1:
            entered.set()
            assert release.wait(30)
        return real(session, now)

    monkeypatch.setattr(exception_sync, "_differing", _differing)
    first = threading.Thread(target=exception_sync.sync_exceptions, name="first")
    second = threading.Thread(target=exception_sync.sync_exceptions, name="second")
    first.start()
    assert entered.wait(30)
    second.start()
    second.join(0.2)  # the deadline is the point: it must still be waiting
    assert (second.is_alive(), order) == (True, ["first"])
    release.set()
    first.join(30)
    second.join(30)
    assert order == ["first", "second"]


@pytest.mark.skipif(not DB_URL.startswith("postgres"), reason="SQLite has no row locks")
def test_a_report_and_the_sync_at_once_leave_the_check_stopped(pg_sessionmaker, clock, jobs):  # noqa: F811
    """A report that holds the state writes a row that refers to the check, the sync holds
    the check and waits for the state: neither may block the other for good, and the
    report's alarm does not outlive the skip."""
    from app import check_engine
    from app.models import MonitorStatusChange

    with pg_sessionmaker() as db:
        _check(db, check_type="agent_resources", state={"status": "ok", "notified_status": "ok"})
        db.add(server_skip("srv-1"))
        db.commit()

    holds, errors = threading.Event(), []

    def sync():
        try:
            exception_sync.sync_exceptions()
        except BaseException as exc:
            errors.append(exc)

    with pg_sessionmaker() as report:
        state = check_engine.lock_state(report, "c1")
        syncing = threading.Thread(target=sync)
        real = exception_sync.lock_state

        def lock_state(db, check_id):
            holds.set()  # the sync has the check and asks for the state now
            return real(db, check_id)

        exception_sync.lock_state = lock_state
        try:
            syncing.start()
            assert holds.wait(30)
            state.status = state.notified_status = "critical"
            report.add(
                MonitorStatusChange(
                    check_id="c1",
                    old_status="ok",
                    new_status="critical",
                    at=EVENING,
                    origin="state",
                )
            )
            report.commit()
            syncing.join(30)
        finally:
            exception_sync.lock_state = real
    assert not syncing.is_alive() and not errors
    with pg_sessionmaker() as db:
        assert (_mark(db), _state(db).notified_status) == ("window", "ok")
