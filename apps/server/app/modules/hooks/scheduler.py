# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Background scheduler for scheduled hooks.

Uses APScheduler's BackgroundScheduler (its own thread pool).
"""

import logging
import re
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

# misfire_grace_time explicit (audit): the APScheduler default of 1s silently
# drops a run that starts late (busy pool) — 30s executes it instead.
# coalesce/max_instances are the defaults, pinned as a decision.
scheduler = BackgroundScheduler(
    timezone="UTC",
    job_defaults={
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": 30,
    },
)

INTERVAL_MAP = {
    "1m": {"minutes": 1},
    "5m": {"minutes": 5},
    "15m": {"minutes": 15},
    "30m": {"minutes": 30},
    "1h": {"hours": 1},
    "6h": {"hours": 6},
    "12h": {"hours": 12},
    "24h": {"hours": 24},
}


# The weekday field read as standard cron (Vixie cron, entry.c get_range): a part is "*",
# a value or a range, and only "*" and a range take a "/step"; a value is a number from
# 0 to 7 (0 and 7 are Sunday) or a name, which counts as its number, also as a range end.
# APScheduler 3.x counts from Monday in from_crontab, so "1-5" ran Tuesday to Saturday
# (R-0249). The field goes on as the list of meant days: APScheduler rejects a range
# across the end of the week ("sun-sat").
_CRON_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
_WEEKDAY_PART = re.compile(
    r"(?:(?P<star>\*)|(?P<first>[0-9]+|[a-z]+)(?:-(?P<last>[0-9]+|[a-z]+))?)(?:/(?P<step>[0-9]+))?",
    re.IGNORECASE,
)


def _weekday_value(token: str) -> int:
    if token.isdigit():
        return int(token)
    if token.lower() in _CRON_WEEKDAYS:
        return _CRON_WEEKDAYS.index(token.lower())
    raise ValueError(f"invalid weekday {token!r}")


def _cron_weekdays(field: str) -> str:
    """The weekday field of a cron expression, as APScheduler reads standard cron."""
    if field == "*":
        return field
    days: set[int] = set()
    for part in field.split(","):
        m = _WEEKDAY_PART.fullmatch(part)
        if not m or (m["step"] and m["first"] and not m["last"]):
            raise ValueError(f"invalid weekday {part!r}")
        if m["star"]:
            first, last = 0, 7
        else:
            first = _weekday_value(m["first"])
            last = _weekday_value(m["last"]) if m["last"] else first
            # Vixie rejects "sat-sun" (sun is 0 there); APScheduler ran it as Saturday
            # and Sunday, so a stored hook with it keeps running.
            if m["last"] and m["last"].lower() == "sun" and first > 0:
                last = 7
        step = int(m["step"] or 1)
        if last > 7 or first > last or step < 1:
            raise ValueError(f"invalid weekday {part!r}")
        days.update(day % 7 for day in range(first, last + 1, step))
    return ",".join(_CRON_WEEKDAYS[day] for day in sorted(days))


def _parse_trigger(interval: str):
    """Convert an interval string or cron expression into an APScheduler trigger."""
    if interval in INTERVAL_MAP:
        return IntervalTrigger(**INTERVAL_MAP[interval])
    parts = interval.split()
    if len(parts) == 5:
        parts[4] = _cron_weekdays(parts[4])
        # Cron expressions are documented as UTC. A trigger built without a timezone takes
        # tzlocal.get_localzone(), i.e. TZ (Europe/Berlin in Compose), not the scheduler's
        # timezone="UTC": that one only applies to triggers the scheduler builds from an alias.
        return CronTrigger.from_crontab(" ".join(parts), timezone=UTC)
    raise ValueError(
        f"Ungültiges Intervall: {interval!r}. Erlaubt: {', '.join(INTERVAL_MAP)} oder Cron (5 Felder)"
    )


def _naive_utc(dt: datetime) -> datetime:
    """A job's next_run_time as naive UTC, the storage convention of hooks.next_run
    (app.core.time). It carries the trigger's zone, which for an interval is still TZ:
    dropping the tzinfo without converting stored the local wall time as UTC."""
    return dt.astimezone(UTC).replace(tzinfo=None)


def _execute_scheduled_hook(hook_id: str) -> None:
    from app.core.database import SessionLocal
    from app.core.time import iso_utc
    from app.modules.hooks.models import Hook
    from app.modules.hooks.script_runner import (
        failed_run_error,
        notify_hook_failure,
        raised_run_error,
        run_hook_script,
    )

    db = SessionLocal()
    try:
        hook = db.query(Hook).filter(Hook.id == hook_id, Hook.enabled.is_(True)).first()
        if not hook:
            return

        now = datetime.now(UTC)
        last_run_str = iso_utc(hook.last_run)

        hook.last_run = now.replace(tzinfo=None)
        job = scheduler.get_job(hook_id)
        if job and job.next_run_time:
            hook.next_run = _naive_utc(job.next_run_time)
        db.commit()

        try:
            result = run_hook_script(
                script=hook.script,
                hook_type="schedule",
                context={"triggered_at": iso_utc(now), "last_run": last_run_str},
            )
            error = failed_run_error(result)
            if error is not None:
                logger.warning("Scheduled hook %r failed: %r", hook.name, error)
                notify_hook_failure(db, hook, error)
        except Exception as exc:
            logger.exception("Scheduled Hook '%s' fehlgeschlagen", hook.name)
            notify_hook_failure(db, hook, raised_run_error(exc))
    finally:
        db.close()


# The least wait of an overdue interval hook after a (re)start, so a restart does not
# fire every overdue hook in the same instant as the scheduler comes up.
_OVERDUE_DELAY = timedelta(seconds=30)


def add_hook(hook_id: str, interval: str, last_run: datetime | None = None) -> None:
    """Register a scheduled hook, or register it again if its trigger changed; a job
    whose trigger is unchanged keeps its next run. last_run (naive UTC, hooks.last_run)
    places a new interval job one interval after it, not one after now."""
    trigger = _parse_trigger(interval)
    # A new IntervalTrigger starts at now + interval, and the reconcile calls this every
    # 30 s: replacing an unchanged job would push its next run out forever.
    job = scheduler.get_job(hook_id)
    if job is not None and str(job.trigger) == str(trigger):
        return
    if last_run is not None and isinstance(trigger, IntervalTrigger):
        # After a restart of the scheduler every job is new: without this, each restart
        # would put off every interval hook by a whole interval.
        due = last_run.replace(tzinfo=UTC) + trigger.interval
        trigger = IntervalTrigger(
            seconds=trigger.interval_length,
            start_date=max(due, datetime.now(UTC) + _OVERDUE_DELAY),
        )
    scheduler.add_job(
        _execute_scheduled_hook,
        trigger=trigger,
        id=hook_id,
        replace_existing=True,
        args=[hook_id],
    )


def remove_hook(hook_id: str) -> None:
    """Remove a scheduled hook from the scheduler."""
    if scheduler.get_job(hook_id):
        scheduler.remove_job(hook_id)


def get_next_run(hook_id: str) -> datetime | None:
    """Get the next_run_time of a registered job."""
    job = scheduler.get_job(hook_id)
    if job and job.next_run_time:
        return _naive_utc(job.next_run_time)
    return None


# Hooks whose stored interval the scheduler cannot read, as (hook id, interval). The
# reconcile runs every 30 s: without this a hook stored before the routes validated
# with _parse_trigger (R-0235) would warn on every run — or, as before, never.
_unreadable_warned: set[tuple[str, str]] = set()


def reconcile_scheduled_hooks(db=None) -> None:
    """Sync the scheduler's jobs with the hooks table (the source of truth).

    Runs in the dedicated scheduler process: the web workers no longer register
    jobs directly (they have no running scheduler), so this reconcile is how a
    newly created / changed / deleted scheduled hook reaches the scheduler. It
    is idempotent — add_hook leaves an unchanged job alone and replaces a changed one,
    and stale jobs are removed.
    Also persists next_run back to the DB so the API can show it. ``db`` is an
    optional session (the periodic job opens its own; tests inject one).
    """
    from app.modules.hooks.models import Hook

    own_session = db is None
    if own_session:
        from app.core.database import SessionLocal

        db = SessionLocal()
    try:
        hooks = db.query(Hook).filter(Hook.hook_type == "schedule", Hook.enabled.is_(True)).all()
        active_ids: set[str] = set()
        for hook in hooks:
            if not hook.schedule_interval:
                continue
            try:
                # unchanged job stays -> idempotent
                add_hook(hook.id, hook.schedule_interval, hook.last_run)
                active_ids.add(hook.id)
            except ValueError:
                key = (hook.id, hook.schedule_interval)
                if key not in _unreadable_warned:
                    _unreadable_warned.add(key)
                    logger.warning(
                        "Scheduled hook %s has an interval the scheduler cannot read (%r); "
                        "it does not run until the interval is fixed",
                        hook.id,
                        hook.schedule_interval,
                    )
                continue

        # Drop jobs whose hook is gone or disabled (leave the system:* jobs alone).
        for job in scheduler.get_jobs():
            if job.id.startswith("system:"):
                continue
            if job.id not in active_ids:
                scheduler.remove_job(job.id)

        # Persist next_run for the API/UI.
        for hook in hooks:
            if hook.id not in active_ids:
                continue
            next_run = get_next_run(hook.id)
            if next_run and hook.next_run != next_run:
                hook.next_run = next_run
        db.commit()
    finally:
        if own_session:
            db.close()


# Backwards-compatible alias: the initial load is just a reconcile.
load_all_scheduled_hooks = reconcile_scheduled_hooks


_HOOK_RECONCILE_JOB_ID = "system:hook-reconcile"


def schedule_hook_reconcile(seconds: int = 30) -> None:
    """Register the periodic hook-reconcile (idempotent). Runs in the scheduler
    process so DB changes by the web workers propagate within `seconds`."""
    scheduler.add_job(
        reconcile_scheduled_hooks,
        trigger=IntervalTrigger(seconds=seconds),
        id=_HOOK_RECONCILE_JOB_ID,
        replace_existing=True,
        next_run_time=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# System jobs (not user-configurable)
# ---------------------------------------------------------------------------


def _run_in_session(fail_label: str, work) -> None:
    """Run a system-job body in a fresh DB session, guaranteeing the close and a
    uniform failure log. ``work(db)`` does the cleanup and returns its own success
    message (or None) — so each job keeps its specific text/format (2.49)."""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        msg = work(db)
        if msg:
            logger.info(msg)
    except Exception:
        logger.exception("%s fehlgeschlagen", fail_label)
    finally:
        db.close()


def _register_system_job(runner, job_id: str, **trigger_kw) -> None:
    """Register a system job: run once immediately at startup, then on the given
    IntervalTrigger interval; idempotent (replace_existing). Shared by the
    schedule_* helpers so the add_job boilerplate lives in one place (2.49)."""
    scheduler.add_job(
        runner,
        trigger=IntervalTrigger(**trigger_kw),
        id=job_id,
        replace_existing=True,
        next_run_time=datetime.now(UTC),
    )


_BLACKLIST_CLEANUP_JOB_ID = "system:blacklist-cleanup"


def _run_blacklist_cleanup() -> None:
    """Remove expired JWT blacklist entries so the token_blacklist table does
    not grow without bound."""
    from app.core.auth import cleanup_expired_blacklist

    def work(db):
        removed = cleanup_expired_blacklist(db)
        return f"Blacklist-Cleanup: {removed} abgelaufene Eintraege entfernt" if removed else None

    _run_in_session("Blacklist-Cleanup", work)


def schedule_blacklist_cleanup(hours: int = 6) -> None:
    """Register a periodic system job for the blacklist cleanup (idempotent).
    Runs once immediately at start and then every `hours` hours."""
    _register_system_job(_run_blacklist_cleanup, _BLACKLIST_CLEANUP_JOB_ID, hours=hours)


_ENROLLMENT_TOKEN_CLEANUP_JOB_ID = "system:enrollment-token-cleanup"


def _run_enrollment_token_cleanup() -> None:
    """Remove spent/expired enrollment tokens so the enrollment_tokens table does
    not grow without bound (F6)."""
    from app.modules.enrollment.models import cleanup_finished_enrollment_tokens

    def work(db):
        removed = cleanup_finished_enrollment_tokens(db)
        return (
            f"Enrollment-Token-Cleanup: {removed} erledigte Eintraege entfernt" if removed else None
        )

    _run_in_session("Enrollment-Token-Cleanup", work)


def schedule_enrollment_token_cleanup(hours: int = 6) -> None:
    """Register a periodic system job for the enrollment-token cleanup (idempotent).
    Runs once immediately at start and then every `hours` hours."""
    _register_system_job(
        _run_enrollment_token_cleanup, _ENROLLMENT_TOKEN_CLEANUP_JOB_ID, hours=hours
    )


_CERTIFICATE_REGISTER_CLEANUP_JOB_ID = "system:certificate-register-cleanup"


def _run_certificate_register_cleanup() -> None:
    """Remove expired certificates and the device lines left without one so the
    certificate register does not grow without bound (R-0224)."""
    from app.modules.enrollment.models import cleanup_expired_certificates

    def work(db):
        certificates, lines = cleanup_expired_certificates(db)
        if not (certificates or lines):
            return None
        return (
            f"Zertifikats-Register-Cleanup: {certificates} abgelaufene Zertifikate, "
            f"{lines} leere Geraete-Linien entfernt"
        )

    _run_in_session("Zertifikats-Register-Cleanup", work)


def schedule_certificate_register_cleanup(hours: int = 6) -> None:
    """Register a periodic system job for the certificate-register cleanup
    (idempotent). Runs once immediately at start and then every `hours` hours."""
    _register_system_job(
        _run_certificate_register_cleanup, _CERTIFICATE_REGISTER_CLEANUP_JOB_ID, hours=hours
    )


_PROVISION_TOKEN_CLEANUP_JOB_ID = "system:provision-token-cleanup"


def _run_provision_token_cleanup() -> None:
    """Remove spent/expired provision tokens so the provision_tokens table does not
    grow without bound (24h single-use tokens)."""
    from app.modules.provisioning.models import cleanup_finished_provision_tokens

    def work(db):
        removed = cleanup_finished_provision_tokens(db)
        return (
            f"Provision-Token-Cleanup: {removed} erledigte Eintraege entfernt" if removed else None
        )

    _run_in_session("Provision-Token-Cleanup", work)


def schedule_provision_token_cleanup(hours: int = 6) -> None:
    """Register a periodic system job for the provision-token cleanup (idempotent).
    Runs once immediately at start and then every `hours` hours."""
    _register_system_job(_run_provision_token_cleanup, _PROVISION_TOKEN_CLEANUP_JOB_ID, hours=hours)


_AUDIT_CLEANUP_JOB_ID = "system:audit-cleanup"


def _run_audit_cleanup() -> None:
    """Prune audit_log rows older than AUDIT_RETENTION_DAYS so the append-only
    trail does not grow without bound (the only delete path for audit_log)."""
    from app.core.config import AUDIT_RETENTION_DAYS
    from app.modules.audit.service import cleanup_old_entries

    def work(db):
        removed = cleanup_old_entries(db, AUDIT_RETENTION_DAYS)
        return f"Audit-Cleanup: {removed} alte Eintraege entfernt" if removed else None

    _run_in_session("Audit-Cleanup", work)


def schedule_audit_cleanup(hours: int = 24) -> None:
    """Register a periodic system job for the audit-log retention cleanup
    (idempotent). Runs once immediately at start and then every `hours` hours."""
    _register_system_job(_run_audit_cleanup, _AUDIT_CLEANUP_JOB_ID, hours=hours)


_OUTBOX_DRAIN_JOB_ID = "system:notification-outbox-drain"


def _run_outbox_drain() -> None:
    """Deliver pending e-mail notifications (notification hub outbox), out of the
    request path, with retry/backoff handled per entry."""
    from app.modules.notifications.outbox import drain_outbox

    def work(db):
        sent, failed = drain_outbox(db)
        if sent or failed:
            return f"Notification-Outbox: {sent} gesendet, {failed} endgueltig fehlgeschlagen"
        return None

    _run_in_session("Notification-Outbox-Drain", work)


def schedule_outbox_drain(minutes: int = 1) -> None:
    """Register the periodic notification-outbox drain (idempotent). Runs once at
    start and then every `minutes` minutes for timely e-mail delivery."""
    _register_system_job(_run_outbox_drain, _OUTBOX_DRAIN_JOB_ID, minutes=minutes)


_ESCALATION_JOB_ID = "system:notification-escalation"


def _run_notification_escalation() -> None:
    """Escalate the unacknowledged critical incidents (R-1081)."""
    from app.modules.notifications.escalation import escalate_due

    def work(db):
        sent = escalate_due(db, datetime.now(UTC))
        return f"Notification escalation: {sent} sent" if sent else None

    _run_in_session("Notification escalation", work)


def schedule_notification_escalation(minutes: int = 1) -> None:
    """Register the periodic escalation of unacknowledged critical incidents
    (idempotent). Runs once at start and then every `minutes` minutes."""
    _register_system_job(_run_notification_escalation, _ESCALATION_JOB_ID, minutes=minutes)


_DIGEST_JOB_ID = "system:notification-digest"


def _run_notification_digest() -> None:
    """Send the due e-mail digests (R-1081)."""
    from app.modules.notifications.digest import send_digests

    def work(db):
        sent, failed = send_digests(db, datetime.now(UTC))
        if sent or failed:
            return f"Notification digest: {sent} sent, {failed} failed for good"
        return None

    _run_in_session("Notification digest", work)


def schedule_notification_digest(minutes: int = 5) -> None:
    """Register the periodic e-mail digest (idempotent). Runs once at start and then
    every `minutes` minutes; a digest is due at 08:00 in the person's zone."""
    _register_system_job(_run_notification_digest, _DIGEST_JOB_ID, minutes=minutes)


_NOTIFICATION_CLEANUP_JOB_ID = "system:notification-cleanup"


def _run_notification_cleanup() -> None:
    """Prune bell-feed rows older than NOTIFICATION_RETENTION_DAYS so the
    notification table does not grow without bound."""
    from app.core.config import NOTIFICATION_RETENTION_DAYS
    from app.modules.notifications.service import cleanup_old_notifications

    def work(db):
        removed = cleanup_old_notifications(db, NOTIFICATION_RETENTION_DAYS)
        return f"Notification-Cleanup: {removed} alte Eintraege entfernt" if removed else None

    _run_in_session("Notification-Cleanup", work)


def schedule_notification_cleanup(hours: int = 24) -> None:
    """Register the periodic bell-feed retention cleanup (idempotent). Runs once
    at start and then every `hours` hours."""
    _register_system_job(_run_notification_cleanup, _NOTIFICATION_CLEANUP_JOB_ID, hours=hours)


_FRPS_SUPERVISOR_WATCH_JOB_ID = "system:frps-supervisor-watch"


def _run_frps_supervisor_watch() -> None:
    """Turn new events of the frps supervisor (its status file) into bell notifications."""
    from app.modules.frp.supervisor_watch import notify_supervisor_events

    def work(db):
        written = notify_supervisor_events(db)
        return f"frps supervisor watch: {written} notifications written" if written else None

    _run_in_session("frps supervisor watch", work)


def schedule_frps_supervisor_watch(seconds: int = 15) -> None:
    """Register the periodic frps supervisor watch (idempotent). Runs once at
    start and then every `seconds` seconds."""
    _register_system_job(_run_frps_supervisor_watch, _FRPS_SUPERVISOR_WATCH_JOB_ID, seconds=seconds)


_CERTIFICATE_EXPIRY_WATCH_JOB_ID = "system:certificate-expiry-watch"


def _run_certificate_expiry_watch() -> None:
    """Notify the admins of certificates that entered the yellow or red level."""
    from app.modules.enrollment.expiry import notify_expiring

    def work(db):
        sent = notify_expiring(db)
        return f"certificate expiry watch: {sent} notices sent" if sent else None

    _run_in_session("certificate expiry watch", work)


def schedule_certificate_expiry_watch(hours: int = 24) -> None:
    """Register the daily certificate expiry watch (idempotent). Runs once at start
    and then every `hours` hours."""
    _register_system_job(
        _run_certificate_expiry_watch, _CERTIFICATE_EXPIRY_WATCH_JOB_ID, hours=hours
    )


_MONITORING_CLEANUP_JOB_ID = "system:monitoring-cleanup"


def _run_monitoring_cleanup() -> None:
    """Ask the monitoring service again to drop what it holds for deleted servers."""
    from app.modules.servers.monitoring_cleanup import repeat_cleanups

    def work(db):
        agreed = repeat_cleanups(db)
        return f"monitoring cleanup: {agreed} deleted servers done" if agreed else None

    _run_in_session("monitoring cleanup of deleted servers", work)


def schedule_monitoring_cleanup(minutes: int = 5) -> None:
    """Register the periodic monitoring cleanup of deleted servers (idempotent). Runs
    once at start and then every `minutes` minutes."""
    _register_system_job(_run_monitoring_cleanup, _MONITORING_CLEANUP_JOB_ID, minutes=minutes)
