# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Multi-worker scheduler decoupling: the web workers no longer register jobs;
the dedicated scheduler process reconciles scheduled hooks from the DB. These
tests pin the reconcile (add / drop / leave-system-jobs / ignore-non-schedule)."""

import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.hooks.models import Hook
from app.modules.hooks.scheduler import (
    _unreadable_warned,
    reconcile_scheduled_hooks,
    schedule_audit_cleanup,
    scheduler,
)


def _sched_hook(db, hid, interval="5m", enabled=True):
    h = Hook(
        id=hid,
        name=f"hook-{hid}",
        hook_type="schedule",
        script="x = 1",
        enabled=enabled,
        schedule_interval=interval,
    )
    db.add(h)
    db.commit()
    db.refresh(h)
    return h


@pytest.fixture(autouse=True)
def _clean_scheduler():
    # A non-started BackgroundScheduler keeps add_job() entries in a pending list,
    # not the jobstore — get_job() would not see them. Start paused so the
    # jobstore is live (add/get/remove work) but nothing actually fires.
    started = not scheduler.running
    if started:
        scheduler.start(paused=True)
    scheduler.remove_all_jobs()
    # The warn-once memory is the process's: a second run of a test would find it filled.
    _unreadable_warned.clear()
    yield
    scheduler.remove_all_jobs()
    _unreadable_warned.clear()
    # The scheduler is the process's: one left running would be found by every later test.
    # One that ran before this test belongs to whoever started it.
    if started:
        scheduler.shutdown(wait=False)


class TestReconcile:
    def test_registers_active_scheduled_hook(self, db_session):
        _sched_hook(db_session, "h1", "5m")
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("h1") is not None

    def test_drops_disabled_hook(self, db_session):
        h = _sched_hook(db_session, "h1", "5m")
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("h1") is not None
        h.enabled = False
        db_session.commit()
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("h1") is None

    def test_drops_deleted_hook(self, db_session):
        _sched_hook(db_session, "h1", "5m")
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("h1") is not None
        db_session.query(Hook).filter(Hook.id == "h1").delete()
        db_session.commit()
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("h1") is None

    def test_leaves_system_jobs_untouched(self, db_session):
        schedule_audit_cleanup()
        assert scheduler.get_job("system:audit-cleanup") is not None
        # reconcile with no scheduled hooks must not drop the system job.
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("system:audit-cleanup") is not None

    def test_ignores_non_schedule_hooks(self, db_session):
        db_session.add(
            Hook(
                id="e1",
                name="evt",
                hook_type="event",
                script="x = 1",
                enabled=True,
                event_triggers='["user.created"]',
            )
        )
        db_session.commit()
        reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("e1") is None

    def test_warns_once_about_an_interval_it_cannot_read(self, db_session, caplog):
        # R-0235: a hook stored before the routes validated its cron gets no job.
        # It used to be skipped without a word on every reconcile; now the scheduler
        # says so once, and the valid hook next to it is registered as before.
        _sched_hook(db_session, "r0235-bad", "a b c d e")
        _sched_hook(db_session, "r0235-good", "5m")
        with caplog.at_level(logging.WARNING, logger="app.modules.hooks.scheduler"):
            reconcile_scheduled_hooks(db_session)
            reconcile_scheduled_hooks(db_session)
        assert scheduler.get_job("r0235-bad") is None
        assert scheduler.get_job("r0235-good") is not None
        warned = [r for r in caplog.records if "r0235-bad" in r.getMessage()]
        assert len(warned) == 1, [r.getMessage() for r in caplog.records]
        assert "a b c d e" in warned[0].getMessage()


class TestReconcileKeepsTheNextRun:
    # R-0617: a new IntervalTrigger starts at now + interval. The reconcile runs every
    # 30 s and replaced every job, so an interval hook's next run moved out each time
    # and never came.
    def test_an_unchanged_interval_job_keeps_its_next_run(self, db_session):
        _sched_hook(db_session, "h1", "5m")
        reconcile_scheduled_hooks(db_session)
        due = (datetime.now(UTC) + timedelta(minutes=2)).replace(microsecond=0)
        scheduler.modify_job("h1", next_run_time=due)

        reconcile_scheduled_hooks(db_session)

        assert scheduler.get_job("h1").next_run_time == due
        db_session.expire_all()
        assert db_session.get(Hook, "h1").next_run == due.replace(tzinfo=None)

    def test_a_changed_interval_replaces_the_job(self, db_session):
        h = _sched_hook(db_session, "h1", "5m")
        reconcile_scheduled_hooks(db_session)
        h.schedule_interval = "1h"
        db_session.commit()

        reconcile_scheduled_hooks(db_session)

        assert scheduler.get_job("h1").trigger.interval == timedelta(hours=1)

    def test_an_unchanged_cron_job_keeps_its_next_run(self, db_session):
        _sched_hook(db_session, "h1", "0 9 * * 1")
        reconcile_scheduled_hooks(db_session)
        first = scheduler.get_job("h1").next_run_time

        reconcile_scheduled_hooks(db_session)

        assert scheduler.get_job("h1").next_run_time == first


class TestReconcileAfterARestart:
    # R-1994: after a restart every job is new; an interval job started at now + interval
    # and ignored hooks.last_run, so each restart put the next run off by an interval.
    def _ran(self, db, minutes_ago, interval="1h"):
        h = _sched_hook(db, "h1", interval)
        h.last_run = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).replace(
            tzinfo=None, microsecond=0
        )
        db.commit()
        return h.last_run.replace(tzinfo=UTC)

    def test_an_interval_hook_runs_one_interval_after_its_last_run(self, db_session):
        last_run = self._ran(db_session, 10)

        reconcile_scheduled_hooks(db_session)

        assert scheduler.get_job("h1").next_run_time == last_run + timedelta(hours=1)

    def test_an_overdue_interval_hook_runs_soon(self, db_session):
        self._ran(db_session, 120)
        before = datetime.now(UTC)

        reconcile_scheduled_hooks(db_session)

        next_run = scheduler.get_job("h1").next_run_time
        assert before < next_run < before + timedelta(minutes=1)

    def test_a_hook_that_never_ran_waits_one_interval(self, db_session):
        _sched_hook(db_session, "h1", "1h")
        before = datetime.now(UTC)

        reconcile_scheduled_hooks(db_session)

        next_run = scheduler.get_job("h1").next_run_time
        assert next_run >= before + timedelta(hours=1)

    def test_the_trigger_still_matches_on_the_next_reconcile(self, db_session):
        self._ran(db_session, 10)
        reconcile_scheduled_hooks(db_session)
        due = (datetime.now(UTC) + timedelta(minutes=2)).replace(microsecond=0)
        scheduler.modify_job("h1", next_run_time=due)

        reconcile_scheduled_hooks(db_session)

        assert scheduler.get_job("h1").next_run_time == due
