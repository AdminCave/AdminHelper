# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
import types
from datetime import UTC, datetime, timedelta

from app.core.request_context import Actor, actor_from_request, bind_actor
from app.modules.audit import service
from app.modules.audit.models import AuditLog


def _entry(days_ago: int) -> AuditLog:
    return AuditLog(
        actor_type="system",
        action="connection.created",
        status="success",
        timestamp=datetime.now(UTC) - timedelta(days=days_ago),
    )


def _fake_request():
    """A minimal stand-in with a settable .state, like a Starlette Request."""
    req = types.SimpleNamespace()
    req.state = types.SimpleNamespace()
    return req


def test_actor_defaults_to_system_when_unbound():
    assert actor_from_request(_fake_request()).actor_type == "system"


def test_bind_and_read_actor():
    req = _fake_request()
    bind_actor(req, Actor("user", "7", "alice", "198.51.100.5"))
    a = actor_from_request(req)
    assert (a.actor_type, a.actor_id, a.actor_label, a.source_ip) == (
        "user",
        "7",
        "alice",
        "198.51.100.5",
    )


def test_record_writes_row(db_session):
    service.record(
        db_session,
        "connection.created",
        actor=Actor("user", "7", "alice", "198.51.100.5"),
        object_type="connection",
        object_id="abc-123",
        object_label="prod-db",
    )
    row = db_session.query(AuditLog).filter(AuditLog.action == "connection.created").one()
    assert row.actor_type == "user"
    assert row.actor_id == "7"
    assert row.actor_label == "alice"
    assert row.source_ip == "198.51.100.5"
    assert row.object_type == "connection"
    assert row.object_id == "abc-123"
    assert row.object_label == "prod-db"
    assert row.status == "success"
    assert row.timestamp is not None


def test_record_defaults_to_system_actor(db_session):
    service.record(db_session, "server.startup")
    row = db_session.query(AuditLog).filter(AuditLog.action == "server.startup").one()
    assert row.actor_type == "system"
    assert row.actor_id is None


def test_record_is_best_effort_on_error():
    # A session whose add() fails must not raise out of record() — auditing must
    # never break the action being audited.
    class BrokenSession:
        def add(self, *args, **kwargs):
            raise RuntimeError("db down")

        def rollback(self):
            pass

    service.record(BrokenSession(), "connection.created")  # must not raise


def test_cleanup_removes_only_old_entries(db_session):
    db_session.add_all([_entry(days_ago=400), _entry(days_ago=10)])
    db_session.commit()

    removed = service.cleanup_old_entries(db_session, retention_days=365)

    assert removed == 1
    assert db_session.query(AuditLog).count() == 1


def test_cleanup_disabled_keeps_everything(db_session):
    db_session.add(_entry(days_ago=9999))
    db_session.commit()

    assert service.cleanup_old_entries(db_session, retention_days=0) == 0
    assert db_session.query(AuditLog).count() == 1


def _audit_lines(caplog) -> list[dict]:
    return [
        json.loads(r.getMessage().removeprefix("audit "))
        for r in caplog.records
        if r.name == "adminhelper.audit" and r.levelno == logging.INFO
    ]


def test_record_writes_a_log_line_without_the_detail(db_session, caplog):
    caplog.set_level(logging.INFO, logger="adminhelper.audit")
    service.record(
        db_session,
        "user.updated",
        actor=Actor("user", "7", "alice", "192.0.2.5"),
        object_type="user",
        object_id=42,
        object_label="bob",
        status="success",
        detail="password, is_admin=true",
    )
    assert _audit_lines(caplog) == [
        {
            "action": "user.updated",
            "status": "success",
            "actor_type": "user",
            "actor_id": "7",
            "actor_label": "alice",
            "source_ip": "192.0.2.5",
            "object_type": "user",
            "object_id": "42",
            "object_label": "bob",
        }
    ]
    assert "password" not in caplog.text


def test_record_writes_the_log_line_when_the_row_fails(caplog):
    class BrokenSession:
        def add(self, *args, **kwargs):
            raise RuntimeError("db down")

        def rollback(self):
            pass

    caplog.set_level(logging.INFO, logger="adminhelper.audit")
    service.record(BrokenSession(), "auth.login", status="failure")
    assert [(line["action"], line["status"]) for line in _audit_lines(caplog)] == [
        ("auth.login", "failure")
    ]


def test_a_label_with_a_line_break_stays_one_log_line(db_session, caplog):
    caplog.set_level(logging.INFO, logger="adminhelper.audit")
    label = 'prod\naudit {"action": "forged"}\u2028\x1b[2J'
    service.record(db_session, "connection.created", object_label=label)
    (record,) = [r for r in caplog.records if r.name == "adminhelper.audit"]
    message = record.getMessage()
    assert message.isascii() and "\n" not in message and "\x1b" not in message
    assert _audit_lines(caplog)[0]["object_label"] == label
