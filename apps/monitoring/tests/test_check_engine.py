# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pure-logic tests for the status transitions in app/check_engine.py.

Tests the pure functions extracted from execute_check
next_fail_count / effective_status / is_suppressed — the consecutive_fails
damping — and next_ok_count / holds_recovery — the consecutive_oks recovery
hold, without DB, scheduler or VictoriaMetrics.
"""

import json
import logging
from types import SimpleNamespace

import pytest

from app.check_engine import (
    effective_status,
    holds_recovery,
    is_suppressed,
    next_fail_count,
    next_ok_count,
    resolve_config_server_id,
)
from app.core.time import utcnow_naive


class TestNextFailCount:
    def test_ok_resets_to_zero(self):
        assert next_fail_count("ok", 5) == 0

    def test_non_ok_increments(self):
        assert next_fail_count("critical", 0) == 1
        assert next_fail_count("critical", 2) == 3

    def test_warning_also_increments(self):
        assert next_fail_count("warning", 1) == 2

    def test_unknown_also_increments(self):
        assert next_fail_count("unknown", 0) == 1


class TestNextOkCount:
    def test_ok_increments(self):
        assert next_ok_count("ok", 0) == 1
        assert next_ok_count("ok", 1) == 2

    @pytest.mark.parametrize("status", ["warning", "critical", "unknown"])
    def test_non_ok_resets_to_zero(self, status):
        assert next_ok_count(status, 3) == 0


class TestHoldsRecovery:
    """R-0424: a check carrying a reported problem returns to ok only after
    consecutive_oks ok results in a row."""

    @pytest.mark.parametrize("old", ["warning", "critical"])
    def test_first_ok_on_a_reported_problem_holds(self, old):
        assert holds_recovery("ok", 1, 2, old, old) is True

    @pytest.mark.parametrize("old", ["warning", "critical"])
    @pytest.mark.parametrize("notified", [None, "ok"])
    def test_a_problem_never_reported_never_holds(self, old, notified):
        # Kevin 2026-10-20: muted by maintenance or host-down, never reported —
        # the first ok recovers silently, as before the hold.
        assert holds_recovery("ok", 1, 2, old, notified) is False

    def test_a_worse_status_than_the_reported_one_holds(self):
        # Reported warning, then critical while muted: still a reported problem.
        assert holds_recovery("ok", 1, 2, "critical", "warning") is True

    def test_holds_until_consecutive_oks_is_reached(self):
        assert holds_recovery("ok", 2, 3, "critical", "critical") is True
        assert holds_recovery("ok", 3, 3, "critical", "critical") is False

    def test_consecutive_oks_one_never_holds(self):
        # 1 is the behaviour from before the hold: the first ok recovers.
        assert holds_recovery("ok", 1, 1, "critical", "critical") is False

    @pytest.mark.parametrize("old", ["pending", "ok"])
    @pytest.mark.parametrize("notified", [None, "ok", "critical"])
    def test_ok_without_a_problem_never_holds(self, old, notified):
        assert holds_recovery("ok", 1, 2, old, notified) is False

    @pytest.mark.parametrize(
        ("notified", "held"),
        [("critical", True), ("warning", True), ("ok", False), (None, False)],
    )
    def test_unknown_holds_only_a_reported_problem(self, notified, held):
        assert holds_recovery("ok", 1, 2, "unknown", notified) is held

    @pytest.mark.parametrize("result", ["warning", "critical", "unknown"])
    def test_a_non_ok_result_never_holds(self, result):
        assert holds_recovery(result, 0, 2, "critical", "critical") is False


class TestIsSuppressed:
    def test_ok_never_suppressed(self):
        assert is_suppressed("ok", 0, 3) is False

    def test_below_threshold_suppressed(self):
        assert is_suppressed("critical", 1, 3) is True
        assert is_suppressed("critical", 2, 3) is True

    def test_at_threshold_not_suppressed(self):
        assert is_suppressed("critical", 3, 3) is False

    def test_above_threshold_not_suppressed(self):
        assert is_suppressed("critical", 4, 3) is False

    def test_threshold_one_fires_immediately(self):
        assert is_suppressed("critical", 1, 1) is False


class TestEffectiveStatus:
    def test_ok_passes_through(self):
        assert effective_status("ok", 0, 3, "critical") == "ok"

    def test_suppressed_keeps_old_status(self):
        # 1st failure at threshold 3 -> stays at the old OK.
        assert effective_status("critical", 1, 3, "ok") == "ok"

    def test_suppressed_pending_treated_as_ok(self):
        # Fresh check (old_status 'pending') becomes 'ok' during damping.
        assert effective_status("critical", 1, 3, "pending") == "ok"

    def test_threshold_reached_uses_result(self):
        assert effective_status("critical", 3, 3, "ok") == "critical"

    def test_suppressed_keeps_prior_failure_status(self):
        # If it was already 'warning', it stays 'warning' on a renewed (damped)
        # failure — not 'critical'.
        assert effective_status("critical", 1, 3, "warning") == "warning"

    def test_recovery_when_ok(self):
        # OK again after failures: next_fail_count is 0, status becomes OK.
        assert effective_status("ok", 0, 3, "critical") == "ok"

    def test_fresh_check_without_data_shows_unknown(self):
        # R-0419 T9: a new check whose first result is unknown (no agent data
        # yet) must not stand green while it is damped.
        assert effective_status("unknown", 1, 2, "pending") == "unknown"

    def test_fresh_check_still_damps_warning_and_critical(self):
        assert effective_status("critical", 1, 2, "pending") == "ok"
        assert effective_status("warning", 1, 2, "pending") == "ok"

    def test_unknown_on_an_ok_check_stays_damped(self):
        assert effective_status("unknown", 1, 2, "ok") == "ok"


class TestTransitionSequence:
    """End-to-end sequence of the pure logic over several check runs
    (consecutive_fails = 3), as execute_check chains them."""

    def test_three_fails_then_recover(self):
        consecutive = 3
        old = "ok"
        prev_fails = 0

        # Run 1: 1st failure -> damped, stays ok
        prev_fails = next_fail_count("critical", prev_fails)
        eff = effective_status("critical", prev_fails, consecutive, old)
        assert (prev_fails, eff) == (1, "ok")
        old = eff

        # Run 2: 2nd failure -> still damped
        prev_fails = next_fail_count("critical", prev_fails)
        eff = effective_status("critical", prev_fails, consecutive, old)
        assert (prev_fails, eff) == (2, "ok")
        old = eff

        # Run 3: 3rd failure -> threshold reached, now critical
        prev_fails = next_fail_count("critical", prev_fails)
        eff = effective_status("critical", prev_fails, consecutive, old)
        assert (prev_fails, eff) == (3, "critical")
        old = eff

        # Run 4: ok again -> reset and recovery
        prev_fails = next_fail_count("ok", prev_fails)
        eff = effective_status("ok", prev_fails, consecutive, old)
        assert (prev_fails, eff) == (0, "ok")


def test_execute_check_corrupt_config_flips_to_unknown(monkeypatch, db_engine):
    # 4.109: a check with a corrupt config must flip to unknown (so the alert chain fires) instead
    # of silently freezing on its last status. Previously json.loads raised into the outer except,
    # leaving the state untouched — a "dead" check that still looked healthy.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    # Stub the pool like every neighbouring test: execute_check otherwise submits
    # a real dispatch and returns, so monkeypatch teardown races the pool thread —
    # green either way, leaked thread, nondeterministic.
    monkeypatch.setattr(ce, "_alert_pool", SimpleNamespace(submit=lambda *a: None))

    with factory() as db:
        db.add(
            MonitorCheck(
                id="chk-c",
                name="Corrupt",
                check_type="ping",
                config="{not valid json",
                enabled=True,
                consecutive_fails=1,  # threshold 1 -> a single failure surfaces immediately
            )
        )
        db.add(MonitorState(check_id="chk-c", status="ok"))  # previously healthy
        db.commit()

    ce.execute_check("chk-c")

    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-c").one()
        assert state.status == "unknown"  # flipped, not frozen on "ok"
        assert state.last_check is not None  # the check is no longer "dead"


def test_execute_check_dispatches_alert_off_the_worker_thread(monkeypatch, db_engine):
    # 5.3: on a status change, execute_check submits the alert dispatch to the dedicated alert pool
    # (off the APScheduler check-worker thread) instead of calling process_alert inline — so a slow
    # webhook/SMTP server can't tie up the scheduler workers and misfire the following checks.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)

    class _FakeChecker:
        def run(self, config):
            return ("critical", "down", None)

    monkeypatch.setattr(ce, "get_checker", lambda _ct: _FakeChecker())

    # Spy on the pool submit instead of actually running the dispatch.
    submitted = []
    monkeypatch.setattr(ce._alert_pool, "submit", lambda fn, *a: submitted.append((fn, a)))

    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                name="c1",
                check_type="ping",
                config="{}",
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.add(MonitorState(check_id="c1", status="ok"))  # ok -> critical is a status change
        db.commit()

    ce.execute_check("c1")

    assert len(submitted) == 1, submitted
    fn, args = submitted[0]
    assert fn is ce.dispatch_alert_bg
    assert args == ("c1", "ok", "critical")


def test_a_check_queues_one_dispatch_until_it_starts(monkeypatch, db_engine):
    # R-2010: a problem check whose alert waits (cooldown, slow channel) asks for a
    # dispatch on every run. The waiting one reads the current state when it starts,
    # so it covers the later runs; only a run after it started queues another.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    factory = sessionmaker(bind=db_engine)
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(
        ce, "get_checker", lambda _ct: SimpleNamespace(run=lambda cfg: ("critical", "down", None))
    )
    monkeypatch.setattr(ce, "process_alert", lambda *a: None)
    queued = []
    monkeypatch.setattr(
        ce, "_alert_pool", SimpleNamespace(submit=lambda fn, *a: queued.append((fn, a)))
    )
    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                name="c1",
                check_type="ping",
                config="{}",
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.add(MonitorState(check_id="c1", status="ok", notified_status="ok"))
        db.commit()

    ce.execute_check("c1")
    ce.execute_check("c1")
    assert len(queued) == 1, queued

    fn, args = queued[0]
    fn(*args)
    ce.execute_check("c1")
    assert len(queued) == 2, queued


@pytest.mark.parametrize(("check_type", "dispatched"), [("agent_ping", 0), ("ping", 1)])
def test_execute_check_leaves_a_heartbeat_to_the_agent_alert_bundle(
    monkeypatch, check_type, dispatched, db_engine
):
    # R-0424: a heartbeat that goes critical is not handed to the alert pool; the
    # discrepancy stays open in monitor_states for flush_agent_alerts, which
    # bundles agents that go silent together. Every other check type goes on as
    # before.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(
        ce, "get_checker", lambda _ct: SimpleNamespace(run=lambda cfg: ("critical", "down", None))
    )
    submitted = []
    monkeypatch.setattr(ce._alert_pool, "submit", lambda fn, *a: submitted.append((fn, a)))

    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                server_id="srv-1",
                name="c1",
                check_type=check_type,
                config="{}",
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.add(MonitorState(check_id="c1", status="ok", notified_status="ok"))
        db.commit()

    ce.execute_check("c1")

    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="c1").one()
        assert (state.status, state.notified_status) == ("critical", "ok")
    assert submitted == [(ce.dispatch_alert_bg, ("c1", "ok", "critical"))] * dispatched


class TestResolveConfigServerId:
    """T37: hand-created agent_ping/disk_forecast checks carry server_id only
    as a column — the fallback keeps them from sitting at 'unknown' forever."""

    def test_injects_column_value_when_config_lacks_it(self):
        for ct in ("agent_ping", "disk_forecast"):
            assert resolve_config_server_id({}, ct, "srv-1") == {"server_id": "srv-1"}

    def test_explicit_config_value_wins(self):
        cfg = {"server_id": "from-template"}
        assert resolve_config_server_id(cfg, "agent_ping", "srv-1") == {
            "server_id": "from-template"
        }

    def test_other_types_untouched(self):
        assert resolve_config_server_id({}, "ping", "srv-1") == {}

    def test_none_config_and_empty_column_pass_through(self):
        assert resolve_config_server_id(None, "agent_ping", "srv-1") is None
        assert resolve_config_server_id({}, "agent_ping", None) == {}


def test_execute_check_dispatches_on_discrepancy_not_transition(monkeypatch, db_engine):
    # T4 (alert-sent-state): the dispatch condition is eff_status !=
    # notified_status — a suppressed discrepancy is caught up on the next
    # cycle even WITHOUT a status change; a matching sent-state stays silent.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                server_id="s1",
                name="c",
                check_type="ping",
                config='{"target": "127.0.0.1"}',
                enabled=True,
                interval="5m",
                severity="critical",
                consecutive_fails=1,
            )
        )
        # Status is already critical but was never reported (e.g. suppressed
        # while the host was down) -> discrepancy.
        db.add(MonitorState(check_id="c1", status="critical", notified_status="ok"))
        db.commit()

    class _Checker:
        def run(self, config):
            return "critical", "still broken", None

    submitted = []
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(ce, "get_checker", lambda t: _Checker())
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(ce._alert_pool, "submit", lambda fn, *a: submitted.append(a))

    ce.execute_check("c1")  # critical -> critical, notified=ok -> catch-up dispatch
    assert submitted == [("c1", "critical", "critical")]

    submitted.clear()
    with factory() as db:
        db.query(MonitorState).filter_by(check_id="c1").update({"notified_status": "critical"})
        db.commit()
    ce.execute_check("c1")  # no discrepancy -> no dispatch
    assert submitted == []

    # F9: the inline silent_ack in the scheduler path — an ok that was never
    # reported books notified_status without any BG task.
    class _OkChecker:
        def run(self, config):
            return "ok", "fine", None

    monkeypatch.setattr(ce, "get_checker", lambda t: _OkChecker())
    with factory() as db:
        db.query(MonitorState).filter_by(check_id="c1").update(
            {"status": "ok", "notified_status": None, "fail_count": 0}
        )
        db.commit()
    ce.execute_check("c1")
    assert submitted == []
    with factory() as db:
        assert db.query(MonitorState).filter_by(check_id="c1").one().notified_status == "ok"


class _DummyDb:
    """apply_result calls db.add() on the create path and reads the check's stored
    objects (app.objects.apply_objects), of which there are none here."""

    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    def query(self, _model):
        return self

    def filter(self, *_criteria):
        return self

    def all(self):
        return []


def _details_case(details, *, keep=None):
    """One apply_result call against a state that already carries details.

    Both halves of keep_previous_details_when_absent need pinning: the push path
    must keep the stored hysteresis memory when a report arrives without the
    block (T38), and the scheduler path must clear it when a run produced none —
    otherwise a check that flipped to 'unknown' on a corrupt config keeps showing
    its last good details on the dashboard (4.109). Neither is visible in any
    end-to-end test; both were mutable without a single test going red.
    """
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(id="c1", name="c1", check_type="ping", config="{}", consecutive_fails=1)
    state = MonitorState(
        check_id="c1", status="ok", fail_count=0, ok_count=0, details='{"problems": ["cpu"]}'
    )
    args = (_DummyDb(), check, state, "ok", "fine", details, utcnow_naive())
    # keep=None reproduces the scheduler's call exactly: it passes no flag at
    # all, so flipping the default would change its behaviour silently.
    if keep is None:
        apply_result(*args)
    else:
        apply_result(*args, keep_previous_details_when_absent=keep)
    return state.details


def test_scheduler_clears_details_when_the_result_carries_none():
    # No keyword — the scheduler passes none, so this also pins the default.
    assert _details_case(None) is None
    assert _details_case({}) is None


def test_push_keeps_stored_details_only_when_the_block_is_absent():
    assert _details_case(None, keep=True) == '{"problems": ["cpu"]}'
    # An empty block is information ("nothing wrong"), not an absent one.
    assert _details_case({}, keep=True) == "{}"


@pytest.mark.parametrize("row", [True, False], ids=["pending-row", "no-row"])
def test_new_check_without_data_shows_unknown_then_damps_as_before(row):
    # R-0419 T9 over the pipeline the push path calls: a freshly assigned
    # "Docker Host" check (consecutive_fails 2) whose first report carries no
    # docker block stood green. template_sync/checks create a 'pending' row; a
    # missing row is created by apply_result — both start from 'pending'.
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(
        id="c1", name="c1", check_type="docker_health", config="{}", consecutive_fails=2
    )
    db = _DummyDb()
    state = MonitorState(check_id="c1", status="pending", fail_count=0) if row else None

    def push(status, details):
        nonlocal state
        result = apply_result(
            db,
            check,
            state,
            status,
            "msg",
            details,
            utcnow_naive(),
            keep_previous_details_when_absent=True,
        )
        if state is None:
            state = db.added[0]
        return result

    # unknown never notifies (alerter.resolve_notification) — "skip", nothing booked.
    assert push("unknown", {"containers": []}) == ("pending", "unknown", "skip")
    assert (state.status, state.fail_count, state.notified_status) == ("unknown", 1, None)
    assert json.loads(state.details) == {"containers": []}

    # Data arrives: ok without a recovery notification, nothing was ever reported.
    web = {"id": "abc123", "category": "ok", "reason": None, "restart_count": 0}
    assert push("ok", {"containers": [web]}) == ("unknown", "ok", "silent_ack")

    # T6 (Kevin 2026-10-17): a single restart afterwards stays damped.
    web = {**web, "category": "warning", "reason": "restarted", "restart_count": 1}
    assert push("warning", {"containers": [web]}) == ("ok", "ok", "skip")
    assert (state.status, state.fail_count) == ("ok", 1)


def test_new_check_first_critical_stays_damped():
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(id="c1", name="c1", check_type="ping", config="{}", consecutive_fails=2)
    state = MonitorState(check_id="c1", status="pending", fail_count=0)
    _, eff, decision = apply_result(
        _DummyDb(), check, state, "critical", "down", None, utcnow_naive()
    )
    assert (eff, decision) == ("ok", "silent_ack")
    assert (state.status, state.fail_count) == ("ok", 1)
    assert "(failure 1/2)" in state.message


def test_the_same_run_moves_neither_count_past_one():
    # R-1931: a probe's run rated again counts once, for the failure and the recovery.
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(
        id="c1",
        name="c1",
        check_type="probe",
        config="{}",
        consecutive_fails=3,
        consecutive_oks=2,
    )
    state = MonitorState(check_id="c1", status="ok", fail_count=0, ok_count=4)
    db = _DummyDb()
    for _ in range(3):
        apply_result(db, check, state, "critical", "down", {"_same_run": True}, utcnow_naive())
        assert (state.status, state.fail_count) == ("ok", 1)
    # A new run counts again; the marker never reaches the stored details.
    apply_result(db, check, state, "critical", "down", {}, utcnow_naive())
    assert state.fail_count == 2
    assert "_same_run" not in (state.details or "")

    state.status, state.notified_status, state.fail_count = "critical", "critical", 3
    for _ in range(3):
        apply_result(db, check, state, "ok", "up", {"_same_run": True}, utcnow_naive())
        assert (state.status, state.ok_count) == ("critical", 1)
    apply_result(db, check, state, "ok", "up", {}, utcnow_naive())
    assert state.status == "ok"


def test_only_a_probe_reports_the_same_run_again():
    # R-2556: in the details of any other check the marker is no reason not to count, and
    # it is not stored either.
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(id="c1", name="c1", check_type="docker", config="{}", consecutive_fails=2)
    state = MonitorState(check_id="c1", status="ok", fail_count=0, ok_count=0)
    for _ in range(2):
        details = {"_same_run": True, "containers": []}
        apply_result(_DummyDb(), check, state, "critical", "down", details, utcnow_naive())
        assert "_same_run" not in state.details
    assert (state.status, state.fail_count) == ("critical", 2)


@pytest.mark.parametrize("row", [True, False], ids=["update", "create"])
@pytest.mark.parametrize(
    ("message", "consecutive_fails", "stored"),
    [
        pytest.param("x" * 10_000, 1, "x" * 1999 + "…", id="long"),
        pytest.param("x" * 10_000, 2, "x" * 1999 + "… (failure 1/2)", id="long-damped"),
        pytest.param("x" * 2001, 1, "x" * 1999 + "…", id="2001"),
        pytest.param("x" * 2000, 1, "x" * 2000, id="2000"),
        pytest.param("x" * 2000, 2, "x" * 2000 + " (failure 1/2)", id="2000-damped"),
    ],
)
def test_message_is_cut_to_2000_characters_before_the_damping_suffix(
    row, message, consecutive_fails, stored
):
    # R-0517: apply_result is the one writer of MonitorState.message, for both paths and
    # both of its writes (create, update). It cuts the message to 2000 characters including
    # the "…" before the damping suffix, so "(failure n/m)" always stays visible.
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(
        id="c1", name="c1", check_type="ping", config="{}", consecutive_fails=consecutive_fails
    )
    db = _DummyDb()
    state = MonitorState(check_id="c1", status="ok", fail_count=0) if row else None
    apply_result(db, check, state, "critical", message, None, utcnow_naive())
    assert (state or db.added[0]).message == stored


def _held_case(*, consecutive_fails=1, consecutive_oks=2, status="critical", notified="critical"):
    """A check whose problem the alerter has reported (by default), and a runner that
    feeds one result at a time through apply_result."""
    from app.check_engine import apply_result
    from app.models import MonitorCheck, MonitorState

    check = MonitorCheck(
        id="c1",
        name="c1",
        check_type="ping",
        config="{}",
        consecutive_fails=consecutive_fails,
        consecutive_oks=consecutive_oks,
    )
    state = MonitorState(
        check_id="c1",
        status=status,
        fail_count=consecutive_fails,
        ok_count=0,
        notified_status=notified,
    )

    def run(result, message="fine"):
        return apply_result(_DummyDb(), check, state, result, message, None, utcnow_naive())

    return state, run


def test_recovery_is_held_until_consecutive_oks():
    # R-0424: critical -> ok stays critical on the first ok, with the hold in the
    # message; the second ok recovers and notifies.
    state, run = _held_case()

    assert run("ok") == ("critical", "critical", "skip")
    assert (state.status, state.ok_count, state.fail_count) == ("critical", 1, 0)
    assert state.message == "fine (recovery 1/2)"

    assert run("ok") == ("critical", "ok", "notify")
    assert (state.status, state.ok_count) == ("ok", 2)
    assert state.message == "fine"


def test_consecutive_oks_one_recovers_on_the_first_ok():
    state, run = _held_case(consecutive_oks=1)
    assert run("ok") == ("critical", "ok", "notify")
    assert (state.status, state.ok_count, state.message) == ("ok", 1, "fine")


@pytest.mark.parametrize("consecutive_fails", [1, 3])
def test_a_failure_during_the_hold_restarts_it(consecutive_fails):
    # The failure resets ok_count; the check stays critical — with 1 by the raw
    # result, with 3 through the fail damping (fail_count was reset by the ok).
    state, run = _held_case(consecutive_fails=consecutive_fails)

    run("ok")
    assert (state.status, state.ok_count) == ("critical", 1)

    assert run("critical", "down") == ("critical", "critical", "skip")
    assert (state.status, state.ok_count, state.fail_count) == ("critical", 0, 1)

    assert run("ok") == ("critical", "critical", "skip")
    assert state.message == "fine (recovery 1/2)"
    assert run("ok") == ("critical", "ok", "notify")


def test_a_reported_problem_coming_back_via_unknown_is_held():
    # A reported critical that went unknown (agent data missing) must not skip the
    # hold on its way back. The hold keeps the reported status (Kevin 2026-10-20).
    state, run = _held_case()

    assert run("unknown", "no data") == ("critical", "unknown", "skip")
    assert run("ok") == ("unknown", "critical", "skip")
    assert (state.status, state.message) == ("critical", "fine (recovery 1/2)")
    assert run("ok") == ("critical", "ok", "notify")


def test_the_hold_keeps_the_reported_status_not_a_worse_one():
    # Kevin 2026-10-20: reported warning, then critical while muted (never
    # reported). The hold shows warning — no "warning -> critical" escalation for
    # a problem that is going away — and the second ok recovers from warning.
    state, run = _held_case(notified="warning")

    assert run("ok") == ("critical", "warning", "skip")
    assert (state.status, state.message) == ("warning", "fine (recovery 1/2)")
    assert run("ok") == ("warning", "ok", "notify")


@pytest.mark.parametrize(("notified", "decision"), [(None, "silent_ack"), ("ok", "skip")])
def test_a_problem_never_reported_recovers_on_the_first_ok(notified, decision):
    # Kevin 2026-10-20: a critical muted by maintenance or host-down was never
    # reported; its first ok recovers at once and silently, as before the hold.
    state, run = _held_case(notified=notified)

    assert run("ok") == ("critical", "ok", decision)
    assert (state.status, state.ok_count, state.message) == ("ok", 1, "fine")


def test_a_long_message_keeps_the_recovery_suffix():
    state, run = _held_case()
    run("ok", "x" * 10_000)
    assert state.message == "x" * 1999 + "… (recovery 1/2)"


@pytest.mark.parametrize(("result", "ok_count"), [("ok", 1), ("critical", 0)])
def test_a_created_state_carries_its_ok_count(result, ok_count):
    from app.check_engine import apply_result
    from app.models import MonitorCheck

    check = MonitorCheck(
        id="c1", name="c1", check_type="ping", config="{}", consecutive_fails=1, consecutive_oks=2
    )
    db = _DummyDb()
    apply_result(db, check, None, result, "msg", None, utcnow_naive())
    assert db.added[0].ok_count == ok_count


def test_a_checker_error_names_its_type_and_logs_its_text(monkeypatch, caplog, db_engine):
    # R-2141: the text of an exception may carry what the check was configured with (a
    # URL with its credentials, a header); the message goes from the state into the
    # transition log, webhook and mail, so it names the type only. The text, at any
    # length (R-0517), goes to the service log.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                name="c1",
                check_type="ping",
                config="{}",
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.add(MonitorState(check_id="c1", status="ok"))
        db.commit()

    class _Raises:
        def run(self, config):
            raise RuntimeError("token=hunter2 " + "x" * 10_000)

    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(ce, "get_checker", lambda _ct: _Raises())
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(ce, "_alert_pool", SimpleNamespace(submit=lambda *a: None))

    with caplog.at_level(logging.INFO, logger="monitor.engine"):
        ce.execute_check("c1")

    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="c1").one()
    assert (state.status, state.message) == ("unknown", "Unexpected error: RuntimeError")
    assert not any("hunter2" in r.getMessage() for r in caplog.records)
    assert any(r.exc_info and "hunter2" in str(r.exc_info[1]) for r in caplog.records)
    transitions = [
        r.getMessage()
        for r in caplog.records
        if r.name == "monitor.engine" and "->" in r.getMessage()
    ]
    assert transitions == [f"Check 'c1': ok -> unknown ({state.message})"]


def test_execute_check_new_check_first_unknown_without_dispatch(monkeypatch, db_engine):
    # R-0419 T9, scheduler path: a new check waiting for its first data shows
    # unknown, and the transition dispatches nothing (unknown policy).
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                name="c1",
                check_type="ping",
                config="{}",
                enabled=True,
                consecutive_fails=2,
            )
        )
        db.add(MonitorState(check_id="c1", status="pending"))
        db.commit()

    class _Waiting:
        def run(self, config):
            return "unknown", "Waiting for agent data", None

    submitted = []
    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(ce, "get_checker", lambda _ct: _Waiting())
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(ce, "_alert_pool", SimpleNamespace(submit=lambda *a: submitted.append(a)))

    ce.execute_check("c1")

    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="c1").one()
        assert (state.status, state.fail_count, state.notified_status) == ("unknown", 1, None)
    assert submitted == []


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("\x00", id="nul"),
        pytest.param("\ud800", id="lone-high-surrogate"),
        pytest.param("\udfff", id="lone-low-surrogate"),
    ],
)
def test_execute_check_stores_a_text_the_database_cannot_take_replaced(monkeypatch, bad, db_engine):
    # R-1366, scheduler path: Postgres keeps no NUL in a text column and the driver cannot
    # encode a lone surrogate. Message and details reach the state with U+FFFD in their
    # place; every other character, one outside the BMP too, stays as it was.
    from sqlalchemy.orm import sessionmaker

    import app.check_engine as ce
    import app.core.database as database_mod
    from app.core import victoria as victoria_mod
    from app.models import MonitorCheck, MonitorState

    engine = db_engine
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add(
            MonitorCheck(
                id="c1",
                name="c1",
                check_type="ping",
                config="{}",
                enabled=True,
                consecutive_fails=1,
            )
        )
        db.add(MonitorState(check_id="c1", status="ok"))
        db.commit()

    class _Text:
        def run(self, config):
            details = {f"k{bad}": [f"a{bad}b", {"x": f"\U0001f600{bad}"}], "n": 3}
            return "critical", f"down{bad} at\U0001f600", {"_details": details}

    monkeypatch.setattr(database_mod, "SessionLocal", factory)
    monkeypatch.setattr(ce, "get_checker", lambda _ct: _Text())
    monkeypatch.setattr(victoria_mod.victoria, "write_check_result", lambda **kw: None)
    monkeypatch.setattr(ce, "_alert_pool", SimpleNamespace(submit=lambda *a: None))

    ce.execute_check("c1")

    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="c1").one()
    assert state.status == "critical"
    assert state.message == "down\ufffd at\U0001f600"
    assert json.loads(state.details) == {
        "k\ufffd": ["a\ufffdb", {"x": "\U0001f600\ufffd"}],
        "n": 3,
    }


# --- R-2143: a stop waits briefly for the queued alert dispatches ----------------------


@pytest.fixture()
def alert_pool(monkeypatch):
    """A pool of its own: drain_alerts shuts down the one it finds."""
    from concurrent.futures import ThreadPoolExecutor

    import app.check_engine as ce

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="alert-test")
    monkeypatch.setattr(ce, "_alert_pool", pool)
    yield pool
    pool.shutdown(wait=False, cancel_futures=True)


def test_a_stop_sends_the_queued_dispatches_first(alert_pool):
    import time

    import app.check_engine as ce

    sent = []
    for n in range(3):
        alert_pool.submit(lambda n=n: (time.sleep(0.1), sent.append(n)))

    ce.drain_alerts(lambda: None, timeout=30)

    assert sent == [0, 1, 2]


def test_a_check_still_running_at_the_stop_gets_its_dispatch_out(alert_pool):
    import app.check_engine as ce

    sent = []

    def last_check_applies_its_result():
        # A check that ends only while the scheduler stops submits after that.
        alert_pool.submit(sent.append, "late")

    ce.drain_alerts(last_check_applies_its_result, timeout=30)

    assert sent == ["late"]


def test_a_hung_dispatch_holds_the_stop_no_longer_than_the_deadline(alert_pool, caplog):
    import threading
    import time

    import app.check_engine as ce

    release = threading.Event()
    alert_pool.submit(release.wait, 10)
    started = time.monotonic()
    try:
        # The deadline itself is under test, so it is short on purpose.
        ce.drain_alerts(lambda: None, timeout=0.3)
        took = time.monotonic() - started
    finally:
        release.set()

    assert 0.3 <= took < 2
    assert "still running" in caplog.text
