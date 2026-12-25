# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Hooks module: admin-only authz, type-specific create validation, and — the
part that previously had no test — the event dispatch actually selecting the
right hooks. Hooks run user-supplied scripts, so "does server.created fire the
matching hook (and only that one)?" is worth pinning down."""

import json
import logging
from datetime import UTC

import pytest

from app.core import config

WEBHOOK = {"name": "wh", "hook_type": "webhook", "script": "-- noop"}


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class TestHookTimestamps:
    def test_timestamps_are_rfc3339_utc(self, test_client, db_session, admin_user):
        # format: date-time promises an offset (R-0064): the API writes UTC with Z.
        from datetime import datetime

        from app.modules.hooks.models import Hook

        h = _login(test_client, "admin", "adminpass")
        r = test_client.post("/api/hooks", json={**WEBHOOK, "name": "wh-tz"}, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["created_at"].endswith("Z"), r.text
        hook = db_session.get(Hook, r.json()["id"])
        hook.last_run = datetime(2026, 10, 5, 12, 0, 0)
        hook.next_run = datetime(2026, 10, 5, 13, 0, 0)
        db_session.commit()
        got = test_client.get(f"/api/hooks/{hook.id}", headers=h).json()
        assert got["last_run"] == "2026-10-05T12:00:00Z"
        assert got["next_run"] == "2026-10-05T13:00:00Z"
        listed = test_client.get("/api/hooks", headers=h).json()
        assert all(x["created_at"].endswith("Z") for x in listed)

    def test_manual_run_context_has_last_run_with_z(self, test_client, db_session, admin_user):
        # The script context carries last_run in UTC with Z (R-0064), like triggered_at.
        from datetime import datetime

        from app.modules.hooks.models import Hook

        h = _login(test_client, "admin", "adminpass")
        script = "result = {'last_run': last_run}"
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-ctx", "script": script}, headers=h
        )
        assert r.status_code == 201, r.text
        db_session.get(Hook, r.json()["id"]).last_run = datetime(2026, 10, 5, 12, 0, 0)
        db_session.commit()
        run = test_client.post(f"/api/hooks/{r.json()['id']}/run", headers=h)
        assert run.status_code == 200, run.text
        assert run.json()["result"] == {"last_run": "2026-10-05T12:00:00Z"}, run.text

    def test_manual_run_context_has_triggered_at_with_z(self, test_client, db_session, admin_user):
        # One form per context (R-0064, Kevin 2026-10-06): triggered_at is UTC with Z too.
        h = _login(test_client, "admin", "adminpass")
        script = "result = {'triggered_at': triggered_at}"
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-trig", "script": script}, headers=h
        )
        assert r.status_code == 201, r.text
        run = test_client.post(f"/api/hooks/{r.json()['id']}/run", headers=h)
        assert run.status_code == 200, run.text
        assert run.json()["result"]["triggered_at"].endswith("Z"), run.text

    def test_scheduled_run_context_has_last_run_with_z(self, db_session, monkeypatch):
        from datetime import datetime

        from sqlalchemy.orm import sessionmaker

        from app.core import database
        from app.modules.hooks import script_runner
        from app.modules.hooks.models import Hook
        from app.modules.hooks.scheduler import _execute_scheduled_hook

        db_session.add(
            Hook(
                id="sched-tz",
                name="sched-tz",
                hook_type="schedule",
                script="pass",
                enabled=True,
                schedule_interval="1h",
                last_run=datetime(2026, 10, 5, 12, 0, 0),
            )
        )
        db_session.flush()
        seen: list[dict] = []

        def run(**kw):
            seen.append(kw["context"])
            return {"success": True, "result": {}, "logs": []}

        monkeypatch.setattr(script_runner, "run_hook_script", run)
        # _execute_scheduled_hook opens its own SessionLocal; bind it to the test connection.
        monkeypatch.setattr(
            database, "SessionLocal", sessionmaker(bind=db_session.connection(), autoflush=False)
        )

        _execute_scheduled_hook("sched-tz")

        assert [c["last_run"] for c in seen] == ["2026-10-05T12:00:00Z"]
        assert seen[0]["triggered_at"].endswith("Z"), seen


class TestHooksAuthz:
    def test_nonadmin_cannot_list(self, test_client, db_session, normal_user):
        h = _login(test_client, "viewer", "viewerpass")
        assert test_client.get("/api/hooks", headers=h).status_code == 403

    def test_nonadmin_cannot_create(self, test_client, db_session, normal_user):
        h = _login(test_client, "viewer", "viewerpass")
        assert test_client.post("/api/hooks", json=WEBHOOK, headers=h).status_code == 403

    def test_unauthenticated_cannot_list(self, test_client, db_session):
        assert test_client.get("/api/hooks").status_code == 401


class TestHookCreateValidation:
    def test_webhook_created_with_token(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post("/api/hooks", json=WEBHOOK, headers=h)
        assert r.status_code == 201, r.text
        assert r.json().get("token")  # the one-time webhook token is returned
        # The trigger URL points at the enrollment plane (R-1687).
        assert r.json()["trigger_port"] == 8444

    def test_the_token_answers_name_a_changed_enrollment_port(
        self, test_client, db_session, admin_user, monkeypatch
    ):
        monkeypatch.setattr(config, "ENROLL_PORT", 9444)
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post("/api/hooks", json=WEBHOOK, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["trigger_port"] == 9444
        rotated = test_client.post(f"/api/hooks/{r.json()['id']}/rotate", headers=h)
        assert rotated.status_code == 200, rotated.text
        assert rotated.json()["trigger_port"] == 9444
        assert rotated.json()["token"] != r.json()["token"]

    def test_hooks_without_a_token_name_no_trigger_port(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        event = {
            "name": "e",
            "hook_type": "event",
            "script": "x",
            "event_triggers": ["connection.created"],
        }
        r = test_client.post("/api/hooks", json=event, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["token"] is None and r.json()["trigger_port"] is None

    @pytest.mark.parametrize(
        "payload",
        [
            {"name": "e", "hook_type": "event", "script": "x"},  # event_triggers missing
            {"name": "e", "hook_type": "event", "script": "x", "event_triggers": ["bogus.event"]},
            {"name": "s", "hook_type": "schedule", "script": "x"},  # interval missing
            {"name": "s", "hook_type": "schedule", "script": "x", "schedule_interval": "nope"},
            {"name": "u", "hook_type": "frobnicate", "script": "x"},  # unknown type
        ],
    )
    def test_invalid_create_rejected_422(self, test_client, db_session, admin_user, payload):
        h = _login(test_client, "admin", "adminpass")
        assert test_client.post("/api/hooks", json=payload, headers=h).status_code == 422

    @pytest.mark.parametrize(
        ("payload", "field", "msg"),
        [
            (
                {"name": "e", "hook_type": "event", "script": "x"},
                "event_triggers",
                "event_triggers erforderlich",
            ),
            (
                {"name": "e", "hook_type": "event", "script": "x", "event_triggers": ["bogus"]},
                "event_triggers",
                "Unbekanntes Event: 'bogus'",
            ),
            (
                {"name": "s", "hook_type": "schedule", "script": "x"},
                "schedule_interval",
                "schedule_interval erforderlich",
            ),
            (
                {"name": "s", "hook_type": "schedule", "script": "x", "schedule_interval": "nope"},
                "schedule_interval",
                "Ungültiges Intervall",
            ),
        ],
    )
    def test_invalid_create_answers_in_the_promised_format(
        self, test_client, db_session, admin_user, payload, field, msg
    ):
        # The OpenAPI promises HTTPValidationError for a 422 (R-0207): detail is a
        # list of {loc, msg, type}, not a string.
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post("/api/hooks", json=payload, headers=h)
        assert r.status_code == 422, r.text
        detail = r.json()["detail"]
        assert isinstance(detail, list) and len(detail) == 1, r.text
        assert detail[0]["loc"] == ["body", field], r.text
        assert detail[0]["type"] == "value_error", r.text
        assert detail[0]["msg"].startswith(msg), r.text

    @pytest.mark.parametrize(
        ("change", "field", "msg"),
        [
            ({"event_triggers": ["bogus"]}, "event_triggers", "Unbekanntes Event: 'bogus'"),
            ({"schedule_interval": "nope"}, "schedule_interval", "Ungültiges Intervall"),
        ],
    )
    def test_invalid_update_answers_in_the_promised_format(
        self, test_client, db_session, admin_user, change, field, msg
    ):
        h = _login(test_client, "admin", "adminpass")
        created = test_client.post("/api/hooks", json={**WEBHOOK, "name": "wh-upd"}, headers=h)
        assert created.status_code == 201, created.text
        r = test_client.put(f"/api/hooks/{created.json()['id']}", json=change, headers=h)
        assert r.status_code == 422, r.text
        detail = r.json()["detail"]
        assert isinstance(detail, list) and len(detail) == 1, r.text
        assert detail[0]["loc"] == ["body", field], r.text
        assert detail[0]["msg"].startswith(msg), r.text

    @pytest.mark.parametrize("interval", ["a b c d e", "61 * * * *", "0 9 * * 8"])
    def test_a_cron_the_scheduler_cannot_read_is_422(
        self, test_client, db_session, admin_user, interval
    ):
        # R-0235: five fields are not yet a cron expression. The scheduler would reject
        # it and skip the hook on every reconcile, so the routes reject it up front.
        h = _login(test_client, "admin", "adminpass")
        payload = {
            "name": "s",
            "hook_type": "schedule",
            "script": "x",
            "schedule_interval": interval,
        }
        r = test_client.post("/api/hooks", json=payload, headers=h)
        assert r.status_code == 422, r.text
        assert r.json()["detail"][0]["loc"] == ["body", "schedule_interval"], r.text

        created = test_client.post("/api/hooks", json={**WEBHOOK, "name": "wh-cron"}, headers=h)
        assert created.status_code == 201, created.text
        r = test_client.put(
            f"/api/hooks/{created.json()['id']}", json={"schedule_interval": interval}, headers=h
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"][0]["loc"] == ["body", "schedule_interval"], r.text

    def test_a_valid_cron_is_accepted(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        payload = {
            "name": "s",
            "hook_type": "schedule",
            "script": "x",
            "schedule_interval": "*/5 * * * *",
        }
        r = test_client.post("/api/hooks", json=payload, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["schedule_interval"] == "*/5 * * * *"

    def test_weekday_7_is_sunday_and_accepted(self, test_client, db_session, admin_user):
        # R-0249: standard cron counts 7 as Sunday; APScheduler 3.x alone rejected it.
        # The routes store the expression as written, the scheduler reads it.
        h = _login(test_client, "admin", "adminpass")
        payload = {
            "name": "s",
            "hook_type": "schedule",
            "script": "x",
            "schedule_interval": "0 0 * * 7",
        }
        r = test_client.post("/api/hooks", json=payload, headers=h)
        assert r.status_code == 201, r.text
        assert r.json()["schedule_interval"] == "0 0 * * 7"

    def test_valid_event_hook_created_201(self, test_client, db_session, admin_user):
        # The schedule happy path is test_a_valid_cron_is_accepted above: since the
        # scheduler process reconciles hooks, creating one needs no running APScheduler.
        h = _login(test_client, "admin", "adminpass")
        payload = {
            "name": "e",
            "hook_type": "event",
            "script": "x",
            "event_triggers": ["server.created"],
        }
        assert test_client.post("/api/hooks", json=payload, headers=h).status_code == 201


class TestEventDispatch:
    def test_runs_only_matching_enabled_event_hooks(self, db_session, monkeypatch):
        from sqlalchemy.orm import sessionmaker

        from app.core import database
        from app.core.events import _run_event
        from app.modules.hooks import script_runner
        from app.modules.hooks.models import Hook

        def hook(name, triggers, enabled=True):
            return Hook(
                id=name,
                name=name,
                hook_type="event",
                script=f"-- {name}",
                enabled=enabled,
                event_triggers=json.dumps(triggers),
            )

        db_session.add_all(
            [
                hook("match-enabled", ["server.created"]),
                hook("match-disabled", ["server.created"], enabled=False),
                hook("other-event", ["user.created"]),
            ]
        )
        db_session.flush()

        ran: list[str] = []

        def run(**kw):
            ran.append(kw["script"])
            return {"success": True, "result": {}, "logs": []}

        monkeypatch.setattr(script_runner, "run_hook_script", run)
        # _run_event opens its own SessionLocal; bind a fresh one to the test
        # connection so it sees the (uncommitted) hooks created above.
        monkeypatch.setattr(
            database, "SessionLocal", sessionmaker(bind=db_session.connection(), autoflush=False)
        )

        _run_event("server.created", {"id": "s1"})

        assert ran == ["-- match-enabled"]


_OK_RUN = {"success": True, "result": {}, "logs": []}
_TIMEOUT_RUN = {"success": False, "result": {}, "logs": [], "error": "Timeout nach 30s"}


class TestFailedRunsAreLogged:
    """R-0558: run_hook_script reports a failed run in its result instead of raising, so the
    event dispatch and the scheduler log it themselves: one WARNING with the hook's name, for
    an event hook the event, and the error text."""

    @staticmethod
    def _stand_in(db_session, monkeypatch, outcome):
        from sqlalchemy.orm import sessionmaker

        from app.core import database
        from app.modules.hooks import script_runner

        monkeypatch.setattr(script_runner, "run_hook_script", lambda **kw: outcome)
        # Both open their own SessionLocal; bind it to the test connection.
        monkeypatch.setattr(
            database, "SessionLocal", sessionmaker(bind=db_session.connection(), autoflush=False)
        )

    def _event_warnings(self, db_session, monkeypatch, caplog, outcome):
        from app.core.events import _run_event
        from app.modules.hooks.models import Hook

        db_session.add(
            Hook(
                id="ev-probe",
                name="ev-probe",
                hook_type="event",
                script="pass",
                enabled=True,
                event_triggers=json.dumps(["server.created"]),
            )
        )
        db_session.flush()
        self._stand_in(db_session, monkeypatch, outcome)
        with caplog.at_level(logging.WARNING, logger="app.core.events"):
            _run_event("server.created", {"id": "s1"})
        return [r for r in caplog.records if r.levelno >= logging.WARNING]

    def _schedule_warnings(self, db_session, monkeypatch, caplog, outcome):
        from app.modules.hooks.models import Hook
        from app.modules.hooks.scheduler import _execute_scheduled_hook

        db_session.add(
            Hook(
                id="sched-probe",
                name="sched-probe",
                hook_type="schedule",
                script="pass",
                enabled=True,
                schedule_interval="1h",
            )
        )
        db_session.flush()
        self._stand_in(db_session, monkeypatch, outcome)
        with caplog.at_level(logging.WARNING, logger="app.modules.hooks.scheduler"):
            _execute_scheduled_hook("sched-probe")
        return [r for r in caplog.records if r.levelno >= logging.WARNING]

    def test_failed_event_hook_logs_one_warning(self, db_session, monkeypatch, caplog):
        records = self._event_warnings(db_session, monkeypatch, caplog, _TIMEOUT_RUN)
        assert len(records) == 1, records
        assert (records[0].name, records[0].levelno) == ("app.core.events", logging.WARNING)
        message = records[0].getMessage()
        assert "ev-probe" in message, message
        assert "server.created" in message, message
        assert "Timeout nach 30s" in message, message

    def test_failed_scheduled_hook_logs_one_warning(self, db_session, monkeypatch, caplog):
        records = self._schedule_warnings(db_session, monkeypatch, caplog, _TIMEOUT_RUN)
        assert len(records) == 1, records
        assert (records[0].name, records[0].levelno) == (
            "app.modules.hooks.scheduler",
            logging.WARNING,
        )
        message = records[0].getMessage()
        assert "sched-probe" in message, message
        assert "Timeout nach 30s" in message, message

    def test_successful_event_hook_logs_nothing(self, db_session, monkeypatch, caplog):
        assert self._event_warnings(db_session, monkeypatch, caplog, _OK_RUN) == []

    def test_successful_scheduled_hook_logs_nothing(self, db_session, monkeypatch, caplog):
        assert self._schedule_warnings(db_session, monkeypatch, caplog, _OK_RUN) == []

    @pytest.mark.parametrize(
        ("result", "expected"),
        [
            (_OK_RUN, None),
            (_TIMEOUT_RUN, "Timeout nach 30s"),
            ({"success": False, "result": {}, "logs": [], "error": ""}, "unknown error"),
            ({"success": False, "result": {}, "logs": []}, "unknown error"),
            ({"success": False, "result": {}, "logs": [], "error": "e" * 1000}, "e" * 1000),
        ],
        ids=["success", "error", "empty-error", "no-error", "error-at-the-limit"],
    )
    def test_failed_run_error(self, result, expected):
        from app.modules.hooks.script_runner import failed_run_error

        assert failed_run_error(result) == expected

    def test_long_error_keeps_its_end_on_one_line(self, db_session, monkeypatch, caplog):
        from app.modules.hooks.script_runner import failed_run_error

        tail = "\nTraceback (most recent call last):\nValueError: boom"
        error = "x" * (5000 - len(tail)) + tail
        assert len(error) == 5000
        failed = {"success": False, "result": {}, "logs": [], "error": error}

        logged = failed_run_error(failed)
        assert len(logged) == 1001
        assert logged == "…" + error[-1000:]

        records = self._event_warnings(db_session, monkeypatch, caplog, failed)
        assert len(records) == 1, records
        message = records[0].getMessage()
        assert "\n" not in message, message
        assert "ValueError: boom" in message, message
        assert "x" * 1000 not in message, message


def test_valid_intervals_matches_scheduler_map():
    """2.50: the 422 interval error lists VALID_INTERVALS while the validator
    accepts anything in INTERVAL_MAP — they must be the same set, else the message
    hides a valid interval ("1m" had drifted out of VALID_INTERVALS)."""
    from app.modules.hooks.scheduler import INTERVAL_MAP
    from app.modules.hooks.schemas import VALID_INTERVALS

    assert "1m" in VALID_INTERVALS
    assert set(VALID_INTERVALS) == set(INTERVAL_MAP)


def test_webhook_context_headers_are_safe_listed(test_client, db_session, admin_user):
    # 3.36: the privileged webhook script context must not receive client-controlled
    # credentials/spoofable headers (Authorization/Cookie/X-Forwarded-*) — only a
    # safe allow-list. Otherwise a naive hook could forward them to a payload-chosen URL.
    h = _login(test_client, "admin", "adminpass")
    hook = {
        "name": "wh-hdr",
        "hook_type": "webhook",
        "script": "import json\nlog(json.dumps(headers))",
    }
    r = test_client.post("/api/hooks", json=hook, headers=h)
    assert r.status_code == 201, r.text
    token = r.json()["token"]

    trig = test_client.post(
        f"/api/hooks/trigger/{token}",
        json={"x": 1},
        headers={
            "Authorization": "Bearer super-secret",
            "Cookie": "session=leak-me",
            "X-Forwarded-For": "10.9.9.9",
            "Content-Type": "application/json",
            "X-Hook-Source": "pytest",
        },
    )
    assert trig.status_code == 200, trig.text
    logged = " ".join(trig.json()["logs"]).lower()
    # dangerous / spoofable headers are stripped
    assert "super-secret" not in logged
    assert "leak-me" not in logged
    assert "authorization" not in logged
    assert "cookie" not in logged
    assert "x-forwarded-for" not in logged
    # the safe custom header still reaches the script
    assert "x-hook-source" in logged


def test_webhook_trigger_via_header_token(test_client, db_session, admin_user):
    # 3.101: the token can be passed via the X-Hook-Token header instead of the URL path
    # (a path token leaks into access logs). Both variants work; a missing header 401s,
    # a wrong token 404s like the path variant.
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/hooks", json={**WEBHOOK, "name": "wh-hdr-tok"}, headers=h)
    assert r.status_code == 201, r.text
    token = r.json()["token"]

    ok = test_client.post("/api/hooks/trigger", json={"x": 1}, headers={"X-Hook-Token": token})
    assert ok.status_code == 200, ok.text

    missing = test_client.post("/api/hooks/trigger", json={})
    assert missing.status_code == 401

    wrong = test_client.post("/api/hooks/trigger", json={}, headers={"X-Hook-Token": "nope"})
    assert wrong.status_code == 404


def test_trigger_routes_declare_their_error_codes():
    # R-0838: the OpenAPI document lists the errors the trigger routes raise.
    from app.main import app

    paths = app.openapi()["paths"]
    header = paths["/api/hooks/trigger"]["post"]["responses"]
    by_token = paths["/api/hooks/trigger/{token}"]["post"]["responses"]
    assert {"401", "403", "404", "429"} <= set(header)
    assert {"403", "404", "429"} <= set(by_token)
    assert "401" not in by_token


class TestFailedRunsRingTheBell:
    """R-1694: a failed scheduled or event hook (the full hook semaphore included) leaves one
    warning in the bell of every admin, at most one per hook within twelve hours."""

    @staticmethod
    def _bind(db_session, monkeypatch):
        from sqlalchemy.orm import sessionmaker

        from app.core import database

        monkeypatch.setattr(
            database, "SessionLocal", sessionmaker(bind=db_session.connection(), autoflush=False)
        )

    @staticmethod
    def _add(db_session, hook_type):
        from app.modules.hooks.models import Hook

        db_session.add(
            Hook(
                id=f"{hook_type}-bell",
                name=f"{hook_type}-bell",
                hook_type=hook_type,
                script="pass",
                enabled=True,
                schedule_interval="1h" if hook_type == "schedule" else None,
                event_triggers=json.dumps(["server.created"]) if hook_type == "event" else None,
            )
        )
        db_session.flush()

    @staticmethod
    def _notices(db_session):
        from app.modules.notifications.models import Notification

        return (
            db_session.query(Notification)
            .filter(Notification.source_type == "hook")
            .order_by(Notification.id)
            .all()
        )

    @staticmethod
    def _run(hook_type):
        if hook_type == "schedule":
            from app.modules.hooks.scheduler import _execute_scheduled_hook

            _execute_scheduled_hook("schedule-bell")
        else:
            from app.core.events import _run_event

            _run_event("server.created", {"id": "s1"})

    @pytest.mark.parametrize("hook_type", ["schedule", "event"])
    def test_failed_run_rings_once_per_window(
        self, db_session, admin_user, normal_user, monkeypatch, hook_type
    ):
        from app.modules.hooks import script_runner

        self._add(db_session, hook_type)
        self._bind(db_session, monkeypatch)
        monkeypatch.setattr(script_runner, "run_hook_script", lambda **kw: _TIMEOUT_RUN)

        self._run(hook_type)
        self._run(hook_type)

        rows = self._notices(db_session)
        assert [(r.user_id, r.event_type, r.category, r.severity, r.source_id) for r in rows] == [
            (admin_user.id, "lifecycle.hook.failed", "hooks", "warning", f"{hook_type}-bell")
        ]
        assert f"{hook_type}-bell" in rows[0].title
        assert "Timeout nach 30s" in (rows[0].body or "")

    def test_rings_again_after_the_window(self, db_session, admin_user, monkeypatch):
        from datetime import datetime, timedelta

        from app.modules.hooks import script_runner

        self._add(db_session, "schedule")
        self._bind(db_session, monkeypatch)
        monkeypatch.setattr(script_runner, "run_hook_script", lambda **kw: _TIMEOUT_RUN)

        self._run("schedule")
        first = self._notices(db_session)
        assert len(first) == 1
        first[0].notified_at = datetime.now(UTC) - timedelta(hours=13)
        db_session.flush()
        self._run("schedule")

        assert len(self._notices(db_session)) == 2

    def test_successful_run_rings_nothing(self, db_session, admin_user, monkeypatch):
        from app.modules.hooks import script_runner

        self._add(db_session, "schedule")
        self._bind(db_session, monkeypatch)
        monkeypatch.setattr(script_runner, "run_hook_script", lambda **kw: _OK_RUN)

        self._run("schedule")

        assert self._notices(db_session) == []

    def test_full_hook_semaphore_rings_the_bell(self, db_session, admin_user, monkeypatch):
        import threading

        from app.modules.hooks import script_runner

        self._add(db_session, "schedule")
        self._bind(db_session, monkeypatch)
        monkeypatch.setattr(script_runner, "_hook_semaphore", threading.Semaphore(0))

        self._run("schedule")

        rows = self._notices(db_session)
        assert [r.user_id for r in rows] == [admin_user.id]
        assert "Hook-Limit" in (rows[0].body or "")

    @pytest.mark.parametrize("hook_type", ["schedule", "event"])
    def test_raising_run_rings_the_bell(self, db_session, admin_user, monkeypatch, hook_type):
        from app.modules.hooks import script_runner

        def boom(**kw):
            raise RuntimeError("runner broke")

        self._add(db_session, hook_type)
        self._bind(db_session, monkeypatch)
        monkeypatch.setattr(script_runner, "run_hook_script", boom)

        self._run(hook_type)

        rows = self._notices(db_session)
        assert [r.user_id for r in rows] == [admin_user.id]
        # The type only: the message of an exception can carry internal details (R-1764).
        assert "RuntimeError" in (rows[0].body or "")
        assert "runner broke" not in (rows[0].body or "")

    def test_the_bell_text_of_a_raised_run_names_the_type_and_no_service(self):
        """Schedule and server.startup hooks log in the scheduler service, event hooks in the
        web service: the text must not name either."""
        from app.modules.hooks.script_runner import raised_run_error

        text = raised_run_error(RuntimeError("secret path /etc/x"))
        assert text == "RuntimeError (details in the log)"

    def test_a_failed_notice_does_not_raise_after_the_rollback(self, caplog):
        """The rollback expires the hook: reading its name afterwards would load it again,
        and with the database gone that raises out of a function that must never raise
        (in _run_event it would skip the event's remaining hooks)."""
        from app.modules.hooks.script_runner import notify_hook_failure

        class _Expiring:
            id = "h-1"
            expired = False

            @property
            def name(self):
                if self.expired:
                    raise RuntimeError("database gone")
                return "nightly-backup"

        hook = _Expiring()

        class _GoneDb:
            def query(self, *args):
                raise RuntimeError("database gone")

            def rollback(self):
                hook.expired = True

        with caplog.at_level(logging.ERROR):
            notify_hook_failure(_GoneDb(), hook, "Timeout nach 30s")

        assert "nightly-backup" in caplog.text

    def test_two_failures_at_once_ring_once(self, monkeypatch):
        """The check for a recent notice and the write are one step per hook: a second failure
        that arrives while the first one writes must find that notice, not ring again."""
        import threading

        from app.modules.hooks.script_runner import notify_hook_failure
        from app.modules.notifications import service

        written: list[str] = []
        first_writes = threading.Event()
        release = threading.Event()

        class _Query:
            def filter(self, *args):
                return self

            def order_by(self, *args):
                return self

            def first(self):
                return written[0] if written else None

            def all(self):
                return []

        class _Db:
            def query(self, *args):
                return _Query()

            def rollback(self):
                pass

        def slow_notify(db, users, event):
            first_writes.set()
            assert release.wait(30)
            written.append(event.body)
            return 1

        monkeypatch.setattr(service, "notify_users", slow_notify)

        class _Hook:
            id = name = "h-race"

        first = threading.Thread(target=notify_hook_failure, args=(_Db(), _Hook(), "one"))
        first.start()
        assert first_writes.wait(30)
        first_writes.clear()
        second = threading.Thread(target=notify_hook_failure, args=(_Db(), _Hook(), "two"))
        second.start()
        # Without the lock the second one reaches the write while the first one still waits. The
        # 0.5 s only bounds how long the negative probe waits; it cannot make the test fail.
        first_writes.wait(0.5)
        release.set()
        first.join(30)
        second.join(30)

        assert written == ["one"]


class TestHookWorkerRobustness:
    """4.69/4.70/4.71: the hook worker's timeout, response-size and result-return handling."""

    def test_result_rebinding_is_returned(self):
        # 4.71: a hook that rebinds `result = {...}` (instead of result[...] = ...) must have its
        # value returned, not silently lost — the worker reads namespace["result"], not the local.
        from app.modules.hooks.script_runner import run_hook_script

        out = run_hook_script("result = {'foo': 42}", "webhook", {})
        assert out["success"] is True
        assert out["result"] == {"foo": 42}

    def test_context_key_colliding_with_helper_is_rejected(self):
        # 4.71: an event context key that hits a helper/return name must be rejected, not silently
        # shadow the helper (or the result binding).
        from app.modules.hooks.script_runner import run_hook_script

        out = run_hook_script("pass", "webhook", {"result": "collision"})
        assert out["success"] is False
        assert "kollidiert" in (out.get("error", "") + " ".join(out.get("logs", [])))

    def test_oversized_http_body_aborts(self):
        # 4.70: _read_capped_body must raise once the streamed body exceeds _MAX_BODY, instead of
        # resp.text loading the whole (gigabyte) response into RAM first.
        from app.modules.hooks import script_worker

        class _FakeResp:
            encoding = "utf-8"

            def iter_bytes(self):
                for _ in range((script_worker._MAX_BODY // 1000) + 2):
                    yield b"x" * 1000

        with pytest.raises(ValueError, match="zu gross"):
            script_worker._read_capped_body(_FakeResp())

    def test_timeout_kills_grandchildren(self, tmp_path):
        # 4.69: a hook that spawns a grandchild must have the WHOLE process group killed on
        # timeout, not just the direct child — else the grandchild is orphaned and keeps running.
        import time

        from app.modules.hooks.script_runner import run_hook_script

        marker = tmp_path / "grandchild-marker"
        # Grandchild writes the marker after 4s, then the hook itself hangs. A 2s timeout must
        # kill the group before the grandchild's 4s write ever lands.
        script = (
            "import subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-c', "
            f"\"import time; time.sleep(4); open({str(marker)!r}, 'w').write('x')\"])\n"
            "time.sleep(30)\n"
        )
        out = run_hook_script(script, "webhook", {}, timeout=2)
        assert out["success"] is False
        # A negative proof: nothing to poll for, the pause must outlast the grandchild's write.
        time.sleep(5)  # past the grandchild's 4s write
        assert not marker.exists(), "grandchild survived the timeout kill (orphaned process)"


class TestHookFieldLimits:
    """R-2125: name, description and script of a hook are bounded, on create and on
    update; one character over the bound is 422, the bound itself is stored."""

    @pytest.mark.parametrize(
        ("field", "bound"),
        [("name", 200), ("description", 2000), ("script", 256 * 1024)],
    )
    def test_each_field_takes_its_bound_and_refuses_one_more(
        self, test_client, db_session, admin_user, field, bound
    ):
        h = _login(test_client, "admin", "adminpass")
        at = {**WEBHOOK, field: "a" * bound}
        r = test_client.post("/api/hooks", json=at, headers=h)
        assert r.status_code == 201, r.text
        hook_id = r.json()["id"]
        over = {**WEBHOOK, field: "a" * (bound + 1)}
        r = test_client.post("/api/hooks", json=over, headers=h)
        assert r.status_code == 422, r.text
        assert r.json()["detail"][0]["loc"] == ["body", field], r.text
        r = test_client.put(f"/api/hooks/{hook_id}", json={field: "b" * (bound + 1)}, headers=h)
        assert r.status_code == 422, r.text
        r = test_client.put(f"/api/hooks/{hook_id}", json={field: "b" * bound}, headers=h)
        assert r.status_code == 200, r.text


class TestHookDescription:
    # R-0651: the web dialog sends a cleared description as null; the route read None
    # as "not sent", answered 200 and kept the old text.
    def _created(self, client, h) -> str:
        r = client.post("/api/hooks", json={**WEBHOOK, "description": "alt"}, headers=h)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def test_a_null_description_clears_it(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        hid = self._created(test_client, h)
        r = test_client.put(f"/api/hooks/{hid}", json={"description": None}, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["description"] is None
        assert test_client.get(f"/api/hooks/{hid}", headers=h).json()["description"] is None

    def test_a_missing_description_leaves_it(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        hid = self._created(test_client, h)
        r = test_client.put(f"/api/hooks/{hid}", json={"name": "wh-neu"}, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["description"] == "alt"

    def test_a_new_description_replaces_it(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        hid = self._created(test_client, h)
        r = test_client.put(f"/api/hooks/{hid}", json={"description": "neu"}, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["description"] == "neu"


class TestDisableClearsNextRun:
    @pytest.mark.parametrize("way", ["put", "toggle"])
    def test_a_disabled_schedule_shows_no_next_run(self, test_client, db_session, admin_user, way):
        # R-2512: a PUT left the old time until the scheduler process's next reconcile.
        from datetime import datetime

        from app.modules.hooks.models import Hook

        h = _login(test_client, "admin", "adminpass")
        body = {"name": "s", "hook_type": "schedule", "script": "pass", "schedule_interval": "1h"}
        r = test_client.post("/api/hooks", json=body, headers=h)
        assert r.status_code == 201, r.text
        hid = r.json()["id"]
        planned = "2026-10-05T13:00:00Z"
        db_session.get(Hook, hid).next_run = datetime(2026, 10, 5, 13, 0, 0)
        db_session.commit()

        kept = test_client.put(f"/api/hooks/{hid}", json={"name": "s2"}, headers=h)
        assert kept.json()["next_run"] == planned, kept.text
        if way == "put":
            off = test_client.put(f"/api/hooks/{hid}", json={"enabled": False}, headers=h)
        else:
            off = test_client.post(f"/api/hooks/{hid}/toggle", headers=h)

        assert off.status_code == 200, off.text
        assert off.json()["enabled"] is False
        assert off.json()["next_run"] is None


class TestWebhookTriggerRun:
    # R-2121: a crashed worker's stderr (traceback, server paths) went to the webhook caller.
    _CRASH = (
        "import os, sys\n"
        "sys.stderr.write('Traceback: /srv/hooks/secret-path.py line 7')\n"
        "sys.stderr.flush()\n"
        "os._exit(3)\n"
    )

    def test_the_caller_of_a_crashed_webhook_gets_no_stderr(
        self, test_client, db_session, admin_user, caplog
    ):
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-crash", "script": self._CRASH}, headers=h
        )
        assert r.status_code == 201, r.text

        with caplog.at_level(logging.WARNING, logger="app.modules.hooks.script_runner"):
            trig = test_client.post(
                "/api/hooks/trigger", json={}, headers={"X-Hook-Token": r.json()["token"]}
            )

        assert trig.status_code == 200, trig.text
        assert trig.json() == {
            "success": False,
            "result": {},
            "logs": [],
            "error": "Script mit Fehler beendet",
        }
        assert "secret-path" in caplog.text

    def test_the_stderr_of_a_crashed_webhook_is_one_log_line(
        self, test_client, db_session, admin_user, caplog
    ):
        # R-2499: a line break in the worker's output must not start a second log line.
        script = self._CRASH.replace("line 7", "line 7\\nFORGED line")
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-lines", "script": script}, headers=h
        )
        assert r.status_code == 201, r.text

        with caplog.at_level(logging.WARNING, logger="app.modules.hooks.script_runner"):
            trig = test_client.post(
                "/api/hooks/trigger", json={}, headers={"X-Hook-Token": r.json()["token"]}
            )

        assert trig.status_code == 200, trig.text
        messages = [m for m in caplog.messages if "FORGED" in m]
        assert len(messages) == 1
        assert "\n" not in messages[0]
        assert "line 7\\nFORGED line" in messages[0]

    def test_the_admin_run_still_shows_the_stderr(self, test_client, db_session, admin_user):
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-crash", "script": self._CRASH}, headers=h
        )
        assert r.status_code == 201, r.text

        run = test_client.post(f"/api/hooks/{r.json()['id']}/run", headers=h)

        assert run.status_code == 200, run.text
        assert "secret-path" in run.json()["error"]

    # Raises after it stored a result and logged a line of its own.
    _RAISE = (
        "result['step'] = 2\n"
        "result['lines'] = logs\n"
        "log('step 2')\n"
        "raise ValueError('no such file: /srv/hooks/secret-path\\nFORGED line')\n"
    )

    def test_the_caller_of_a_failed_script_gets_no_exception_text(
        self, test_client, db_session, admin_user, caplog
    ):
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-raise", "script": self._RAISE}, headers=h
        )
        assert r.status_code == 201, r.text

        with caplog.at_level(logging.WARNING, logger="app.modules.hooks"):
            trig = test_client.post(
                "/api/hooks/trigger", json={}, headers={"X-Hook-Token": r.json()["token"]}
            )

        assert trig.status_code == 200, trig.text
        # What the script itself stored and logged is meant for the caller and stays.
        assert trig.json() == {
            "success": False,
            "result": {"step": 2, "lines": ["step 2"]},
            "logs": ["step 2"],
            "error": "Script mit Fehler beendet",
        }
        messages = [m for m in caplog.messages if "secret-path" in m]
        assert len(messages) == 1
        assert "\n" not in messages[0]
        assert "Webhook hook 'wh-raise' failed: Script mit Fehler beendet" in caplog.messages

        run = test_client.post(f"/api/hooks/{r.json()['id']}/run", headers=h)
        assert "secret-path" in run.json()["error"]
        assert any("secret-path" in line for line in run.json()["logs"])

    def test_the_caller_gets_no_unreadable_worker_output(
        self, test_client, db_session, admin_user, caplog
    ):
        script = "import os\nos.write(1, b'/srv/hooks/secret-path')\n"
        h = _login(test_client, "admin", "adminpass")
        r = test_client.post(
            "/api/hooks", json={**WEBHOOK, "name": "wh-raw", "script": script}, headers=h
        )
        assert r.status_code == 201, r.text

        with caplog.at_level(logging.WARNING, logger="app.modules.hooks.script_runner"):
            trig = test_client.post(
                "/api/hooks/trigger", json={}, headers={"X-Hook-Token": r.json()["token"]}
            )

        assert trig.status_code == 200, trig.text
        assert trig.json() == {
            "success": False,
            "result": {},
            "logs": [],
            "error": "Ungueltige Worker-Ausgabe",
        }
        assert "secret-path" in caplog.text

        run = test_client.post(f"/api/hooks/{r.json()['id']}/run", headers=h)
        assert "secret-path" in run.json()["logs"][0]

    def test_the_script_runs_without_an_open_transaction(
        self, test_client, db_session, admin_user, monkeypatch
    ):
        # R-2120: the trigger held its session's transaction, and so a pool connection,
        # for the whole run of the script.
        from app.modules.hooks import router

        h = _login(test_client, "admin", "adminpass")
        r = test_client.post("/api/hooks", json={**WEBHOOK, "name": "wh-tx"}, headers=h)
        assert r.status_code == 201, r.text
        seen = []

        def run(**kw):
            seen.append(db_session.in_transaction())
            return {"success": True, "result": {}, "logs": []}

        monkeypatch.setattr(router, "run_hook_script", run)

        trig = test_client.post(
            "/api/hooks/trigger", json={}, headers={"X-Hook-Token": r.json()["token"]}
        )

        assert trig.status_code == 200, trig.text
        assert seen == [False]
