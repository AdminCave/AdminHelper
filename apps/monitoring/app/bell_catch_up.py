# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Catch-up of the bell (docs/features/kern-monitoring-47.md, R-1572).

process_alert commits the claim before the hub POST (at most once); a POST the hub
does not accept hands back only the bell's slot, and the next evaluation of the
check finds nothing new to report. catch_up_bell, the job system:bell-catch-up,
sends what the bell lags behind: for a running check the status last reported,
for one switched off or skipped the all-clear of the problem the bell still shows. At most
CATCH_UP_MAX checks per run, oldest first, those the hub refused last; the outbox
(R-1561) replaces it later.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from typing import NamedTuple

from sqlalchemy import exists, or_
from sqlalchemy.orm import Session

from app import alerter
from app.core import database
from app.core.time import utcnow_naive
from app.exception_scope import OBJECT_KINDS, check_runs, is_rated
from app.models import MonitorCheck, MonitorObjectState, MonitorState

logger = logging.getLogger(__name__)

# Checks one run sends at most: a hub that is down costs at most this many POSTs
# (5 s timeout each) per run.
CATCH_UP_MAX = 20

# The checks whose catch-up the hub refused: the next run takes them last, so a
# check the hub keeps refusing cannot take every run's budget from the others
# (R-2011). Only checks still lagging stay in it.
_refused: set[str] = set()
CATCH_UP_SECONDS = 60

_PROBLEMS = ("warning", "critical")


def closed_message(check: MonitorCheck, what: str) -> dict:
    """The bell's all-clear of a check taken out of monitoring (``what``: disabled,
    deleted): its alarm is closed, the check is not OK again."""
    name = alerter.subject_safe(check.name)
    return {
        "subject": f"[AdminHelper Monitor] {name}: check {what}",
        "text": f"Check: {check.name} ({check.check_type})\n"
        f"The check was {what}; its alarm is closed.",
    }


def excepted_message(check: MonitorCheck) -> dict:
    """The bell's all-clear of an alarm an exception closed (R-1903): what it reported is
    out of the monitoring, not OK again."""
    name = alerter.subject_safe(check.name)
    return {
        "subject": f"[AdminHelper Monitor] {name}: closed by an exception",
        "text": f"Check: {check.name} ({check.check_type})\n"
        "An exception took its problem out of the monitoring; the alarm is closed.",
    }


class AllClear(NamedTuple):
    """What the all-clear of a deleted check needs once its row is gone."""

    check: SimpleNamespace
    shown: str
    msg: dict


def deleted_all_clear(db: Session, check: MonitorCheck) -> AllClear | None:
    """The all-clear of a check about to be deleted, taken before its row goes;
    None when the bell shows no problem of it. Sent by send_all_clears after the
    commit, as delete_check does (R-1571, R-1601)."""
    state = db.get(MonitorState, check.id)
    if state is None or state.hub_status not in _PROBLEMS:
        return None
    gone = SimpleNamespace(id=check.id, name=check.name, server_id=check.server_id)
    return AllClear(gone, state.hub_status, closed_message(check, "deleted"))


def send_all_clears(clears: list[AllClear]) -> None:
    """Send the all-clears of deleted checks, at the level their alarm reached the
    bell with. Nothing repeats a refused one: the row is gone (until the outbox
    R-1561)."""
    for clear in clears:
        if not alerter.emit_to_hub(clear.check, clear.shown, "ok", clear.msg, severity=clear.shown):
            logger.warning(
                "Check %s deleted: the hub did not take its all-clear, the incident stays open",
                clear.check.id,
            )


def lag_target(check: MonitorCheck, state: MonitorState, running: bool) -> str | None:
    """The status the bell still has to get of the check, None when it shows what
    it should. A running check (``running``: check_runs): the status last reported,
    when the normal dispatch has nothing open (what is to be reported, to_report, is
    ``notified_status``), the bell would show it and shows a problem where none was
    reported or none where one was, or critical where warning was. One switched off
    or skipped: ok while the bell shows a problem."""
    if not running:
        return "ok" if state.hub_status in _PROBLEMS else None
    notified = state.notified_status
    if notified not in ("ok", *_PROBLEMS) or alerter.alert_status(state.to_report()[0]) != notified:
        return None
    if alerter.hub_decision(state.hub_status, notified, check.severity) != "emit":
        return None
    if (state.hub_status in _PROBLEMS) != (notified in _PROBLEMS):
        return notified
    # Both problems. hub_status is capped at the severity of its time, never above
    # the status it was recorded from: critical shown of a warning is a step down.
    # Warning shown of a critical may be a raised severity as well as a refused
    # escalation; the two are not told apart, so a severity change never pings (R-1619).
    return notified if (state.hub_status, notified) == ("critical", "warning") else None


def _candidates(db: Session) -> list[str]:
    """Ids of the checks that may lag, oldest state first; lag_target decides. A
    check with a reservation in flight already carries what it is about to show."""
    rows = (
        db.query(MonitorState.check_id)
        .join(MonitorCheck, MonitorCheck.id == MonitorState.check_id)
        .filter(
            or_(
                MonitorState.hub_status.in_(_PROBLEMS),
                MonitorState.notified_status.in_(_PROBLEMS),
            )
        )
        .order_by(MonitorState.since, MonitorState.check_id)
        .all()
    )
    return [row.check_id for row in rows]


def _an_exception_closed(db: Session, state: MonitorState) -> bool:
    """Whether the check stands ok because an exception took out what was wrong, not because
    it is ok again: an object it excludes changed with the check, in the same result
    (apply_result, apply_objects). A probe has no such objects and keeps no time with the
    rules an exception takes out (`excepted`): with one its all-clear says exception. So
    does that of a check still bad by what an exception mutes."""
    if state.reporting is not None and alerter.alert_status(state.status) in _PROBLEMS:
        return True
    try:
        details = json.loads(state.details) if state.details else None
    except (TypeError, ValueError):
        details = None
    if isinstance(details, dict) and details.get("excepted"):
        return True
    row = MonitorObjectState
    return db.query(
        exists().where(
            row.check_id == state.check_id,
            row.since == state.since,
            row.excluded.is_not(None),
            row.excluded.not_in([kind.list_key for kind in OBJECT_KINDS.values()]),
        )
    ).scalar()


def _catch_up_one(db: Session, check_id: str) -> bool | None:
    """Send what the bell lags behind of one check: whether the hub took it, None
    when nothing was sent (another session holds the row, nothing lags, the check
    runs and is muted)."""
    state = (
        db.query(MonitorState)
        .filter(MonitorState.check_id == check_id)
        .with_for_update(skip_locked=True)
        .first()
    )
    check = db.get(MonitorCheck, check_id)
    if state is None or check is None:
        db.rollback()
        return None
    now = utcnow_naive()
    running = check_runs(db, check)
    # A check an exception keeps from being rated is shown as ok whatever its state says.
    rated = running and is_rated(db, check, now)
    target = lag_target(check, state, rated)
    # One that does not run or is not rated is cleared muted or not, as its switch clears it.
    if target is None or (rated and alerter.muted_reason(db, check, now) is not None):
        db.rollback()
        return None

    old = alerter.alert_status(alerter.reported_status(state.hub_status))
    severity = alerter.bell_severity(state.hub_status, old, target, check.severity)
    if running:
        excepted = not rated or (target == "ok" and _an_exception_closed(db, state))
    else:
        excepted = check.enabled and check.skipped_by is not None
    if excepted:
        msg = excepted_message(check)
    elif not running:
        msg = closed_message(check, "disabled")
    else:
        msg = alerter.build_message(db, check, old, target)
    # Reserve the slot as process_alert does, so a dispatch that starts during the
    # POST reads what this one is about to show.
    before = (state.hub_status, state.hub_sent_at)
    reserved = alerter.bell_record(target, check.severity, state.hub_sent_at, now)
    state.hub_status, state.hub_sent_at = reserved
    db.commit()

    if alerter.emit_to_hub(check, old, target, msg, severity=severity):
        return True
    alerter.release_hub_slot(db, check_id, reserved, before)
    db.commit()
    return False


def catch_up_bell() -> None:
    """The job system:bell-catch-up: send at most CATCH_UP_MAX lagging checks to the
    bell, oldest first. Each check is claimed under its own row lock (FOR UPDATE
    SKIP LOCKED), so a dispatch that holds the row is left alone. A failed POST
    hands the slot back and counts against the cap: the check waits for the next
    run, behind the others. Without a hub nothing could be sent, so the job does
    nothing. Errors are logged and rolled back."""
    if not alerter.SERVER_HUB_URL or not alerter.INTERNAL_API_KEY:
        return
    db = database.SessionLocal()
    try:
        ids = _candidates(db)
        db.rollback()
        _refused.intersection_update(ids)
        ids.sort(key=lambda check_id: check_id in _refused)
        sent = 0
        for check_id in ids:
            if sent >= CATCH_UP_MAX:
                break
            taken = _catch_up_one(db, check_id)
            if taken is None:
                continue
            sent += 1
            if taken:
                _refused.discard(check_id)
            else:
                _refused.add(check_id)
    except Exception:
        logger.exception("Bell catch-up failed")
        db.rollback()
    finally:
        db.close()
