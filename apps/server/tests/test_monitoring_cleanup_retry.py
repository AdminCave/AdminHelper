# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The scheduler repeats the monitoring cleanup of a deleted server until the monitoring
service has agreed once (R-2511)."""

from __future__ import annotations

import datetime

import httpx
import pytest

from app.modules.audit.models import AuditLog
from app.modules.hooks import scheduler as sched
from app.modules.servers import monitoring_cleanup
from app.modules.servers.models import Server

NOW = datetime.datetime(2026, 12, 20, 12, 0, tzinfo=datetime.UTC)
DAY = datetime.timedelta(days=1)


@pytest.fixture()
def asked(monkeypatch):
    """The paths asked for; `answers` holds the status or the exception per path."""
    monkeypatch.setattr(monitoring_cleanup, "_done", set())
    calls: list[str] = []
    answers: dict[str, object] = {}

    def request(method, path, *, timeout):
        assert method == "DELETE"
        calls.append(path)
        answer = answers.get(path, 204)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)

    monkeypatch.setattr(monitoring_cleanup, "monitoring_request", request)
    return calls, answers


def _deleted(db, server_id, at, action="server.deleted"):
    db.add(
        AuditLog(
            timestamp=at,
            actor_type="user",
            action=action,
            object_type="server",
            object_id=server_id,
            status="success",
        )
    )
    db.commit()


def test_a_cleanup_is_repeated_until_the_service_agrees(db_session, asked):
    calls, answers = asked
    _deleted(db_session, "srv-1", NOW - DAY)
    path = "/servers/srv-1/cleanup"

    answers[path] = httpx.ConnectError("down")
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 0
    answers[path] = 503
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 0
    answers[path] = 204
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 1
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 0

    assert calls == [path] * 3


def test_only_recent_deletions_of_servers_that_are_gone_are_asked_for(db_session, asked):
    calls, _ = asked
    db_session.add(Server(id="srv-back", name="web-01", hostname="web-01.example"))
    _deleted(db_session, "srv-back", NOW - DAY)
    _deleted(db_session, "srv-old", NOW - 8 * DAY)
    _deleted(db_session, "srv-changed", NOW - DAY, action="server.updated")
    _deleted(db_session, "srv-gone", NOW - 6 * DAY)
    _deleted(db_session, "srv-gone", NOW - DAY)

    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 1

    assert calls == ["/servers/srv-gone/cleanup"]


@pytest.mark.parametrize("refusal", [500, httpx.ReadTimeout("slow")], ids=["500", "timeout"])
def test_an_unreachable_service_is_asked_once_per_run_a_refusal_stops_nothing(
    db_session, asked, refusal
):
    calls, answers = asked
    _deleted(db_session, "srv-a", NOW - DAY)
    _deleted(db_session, "srv-b", NOW - DAY)

    answers["/servers/srv-a/cleanup"] = httpx.ConnectTimeout("down")
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 0
    assert calls == ["/servers/srv-a/cleanup"]

    answers["/servers/srv-a/cleanup"] = refusal
    assert monitoring_cleanup.repeat_cleanups(db_session, NOW) == 1
    assert calls[1:] == ["/servers/srv-a/cleanup", "/servers/srv-b/cleanup"]


def test_the_scheduler_runs_it_every_five_minutes(monkeypatch):
    jobs = []
    monkeypatch.setattr(sched.scheduler, "add_job", lambda runner, **kw: jobs.append((runner, kw)))

    sched.schedule_monitoring_cleanup()

    ((runner, kw),) = jobs
    assert runner is sched._run_monitoring_cleanup
    assert kw["trigger"].interval == datetime.timedelta(minutes=5)
