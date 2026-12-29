# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Brings the checks in line with the exceptions that come and go by themselves (R-1903).

A skip with a duration, or of a check type, a server or a tag, starts and ends without a
request: with the clock, with a tag, with a new check. settle compares the skip that holds
each check now with the mark the check carries (MonitorCheck.skipped_by) and settles what
differs, so a missed run is made up by the next one and a restart loses nothing.

A no_rating of whole checks comes and goes the same way. It leaves their state alone
(exception_scope.CHECK_SCOPES); settle counts a problem reported before it as closed.

It sends nothing: the bell's catch-up clears the alarm of a check it stopped or took out of
the rating, so a hub that does not answer cannot keep a window from closing."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from sqlalchemy.orm import Session

from app.check_engine import lock_state
from app.check_types import PUSH_ONLY_TYPES
from app.core import database
from app.core.time import utcnow_naive
from app.exception_scope import check_runs, is_rated, load_muting, load_wide_skips, runs
from app.models import MonitorCheck, MonitorState
from app.scheduler import (
    add_check,
    hurry_exception_sync,
    interval_timedelta,
    remove_check,
    scheduled_checks,
)

logger = logging.getLogger("monitor.exception_sync")

# Checks a request settles before it answers; the job takes the rest at once.
REQUEST_MAX = 200

_PROBLEMS = ("warning", "critical")

# One sync at a time: from the exceptions it read before, the job would put back a mark a
# request has just cleared. One process (main.py), so a lock in memory is enough.
_lock = threading.Lock()


def sync_exceptions(*, starting: bool = False) -> None:
    """The job system:exceptions, and once at start (``starting``), before the checks are
    scheduled (scheduler.load_all_checks)."""
    db = database.SessionLocal()
    try:
        settle(db)
        if not starting:
            _restore_jobs(db)
    except Exception:
        db.rollback()
        logger.exception("Exception sync failed")
    finally:
        db.close()


def settle_after_change(db: Session) -> None:
    """For a request, once its exception is committed: the checks follow before the answer,
    at most REQUEST_MAX of them. The exception is stored, so nothing here fails the request."""
    try:
        done = settle(db, REQUEST_MAX)
    except Exception:
        db.rollback()
        logger.exception("Settling the checks after a change of an exception failed")
        done = False
    if not done:
        hurry_exception_sync()


def settle(db: Session, limit: int | None = None) -> bool:
    """Settles the checks whose mark differs from the skip that holds them now and those with
    a reported problem that are no longer rated, at most ``limit``, each in a transaction of
    its own: one that fails keeps no other from following. Whether none is left. Commits."""
    with _lock:
        now = utcnow_naive()
        steps = [(_settle_check, check_id) for check_id in _differing(db, now)]
        steps += [(_acknowledge, check_id) for check_id in _reported_unrated(db, now)]
        db.rollback()
        for step, check_id in steps[:limit]:
            try:
                step(db, check_id)
            except Exception:
                db.rollback()
                logger.exception("Check %s could not follow its exceptions", check_id)
    return limit is None or len(steps) <= limit


def _differing(db: Session, now: datetime) -> list[str]:
    skips = load_wide_skips(db, now)
    rows = db.query(
        MonitorCheck.id, MonitorCheck.check_type, MonitorCheck.server_id, MonitorCheck.skipped_by
    )
    if not skips.exceptions:
        rows = rows.filter(MonitorCheck.skipped_by.is_not(None))
    differing = []
    for row in rows.order_by(MonitorCheck.id):
        skip = skips.over(row.id, row.check_type, row.server_id, now)
        if (skip.id if skip is not None else None) != row.skipped_by:
            differing.append(row.id)
    return differing


def _reported_unrated(db: Session, now: datetime) -> list[str]:
    """The checks a no_rating takes in now whose last report was a problem."""
    muting = load_muting(db, now)
    if all(e.effect != "no_rating" for e in muting.exceptions):
        return []
    rows = (
        db.query(MonitorCheck.id)
        .join(MonitorState, MonitorState.check_id == MonitorCheck.id)
        .filter(MonitorState.notified_status.in_(_PROBLEMS), muting.unrated())
        .order_by(MonitorCheck.id)
    )
    return [row.id for row in rows]


def _acknowledge(db: Session, check_id: str) -> None:
    """The report of a check that is no longer rated counts as closed, unless the exception
    ended since the check was picked: its problem would go out a second time."""
    state = lock_state(db, check_id)
    check = db.get(MonitorCheck, check_id)
    if check is not None and not is_rated(db, check, utcnow_naive()):
        _stopped(state)
    db.commit()


def _settle_check(db: Session, check_id: str) -> None:
    # The check before its state, as its switch locks them. FOR NO KEY UPDATE: a report that
    # holds the state may still insert a row that refers to the check.
    check = (
        db.query(MonitorCheck)
        .filter(MonitorCheck.id == check_id)
        .with_for_update(key_share=True)
        .first()
    )
    if check is None:
        db.rollback()
        return
    state = lock_state(db, check_id)
    # Read again under the locks: the exception may have ended since the comparison.
    now = utcnow_naive()
    skip = load_wide_skips(db, now).over(check.id, check.check_type, check.server_id, now)
    ran = check_runs(db, check)
    check.skipped_by = skip.id if skip is not None else None
    db.flush()
    runs = check_runs(db, check)
    interval, check_type = check.interval, check.check_type
    last_check = state.last_check if state is not None else None
    last_run = _last_run(check_type, last_check, check.created_at)
    if ran and not runs:
        _stopped(state)
    elif runs and not ran:
        _started(check, state, now)
    db.commit()
    if ran and not runs:
        remove_check(check_id)
    elif runs and not ran:
        add_check(check_id, interval, check_type, last_run)


def _restore_jobs(db: Session) -> None:
    """Gives a check that runs its job back. Who read a check as held may remove its job
    after the skip ended here (a template sync collects its changes and applies them after
    its commit): the marks agree by then, and nothing else would run the check again."""
    scheduled = scheduled_checks()
    rows = (
        db.query(
            MonitorCheck.id,
            MonitorCheck.interval,
            MonitorCheck.check_type,
            MonitorCheck.created_at,
            MonitorState.last_check,
        )
        .outerjoin(MonitorState, MonitorState.check_id == MonitorCheck.id)
        .filter(runs, MonitorCheck.check_type.not_in(PUSH_ONLY_TYPES))
        .all()
    )
    for row in rows:
        if row.id in scheduled or interval_timedelta(row.interval) is None:
            continue
        logger.warning("Check %s runs but had no job; scheduled again", row.id)
        last_run = _last_run(row.check_type, row.last_check, row.created_at)
        add_check(row.id, row.interval, row.check_type, last_run)


def _stopped(state: MonitorState | None) -> None:
    """A problem reported before counts as closed, so what is there after the exception is
    reported anew; the bell's catch-up clears its alarm (lag_target of a check that does not
    run or is not rated)."""
    if state is not None and state.notified_status in _PROBLEMS:
        state.notified_status = "ok"


def _started(check: MonitorCheck, state: MonitorState | None, now: datetime) -> None:
    """Unlike a check switched on (check_switch.started) it keeps its failures: with a skip
    every night a check that runs once a day would never count to three."""
    # Its change counts as a run for the scheduler's lag (main.py), like a new check's.
    check.updated_at = now
    if state is not None:
        state.status, state.since, state.reporting = "unknown", now, None


def _last_run(
    check_type: str | None, last_check: datetime | None, created_at: datetime | None
) -> datetime | None:
    """What its period counts from after the skip: a period begun anew each morning would
    never end for a check that runs once a day, one overdue runs within a minute. Only the
    heartbeat waits a full period, else it would rate the silence of the window itself."""
    if check_type == "agent_ping":
        return None
    return last_check or created_at
