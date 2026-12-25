# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The damping counts per stage (R-2013): once a problem is in effect, a change to another
non-ok stage needs consecutive_fails results of that stage in a row, and after twice
consecutive_fails non-ok results in a row a worse stage applies at once."""

from __future__ import annotations

import pytest

from app.check_engine import apply_result
from app.core.time import utcnow_naive
from app.models import MonitorCheck, MonitorState


class _DummyDb:
    """apply_result adds on the create path and reads the check's objects (none here)."""

    def add(self, _obj):
        pass

    def query(self, _model):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def all(self):
        return []


def _check(check_type: str = "ping") -> MonitorCheck:
    return MonitorCheck(
        id="c1",
        name="c1",
        check_type=check_type,
        config="{}",
        consecutive_fails=3,
        consecutive_oks=1,
    )


def _feed(state: MonitorState, *results: str, quiet: bool = False) -> list[str]:
    """Feeds the results one by one and returns the effective status after each."""
    db, check = _DummyDb(), _check()
    seen = []
    for result in results:
        apply_result(db, check, state, result, result, None, utcnow_naive(), quiet=quiet)
        seen.append(state.status)
    return seen


def _state(status: str = "ok") -> MonitorState:
    return MonitorState(check_id="c1", status=status, fail_count=0, ok_count=1)


def test_the_same_run_sent_again_stays_held():
    # A probe's run rated again with the next report (R-1931) is no second result.
    state = _state()
    _feed(state, "warning", "warning", "warning", "critical")
    assert state.status == "warning"
    apply_result(
        _DummyDb(),
        _check("probe"),
        state,
        "critical",
        "critical",
        {"_same_run": True},
        utcnow_naive(),
    )
    assert state.status == "warning"
    assert state.message == "critical (failure 1/3)"
    assert (state.fail_count, state.stage_count) == (4, 1)


def test_one_critical_after_warnings_stays_warning():
    state = _state()
    _feed(state, "warning", "warning", "warning")
    assert state.status == "warning"
    _feed(state, "critical")
    assert state.status == "warning"
    assert state.message == "critical (failure 1/3)"
    assert (state.last_raw_status, state.stage_count) == ("critical", 1)


def test_three_criticals_after_warnings_escalate():
    state = _state()
    seen = _feed(state, "warning", "warning", "warning", "critical", "critical", "critical")
    assert seen == ["ok", "ok", "warning", "warning", "warning", "critical"]
    assert state.message == "critical"


@pytest.mark.parametrize(("first", "then"), [("unknown", "critical"), ("critical", "warning")])
def test_a_change_of_stage_is_damped_both_ways(first, then):
    state = _state()
    _feed(state, first, first, first)
    assert state.status == first
    assert _feed(state, then, then, then) == [first, first, then]


def test_critical_flipping_with_unknown_reaches_critical_at_the_bound():
    # An unknown in effect never notifies: flipping with critical must not hold it there.
    state = _state("pending")
    seen = _feed(state, "unknown", "critical", "unknown", "critical", "unknown", "critical")
    assert seen == ["unknown"] * 5 + ["critical"]


def test_warning_flipping_with_critical_reaches_critical_at_the_bound():
    state = _state()
    seen = _feed(state, "warning", "critical", "warning", "critical", "warning", "critical")
    assert seen == ["ok", "ok", "warning", "warning", "warning", "critical"]
    # Once critical, the flipping does not relieve it: a relief has no bound.
    assert _feed(state, "warning", "critical", "warning", "warning") == ["critical"] * 4


def test_the_bound_needs_a_worse_stage():
    state = _state()
    _feed(state, "critical", "critical", "critical")
    assert _feed(state, "unknown", "warning", "unknown", "warning") == ["critical"] * 4
    assert state.fail_count == 7


def test_null_raw_status_counts_on_as_before():
    # A state from before the column: its first result goes through as it always did.
    state = MonitorState(
        check_id="c1", status="warning", fail_count=3, ok_count=0, last_raw_status=None
    )
    _feed(state, "critical")
    assert (state.status, state.fail_count, state.stage_count) == ("critical", 4, 1)


def test_the_same_stage_counts_on_and_ok_resets():
    state = _state()
    _feed(state, "warning", "warning")
    assert (state.fail_count, state.stage_count) == (2, 2)
    _feed(state, "ok")
    assert (state.fail_count, state.stage_count, state.last_raw_status) == (0, 0, "ok")
    _feed(state, "critical")
    assert (state.fail_count, state.stage_count) == (1, 1)


@pytest.mark.parametrize("pair", [("critical", "unknown"), ("warning", "critical")])
def test_stages_flipping_out_of_ok_still_alert(pair):
    # Out of ok the count runs across stages: a flapping check reaches the threshold.
    state = _state()
    assert _feed(state, pair[0], pair[1], pair[0]) == ["ok", "ok", pair[0]]


def test_a_quiet_rerating_relieves_at_once():
    # An exception taking the critical object (R-1917) rates the counted measurement
    # again: the relief to warning is not damped.
    state = MonitorState(
        check_id="c1",
        status="critical",
        fail_count=5,
        ok_count=0,
        last_raw_status="critical",
        stage_count=5,
    )
    _feed(state, "warning", quiet=True)
    assert (state.status, state.message, state.stage_count) == ("warning", "warning", 1)


def test_no_failure_suffix_once_the_raw_stage_is_in_effect():
    state = _state()
    _feed(state, "warning", "warning", "warning", "critical", "warning")
    assert (state.status, state.message) == ("warning", "warning")
