# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Background scheduler for monitoring checks.

Dedicated APScheduler instance (independent of the AdminHelper server).
"""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime, timedelta

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.alert_bundle import FLUSH_SECONDS, flush_agent_alerts
from app.bell_catch_up import CATCH_UP_SECONDS, catch_up_bell
from app.check_engine import execute_check, lock_state
from app.check_types import PUSH_ONLY_TYPES
from app.core.config import ALERT_LOG_RETENTION_DAYS
from app.core.time import utcnow_naive

logger = logging.getLogger("monitor.scheduler")

# Explicit instead of APScheduler defaults (audit, target 250-500 servers):
# - misfire_grace_time: the default of 1s silently DROPS a run that starts
#   late (e.g. the pool is busy with slow HTTP/TCP checks) — 30s keeps the
#   data point instead of leaving a gap in the time series.
# - 30 workers for checks: they are I/O-bound and mostly answer within
#   seconds, but the check schemas allow timeouts up to 300s, so a handful of
#   dead targets can hold the pool; runs that start over 30s late then drop.
# - System jobs (alert bundle, bell catch-up, cleanups) run in their own pool
#   of 3, so checks that hold every check worker cannot delay an alert
#   (R-2009). Three: both cleanups start at once at startup, and the bundle
#   and the catch-up run every half minute beside them.
# - coalesce/max_instances are the defaults, pinned here as a decision:
#   several missed runs collapse into one, a check never overlaps itself.
CHECK_WORKERS = 30
SYSTEM_WORKERS = 3
SYSTEM_EXECUTOR = "system"


def executors() -> dict[str, ThreadPoolExecutor]:
    """Fresh pools for a scheduler: "default" runs the checks, "system" the system jobs."""
    return {
        "default": ThreadPoolExecutor(CHECK_WORKERS),
        SYSTEM_EXECUTOR: ThreadPoolExecutor(SYSTEM_WORKERS),
    }


scheduler = BackgroundScheduler(
    timezone="UTC",
    executors=executors(),
    job_defaults={
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": 30,
    },
)

_INTERVAL_MAP = {
    "1m": {"minutes": 1},
    "5m": {"minutes": 5},
    "15m": {"minutes": 15},
    "30m": {"minutes": 30},
    "1h": {"hours": 1},
    "6h": {"hours": 6},
    "12h": {"hours": 12},
    "24h": {"hours": 24},
}


def _parse_trigger(interval: str, *, random_phase: bool = False, last_run: datetime | None = None):
    """Converts a fixed-interval string into an APScheduler trigger.

    With `random_phase` the first run comes at a random point of the first period
    instead of at its end; the period itself stays exact. With `last_run` (naive
    UTC) the first run is one period after it, or at a random point of the first
    minute when that has passed.
    """
    if interval not in _INTERVAL_MAP:
        raise ValueError(
            f"Ungueltiges Intervall: {interval!r}. Erlaubt: {', '.join(_INTERVAL_MAP)}"
        )
    period = _INTERVAL_MAP[interval]
    if last_run is not None:
        now = datetime.now(UTC)
        due = last_run.replace(tzinfo=UTC) + timedelta(**period)
        if due <= now:
            # After a long stop every overdue check would fire at the same moment; a run
            # that waits in the pool past misfire_grace_time is dropped, and the next one
            # comes a full period later. A minute spreads them, as for central checks.
            due = now + timedelta(minutes=1) * random.random()
        return IntervalTrigger(**period, start_date=due)
    if not random_phase:
        return IntervalTrigger(**period)
    # Central checks (R-1224): loaded at start-up or created together they would all
    # fire at once, and app.central.limits would skip most of them. APScheduler's
    # jitter moves every single run, so two runs of a mail check could come closer
    # than the mail spacing; a random phase spreads the checks and keeps each period.
    start = datetime.now(UTC) + timedelta(**period) * random.random()
    return IntervalTrigger(**period, start_date=start)


def interval_timedelta(interval: str) -> timedelta | None:
    """The period a check of this interval runs at ("5m" -> 5 minutes); None for
    a string the scheduler does not take, whose check is never scheduled."""
    kwargs = _INTERVAL_MAP.get(interval)
    return timedelta(**kwargs) if kwargs else None


def add_check(
    check_id: str, interval: str, check_type: str | None, last_run: datetime | None = None
) -> None:
    """Registers or updates a check in the scheduler; a job whose period is
    unchanged keeps its next run (R-1696). load_all_checks passes the check's
    last run (`last_run`, naive UTC), so a restart keeps its phase as well.

    Push-only checks (agent_resources, service_process, ...) are skipped, since
    they are only evaluated on the agent report. check_type is mandatory (no
    default) so a caller can't silently schedule ghost jobs for push-only checks
    by forgetting it — the bug template_sync had (2.34).
    """
    if check_type in PUSH_ONLY_TYPES:
        # A check switched to a push-only type (via PUT) must lose any interval job
        # it had as a scheduled type, otherwise the stale job keeps firing
        # execute_check until the next restart (2.114). remove_check is idempotent,
        # so a genuinely new push-only check is unaffected.
        remove_check(check_id)
        return

    trigger = _parse_trigger(interval, random_phase=check_type == "central", last_run=last_run)
    # A new IntervalTrigger starts one period from now: replacing the job on every
    # PUT or template sync pushed the next run out each time.
    job = scheduler.get_job(f"mon_{check_id}")
    if (
        job is not None
        and isinstance(job.trigger, IntervalTrigger)
        and job.trigger.interval == trigger.interval
    ):
        return
    # An overdue start date lies a moment in the past by the time APScheduler
    # computes the first run, which would then come a full period later.
    first_run = {} if last_run is None else {"next_run_time": trigger.start_date}
    scheduler.add_job(
        execute_check,
        trigger=trigger,
        id=f"mon_{check_id}",
        replace_existing=True,
        args=[check_id],
        **first_run,
    )


def remove_check(check_id: str) -> None:
    """Removes a check from the scheduler (idempotent)."""
    # A parallel request (double DELETE, or a template-unassign racing a check-delete) may have
    # already removed the job between a get_job/remove_job pair, so remove_job raises
    # JobLookupError. Catch it — the job being gone IS the desired outcome (4.115).
    try:
        scheduler.remove_job(f"mon_{check_id}")
    except JobLookupError:
        pass


def scheduled_checks() -> set[str]:
    """The ids of the checks that have a job."""
    return {j.id.removeprefix("mon_") for j in scheduler.get_jobs() if j.id.startswith("mon_")}


# When load_all_checks scheduled the checks (naive UTC). A check without a recorded run
# fires one full period after it is added: until then GET /health/detail counts this
# moment as its run.
loaded_at: datetime | None = None


def load_all_checks() -> None:
    """Loads and schedules all active checks at startup."""
    from app.core.database import SessionLocal
    from app.exception_scope import runs
    from app.models import MonitorCheck, MonitorState

    global loaded_at
    db = SessionLocal()
    try:
        checks = db.query(MonitorCheck).filter(runs).all()
        last_runs = dict(
            db.query(MonitorState.check_id, MonitorState.last_check).filter(
                MonitorState.last_check.isnot(None)
            )
        )
        count = 0
        skipped = 0
        for check in checks:
            if check.check_type in PUSH_ONLY_TYPES:
                skipped += 1
                continue
            try:
                add_check(check.id, check.interval, check.check_type, last_runs.get(check.id))
                count += 1
            except ValueError as exc:
                logger.warning("Check %s (%s): %s", check.id, check.name, exc)
        logger.info("%d Monitoring-Checks geladen (%d Push-Only uebersprungen)", count, skipped)
        loaded_at = utcnow_naive()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# System jobs (not user-configurable)
# ---------------------------------------------------------------------------

_ALERT_LOG_CLEANUP_JOB_ID = "system:alert-log-cleanup"


def _run_alert_log_cleanup() -> None:
    """Delete alert-log entries older than the retention window so
    monitor_alert_log does not grow without bound (flapping checks write an
    entry per transition). Same pattern as the server's blacklist cleanup."""
    from app.core.database import SessionLocal
    from app.models import MonitorAlertLog

    cutoff = utcnow_naive() - timedelta(days=ALERT_LOG_RETENTION_DAYS)
    db = SessionLocal()
    try:
        removed = (
            db.query(MonitorAlertLog)
            .filter(MonitorAlertLog.sent_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.commit()
        if removed:
            logger.info(
                "Alert-Log-Cleanup: %d Eintraege aelter als %d Tage entfernt",
                removed,
                ALERT_LOG_RETENTION_DAYS,
            )
    except Exception:
        db.rollback()
        logger.exception("Alert-Log-Cleanup fehlgeschlagen")
    finally:
        db.close()


def schedule_alert_log_cleanup(hours: int = 24) -> None:
    """Register the periodic alert-log cleanup (idempotent). Runs once
    immediately at start and then every `hours` hours."""
    scheduler.add_job(
        _run_alert_log_cleanup,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(hours=hours),
        id=_ALERT_LOG_CLEANUP_JOB_ID,
        replace_existing=True,
        next_run_time=datetime.now(UTC),
    )


_HISTORY_CLEANUP_JOB_ID = "system:history-cleanup"
# The status change log keeps 90 days whatever ALERT_LOG_RETENTION_DAYS says (ADR 0004 §5);
# an object that has been gone for 30 days is deleted (Kevin 2026-11-19).
STATUS_LOG_RETENTION_DAYS = 90
OBJECT_GONE_RETENTION_DAYS = 30
# An ended exception stays readable this long (R-1636, Kevin 2026-11-25).
EXCEPTION_ENDED_RETENTION_DAYS = 90


def _run_history_cleanup() -> None:
    """Delete status changes older than STATUS_LOG_RETENTION_DAYS, objects gone for
    longer than OBJECT_GONE_RETENTION_DAYS and exceptions ended longer than
    EXCEPTION_ENDED_RETENTION_DAYS ago. A once exception past its end is ended first
    (expired), and a once maintenance window goes as long after its end."""
    from app.core.database import SessionLocal
    from app.models import (
        MonitorException,
        MonitorMaintenance,
        MonitorObjectState,
        MonitorStatusChange,
    )

    now = utcnow_naive()
    db = SessionLocal()
    try:
        removed = (
            db.query(MonitorStatusChange)
            .filter(MonitorStatusChange.at < now - timedelta(days=STATUS_LOG_RETENTION_DAYS))
            .delete(synchronize_session=False)
        )
        # A once exception past its end counts as ended (exception_scope.state) but kept no
        # ended_at, so the retention below never reached it and every alert decision loaded
        # it again (R-2005). Only a row still open: a user's end keeps who set it.
        expired = (
            db.query(MonitorException)
            .filter(
                MonitorException.duration_kind == "once",
                MonitorException.ends_at <= now,
                MonitorException.ended_at.is_(None),
            )
            .update(
                {
                    MonitorException.ended_at: MonitorException.ends_at,
                    MonitorException.ended_by: "system",
                    MonitorException.ended_by_id: None,
                    MonitorException.ended_reason: "expired",
                },
                synchronize_session=False,
            )
        )
        cutoff_ended = now - timedelta(days=EXCEPTION_ENDED_RETENTION_DAYS)
        ended = (
            db.query(MonitorException)
            .filter(MonitorException.ended_at < cutoff_ended)
            .delete(synchronize_session=False)
        )
        # The frozen maintenance table has no ended_at: a once window is over at ends_at.
        windows = (
            db.query(MonitorMaintenance)
            .filter(MonitorMaintenance.kind == "once", MonitorMaintenance.ends_at < cutoff_ended)
            .delete(synchronize_session=False)
        )
        db.commit()
        # Per check under its state lock, in check-id order like the writers: an object that
        # apply_objects is just bringing back must not vanish under it. The filter is read
        # again under the lock, so an object back meanwhile stays.
        cutoff = now - timedelta(days=OBJECT_GONE_RETENTION_DAYS)
        stale = MonitorObjectState.gone_at < cutoff
        gone = 0
        check_ids = [
            check_id
            for (check_id,) in db.query(MonitorObjectState.check_id)
            .filter(stale)
            .distinct()
            .order_by(MonitorObjectState.check_id)
        ]
        for check_id in check_ids:
            lock_state(db, check_id)
            gone += (
                db.query(MonitorObjectState)
                .filter(MonitorObjectState.check_id == check_id, stale)
                .delete(synchronize_session=False)
            )
            db.commit()
        if removed:
            logger.info(
                "History cleanup: removed %d status changes older than %d days",
                removed,
                STATUS_LOG_RETENTION_DAYS,
            )
        if gone:
            logger.info(
                "History cleanup: removed %d objects gone for more than %d days",
                gone,
                OBJECT_GONE_RETENTION_DAYS,
            )
        if ended:
            logger.info(
                "History cleanup: removed %d exceptions ended more than %d days ago",
                ended,
                EXCEPTION_ENDED_RETENTION_DAYS,
            )
        if expired:
            logger.info("History cleanup: ended %d once exceptions past their end", expired)
        if windows:
            logger.info(
                "History cleanup: removed %d once maintenance windows ended more than %d days ago",
                windows,
                EXCEPTION_ENDED_RETENTION_DAYS,
            )
    except Exception:
        db.rollback()
        logger.exception("History cleanup failed")
    finally:
        db.close()


def schedule_history_cleanup(hours: int = 24) -> None:
    """Register the periodic history cleanup (idempotent). Runs once
    immediately at start and then every `hours` hours."""
    scheduler.add_job(
        _run_history_cleanup,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(hours=hours),
        id=_HISTORY_CLEANUP_JOB_ID,
        replace_existing=True,
        next_run_time=datetime.now(UTC),
    )


_TAG_SYNC_JOB_ID = "system:tag-sync"


def _run_tag_sync() -> None:
    """Safety-net reconciliation of tag-based template assignments — catches
    server-notifies that were lost while the monitoring service was down.
    Imports stay function-local: tag_sync -> template_sync -> scheduler would
    otherwise be an import cycle."""
    from app.core.database import SessionLocal
    from app.tag_sync import sync_tag_assignments

    db = SessionLocal()
    try:
        sync_tag_assignments(db)
    except Exception:
        db.rollback()
        logger.exception("Tag-sync job failed")
    finally:
        db.close()


def schedule_tag_sync(minutes: int = 15) -> None:
    """Register the periodic tag-sync safety net (idempotent). First run after
    one interval — startup materialization is not needed: bindings are synced
    on CRUD and by the server's notify hook."""
    scheduler.add_job(
        _run_tag_sync,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(minutes=minutes),
        id=_TAG_SYNC_JOB_ID,
        replace_existing=True,
    )


_AGENT_ALERT_BUNDLE_JOB_ID = "system:agent-alert-bundle"


def schedule_agent_alert_bundle(seconds: int = FLUSH_SECONDS) -> None:
    """Register the agent alert bundle (idempotent): it reports the agent
    heartbeats execute_check leaves open. First run after one interval; the open
    heartbeats wait in monitor_states, so a restart loses none.

    max_instances=1 on the job itself, not only as the scheduler default: the
    claim of a bundle does not reserve the bell (send_bundle records it after
    the POSTs), so a second run at the same time would decide on the bell from
    the record before the first one's events."""
    scheduler.add_job(
        flush_agent_alerts,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(seconds=seconds),
        id=_AGENT_ALERT_BUNDLE_JOB_ID,
        replace_existing=True,
        max_instances=1,
    )


_EXCEPTION_SYNC_JOB_ID = "system:exceptions"


def schedule_exception_sync(seconds: int = 60) -> None:
    """Register the exception sync (idempotent): the checks follow the skips that come and
    go by themselves (R-1903). max_instances=1: a second run would only wait for the first."""
    from app.exception_sync import sync_exceptions

    scheduler.add_job(
        sync_exceptions,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(seconds=seconds),
        id=_EXCEPTION_SYNC_JOB_ID,
        replace_existing=True,
        max_instances=1,
    )


def hurry_exception_sync() -> None:
    """Runs the exception sync now instead of within its minute; without the job (not yet
    scheduled) its first run is on its way anyway."""
    try:
        scheduler.modify_job(_EXCEPTION_SYNC_JOB_ID, next_run_time=datetime.now(UTC))
    except JobLookupError:
        pass


_BELL_CATCH_UP_JOB_ID = "system:bell-catch-up"


def schedule_bell_catch_up(seconds: int = CATCH_UP_SECONDS) -> None:
    """Register the bell catch-up (idempotent): it sends what a failed hub POST
    left the bell behind (R-1572). max_instances=1: two runs at once would each
    send the same lagging checks."""
    scheduler.add_job(
        catch_up_bell,
        executor=SYSTEM_EXECUTOR,
        trigger=IntervalTrigger(seconds=seconds),
        id=_BELL_CATCH_UP_JOB_ID,
        replace_existing=True,
        max_instances=1,
    )
