# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""The rule cooldown (alerter._is_in_cooldown) against real alert-log rows: a sent
alert holds the next one back, a sent recovery does not (R-1690). Otherwise a
second failure shortly after the all-clear went out on no channel of the rule."""

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from app import alerter
from app.check_engine import apply_result
from app.models import MonitorAlertLog, MonitorAlertRule, MonitorCheck, MonitorState

_NOW = datetime(2026, 11, 27, 12, 0)


@pytest.fixture()
def db(monkeypatch, db_engine):
    monkeypatch.setattr(alerter, "utcnow_naive", lambda: _NOW)
    session = sessionmaker(bind=db_engine)()
    session.add(
        MonitorCheck(
            id="chk",
            server_id="srv",
            name="Ping",
            check_type="ping",
            config="{}",
            enabled=True,
            severity="critical",
        )
    )
    session.add(
        MonitorAlertRule(
            id="mail",
            name="mail",
            channel="email",
            channel_config=json.dumps({"recipients": ["ops@example.org"]}),
            cooldown_minutes=30,
            enabled=True,
        )
    )
    session.commit()
    yield session
    session.close()


def _log(db, old, new, minutes_ago, success=True):
    db.add(
        MonitorAlertLog(
            alert_rule_id="mail",
            check_id="chk",
            old_status=old,
            new_status=new,
            sent_at=_NOW - timedelta(minutes=minutes_ago),
            success=success,
        )
    )
    db.commit()


def _in_cooldown(db):
    rule = db.get(MonitorAlertRule, "mail")
    check = db.get(MonitorCheck, "chk")
    return alerter._is_in_cooldown(db, rule, check)


def test_a_sent_alert_holds_the_next_one_back(db):
    _log(db, "ok", "critical", minutes_ago=10)
    assert _in_cooldown(db) is True


def test_a_sent_recovery_does_not_start_the_cooldown(db):
    # Down 40 minutes ago (outside the window), back 5 minutes ago: a new failure
    # now must go out.
    _log(db, "ok", "critical", minutes_ago=40)
    _log(db, "critical", "ok", minutes_ago=5)
    assert _in_cooldown(db) is False


def test_the_alert_before_a_recovery_still_counts_in_its_window(db):
    _log(db, "ok", "critical", minutes_ago=20)
    _log(db, "critical", "ok", minutes_ago=5)
    assert _in_cooldown(db) is True


def test_a_failed_send_does_not_count(db):
    _log(db, "ok", "critical", minutes_ago=10, success=False)
    assert _in_cooldown(db) is False


# --- R-1947: a cooldown defers the report, it does not drop it ---------------


@pytest.fixture()
def sends(db, monkeypatch):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        alerter,
        "_dispatch",
        lambda rule, check, msg: (
            sent.append((msg["old_status"], msg["new_status"])) or (True, None)
        ),
    )
    # The bell has its own slot (hub_status); these tests are about the rules.
    monkeypatch.setattr(alerter, "_notify_bell", lambda *args: None)
    return sent


def _state(db, status, notified):
    db.add(MonitorState(check_id="chk", status=status, notified_status=notified, since=_NOW))
    db.commit()


def _run(db, monkeypatch, at):
    monkeypatch.setattr(alerter, "utcnow_naive", lambda: at)
    alerter.process_alert(db, db.get(MonitorCheck, "chk"), "ok", "critical")
    db.commit()
    return db.get(MonitorState, "chk").notified_status


def test_a_relapse_in_the_cooldown_is_reported_once_it_ends(db, sends, monkeypatch):
    # Down 20 minutes ago (mailed), back 5 minutes ago (mailed), down again now.
    _log(db, "ok", "critical", minutes_ago=20)
    _log(db, "critical", "ok", minutes_ago=5)
    _state(db, "critical", "ok")

    assert _run(db, monkeypatch, _NOW) == "ok"
    assert sends == []
    # The window of the first alert ends 10 minutes from now.
    assert _run(db, monkeypatch, _NOW + timedelta(minutes=11)) == "critical"
    assert sends == [("ok", "critical")]
    assert _run(db, monkeypatch, _NOW + timedelta(minutes=12)) == "critical"
    assert sends == [("ok", "critical")]


def test_an_escalation_in_the_cooldown_is_reported_once_it_ends(db, sends, monkeypatch):
    _log(db, "ok", "warning", minutes_ago=10)
    _state(db, "critical", "warning")

    assert _run(db, monkeypatch, _NOW) == "warning"
    assert sends == []
    assert _run(db, monkeypatch, _NOW + timedelta(minutes=21)) == "critical"
    assert sends == [("warning", "critical")]


def test_a_recovery_passes_the_cooldown(db, sends, monkeypatch):
    _log(db, "ok", "critical", minutes_ago=10)
    _state(db, "ok", "critical")

    assert _run(db, monkeypatch, _NOW) == "ok"
    assert sends == [("critical", "ok")]


def test_a_problem_no_rule_matches_is_marked_reported(db, sends, monkeypatch):
    # Nothing would ever send it: holding it open would retry on every run.
    db.get(MonitorAlertRule, "mail").match_severity = "warning"
    db.commit()
    _state(db, "critical", "ok")

    assert _run(db, monkeypatch, _NOW) == "critical"
    assert sends == []


def test_a_cooldown_ending_between_claim_and_send_sends_nothing_twice(db, sends, monkeypatch):
    # The hold is decided at the claim; a send after the cooldown ended would leave
    # the problem open and report it again once the new cooldown ends.
    _log(db, "ok", "critical", minutes_ago=20)
    _log(db, "critical", "ok", minutes_ago=5)
    _state(db, "critical", "ok")
    clock = {"now": _NOW}
    monkeypatch.setattr(alerter, "utcnow_naive", lambda: clock["now"])
    build = alerter.build_message

    def slow_build(*args):
        clock["now"] = _NOW + timedelta(minutes=11)
        return build(*args)

    monkeypatch.setattr(alerter, "build_message", slow_build)
    alerter.process_alert(db, db.get(MonitorCheck, "chk"), "ok", "critical")
    db.commit()
    assert sends == []

    assert _run(db, monkeypatch, _NOW + timedelta(minutes=12)) == "critical"
    assert _run(db, monkeypatch, _NOW + timedelta(minutes=50)) == "critical"
    assert sends == [("ok", "critical")]


def test_the_default_damping_and_cooldown_in_one_flow(db, sends, monkeypatch):
    # The check keeps the defaults (3 failures, 2 successes), the rule its 30 minutes.
    def run(minute, result):
        at = _NOW + timedelta(minutes=minute)
        monkeypatch.setattr(alerter, "utcnow_naive", lambda: at)
        check = db.get(MonitorCheck, "chk")
        old, new, _ = apply_result(db, check, db.get(MonitorState, "chk"), result, result, None, at)
        db.commit()
        alerter.process_alert(db, check, old, new)
        db.commit()
        return db.get(MonitorState, "chk").status

    assert db.get(MonitorCheck, "chk").consecutive_fails == 3
    assert [run(0, "critical"), run(1, "critical")] == ["ok", "ok"]
    assert sends == []
    assert run(2, "critical") == "critical"
    assert [new for _, new in sends] == ["critical"]

    assert run(3, "ok") == "critical"
    assert run(4, "ok") == "ok"
    assert [new for _, new in sends] == ["critical", "ok"]

    # The relapse is damped like the first time, and then held by the cooldown.
    for minute in (5, 6, 7):
        run(minute, "critical")
    assert db.get(MonitorState, "chk").status == "critical"
    assert [new for _, new in sends] == ["critical", "ok"]
    # It waits until 30 minutes after the first mail have passed.
    run(31, "critical")
    assert [new for _, new in sends] == ["critical", "ok"]
    run(33, "critical")
    assert [new for _, new in sends] == ["critical", "ok", "critical"]
