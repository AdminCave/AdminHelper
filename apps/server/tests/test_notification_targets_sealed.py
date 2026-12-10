# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The targets of a person's notifications (R-1995): the ntfy and webhook URLs and the
outbox addresses are sealed with app.core.secretbox. The database holds no plain
target; after a change of SECRET_KEY a target counts as not set and an outbox entry
is discarded, not sent. Revision c4e6a8b0d2f4 seals the stock and opens it again on
the way down.

The migration tests follow test_notification_settings.py: a throwaway database on the
session's Postgres, migrated up to the revision before, seeded, then upgraded."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

import app.core.config as app_config
from app.core import secretbox
from app.modules.notifications import digest as digest_mod
from app.modules.notifications import outbox as outbox_mod
from app.modules.notifications.models import (
    Notification,
    NotificationOutbox,
    NotificationSettings,
)
from app.modules.notifications.outbox import LOST_TARGET, drain_outbox
from tests.test_notifications import _user

SERVER_DIR = Path(__file__).resolve().parents[1]
REVISION = "c4e6a8b0d2f4"
PREVIOUS = "5fd798499b04"
NTFY = "https://ntfy.example.org/ops?auth=tk_secret"
HOOK = "https://hooks.example.org/T000/B000/secret-path"
OTHER_KEY = "another-secret-key-of-enough-length-for-the-test"


@pytest.fixture()
def other_key(monkeypatch):
    """SECRET_KEY changed after the targets were sealed."""

    def change():
        monkeypatch.setattr(app_config, "SECRET_KEY", OTHER_KEY)

    return change


def _notif(db, user):
    n = Notification(
        user_id=user.id,
        severity="critical",
        category="monitoring",
        event_type="monitoring.check.transition",
        title="CPU critical on web01",
        body="load 12",
    )
    db.add(n)
    db.commit()
    return n


def _entry(db, user, channel, address, status="pending"):
    o = NotificationOutbox(
        notification_id=_notif(db, user).id,
        user_id=user.id,
        channel=channel,
        address=address,
        status=status,
        attempts=0,
        created_at=datetime.now(UTC) - timedelta(days=2),
    )
    db.add(o)
    db.commit()
    return o


class TestModel:
    def test_the_database_holds_no_plain_target(self, db_session):
        user = _user(db_session, "alice", email="alice@example.com")
        db_session.add(
            NotificationSettings(user_id=user.id, matrix="{}", ntfy_url=NTFY, webhook_url=HOOK)
        )
        _entry(db_session, user, "ntfy", NTFY)
        db_session.commit()

        raw = db_session.execute(
            text(
                "SELECT s.ntfy_url_enc, s.webhook_url_enc, o.address_enc"
                " FROM notification_settings s JOIN notification_outbox o"
                " ON o.user_id = s.user_id"
            )
        ).one()
        for value in raw:
            assert b"secret" not in bytes(value)
        assert secretbox.unseal(bytes(raw[0]), "ntfy_url_enc") == NTFY
        # Bound to its column: the URL does not open as another target.
        assert secretbox.unseal(bytes(raw[0]), "webhook_url_enc") is None

    def test_the_targets_open_and_clear(self, db_session):
        user = _user(db_session, "alice")
        settings = NotificationSettings(user_id=user.id, matrix="{}", ntfy_url=NTFY)
        db_session.add(settings)
        db_session.commit()
        db_session.expire_all()

        settings = db_session.get(NotificationSettings, user.id)
        assert (settings.ntfy_url, settings.webhook_url) == (NTFY, None)
        settings.ntfy_url = None
        db_session.commit()
        assert db_session.get(NotificationSettings, user.id).ntfy_url_enc is None

    def test_after_a_key_change_a_target_counts_as_not_set(self, db_session, other_key):
        user = _user(db_session, "alice")
        db_session.add(
            NotificationSettings(user_id=user.id, matrix="{}", ntfy_url=NTFY, webhook_url=HOOK)
        )
        db_session.commit()
        db_session.expire_all()

        other_key()
        settings = db_session.get(NotificationSettings, user.id)
        assert (settings.ntfy_url, settings.webhook_url) == (None, None)


class TestDiscard:
    def test_the_drain_discards_an_entry_that_no_longer_opens(
        self, db_session, monkeypatch, other_key
    ):
        calls = []
        monkeypatch.setattr(outbox_mod, "send_ntfy", lambda *a, **_k: calls.append(a))
        user = _user(db_session, "alice")
        entry = _entry(db_session, user, "ntfy", NTFY)

        other_key()
        assert drain_outbox(db_session) == (0, 1)

        assert calls == []
        db_session.refresh(entry)
        assert (entry.status, entry.last_error) == ("failed", LOST_TARGET)

    def test_the_digest_drops_lost_entries_and_sends_the_rest(
        self, db_session, monkeypatch, other_key
    ):
        calls = []
        monkeypatch.setattr(digest_mod, "send_email", lambda to, *a, **_k: calls.append(to))
        user = _user(db_session, "alice", email="alice@example.com")
        lost = _entry(db_session, user, "email", "alice@example.com", status="digest")
        other_key()
        kept = _entry(db_session, user, "email", "alice@example.org", status="digest")

        assert digest_mod.send_digests(db_session, datetime.now(UTC)) == (1, 1)

        assert calls == ["alice@example.org"]
        db_session.refresh(lost)
        db_session.refresh(kept)
        assert (lost.status, lost.last_error) == ("failed", LOST_TARGET)
        assert kept.status == "sent"

    def test_a_digest_of_only_lost_entries_sends_nothing(self, db_session, monkeypatch, other_key):
        calls = []
        monkeypatch.setattr(digest_mod, "send_email", lambda to, *a, **_k: calls.append(to))
        user = _user(db_session, "alice", email="alice@example.com")
        lost = _entry(db_session, user, "email", "alice@example.com", status="digest")

        other_key()
        assert digest_mod.send_digests(db_session, datetime.now(UTC)) == (0, 1)

        assert calls == []
        db_session.refresh(lost)
        assert lost.status == "failed"


# --- migration ---------------------------------------------------------------------


@pytest.fixture()
def before_sealing(pg_engine, monkeypatch):
    admin_url = pg_engine.url
    dbname = f"alembic_sealed_{uuid.uuid4().hex[:8]}"
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    url = admin_url.set(database=dbname).render_as_string(hide_password=False)
    # env.py reads app.core.config.DATABASE_URL at execution time — patch the attribute.
    monkeypatch.setattr(app_config, "DATABASE_URL", url)
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    engine = create_engine(url)
    try:
        command.upgrade(cfg, PREVIOUS)
        _seed(engine)
        yield cfg, engine
    finally:
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{dbname}"'))
        admin_engine.dispose()


def _seed(engine) -> None:
    with engine.begin() as conn:
        for uid in (1, 2):
            conn.execute(
                text(
                    "INSERT INTO users (id, username, hashed_password, is_admin)"
                    " VALUES (:id, :name, 'x', true)"
                ),
                {"id": uid, "name": f"user{uid}"},
            )
        # User 1 has both URLs, user 2 none.
        conn.execute(
            text(
                "INSERT INTO notification_settings (user_id, matrix, ntfy_url, webhook_url)"
                " VALUES (1, '{}', :n, :w), (2, '{}', NULL, NULL)"
            ),
            {"n": NTFY, "w": HOOK},
        )
        conn.execute(
            text(
                "INSERT INTO notification (id, user_id, severity, category, event_type,"
                " title) VALUES (1, 1, 'critical', 'monitoring', 'x', 't')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO notification_outbox (id, notification_id, user_id, channel,"
                " address, status, attempts) VALUES"
                " (1, 1, 1, 'ntfy', :n, 'pending', 0),"
                " (2, 1, 1, 'email', 'user1@example.org', 'digest', 0)"
            ),
            {"n": NTFY},
        )


def _columns(engine, table) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = :t"),
                {"t": table},
            ).scalars()
        )


class TestMigration:
    def test_upgrade_seals_the_stock(self, before_sealing):
        cfg, engine = before_sealing
        command.upgrade(cfg, REVISION)

        assert {"ntfy_url", "webhook_url"}.isdisjoint(_columns(engine, "notification_settings"))
        assert "address" not in _columns(engine, "notification_outbox")
        with engine.connect() as conn:
            settings = conn.execute(
                text(
                    "SELECT user_id, ntfy_url_enc, webhook_url_enc FROM notification_settings"
                    " ORDER BY user_id"
                )
            ).all()
            outbox = conn.execute(
                text("SELECT id, address_enc FROM notification_outbox ORDER BY id")
            ).all()
        (_, ntfy, hook), (_, none_ntfy, none_hook) = settings
        assert secretbox.unseal(bytes(ntfy), "ntfy_url_enc") == NTFY
        assert secretbox.unseal(bytes(hook), "webhook_url_enc") == HOOK
        assert (none_ntfy, none_hook) == (None, None)
        assert [secretbox.unseal(bytes(a), "address_enc") for _, a in outbox] == [
            NTFY,
            "user1@example.org",
        ]

    def test_downgrade_opens_the_stock(self, before_sealing):
        cfg, engine = before_sealing
        command.upgrade(cfg, REVISION)
        command.downgrade(cfg, PREVIOUS)

        assert "ntfy_url_enc" not in _columns(engine, "notification_settings")
        with engine.connect() as conn:
            settings = conn.execute(
                text("SELECT ntfy_url, webhook_url FROM notification_settings ORDER BY user_id")
            ).all()
            outbox = conn.execute(
                text("SELECT address FROM notification_outbox ORDER BY id")
            ).scalars()
            assert [tuple(r) for r in settings] == [(NTFY, HOOK), (None, None)]
            assert list(outbox) == [NTFY, "user1@example.org"]

    def test_downgrade_under_another_key_drops_what_does_not_open(self, before_sealing, other_key):
        cfg, engine = before_sealing
        command.upgrade(cfg, REVISION)
        other_key()
        command.downgrade(cfg, PREVIOUS)

        with engine.connect() as conn:
            settings = conn.execute(
                text("SELECT ntfy_url, webhook_url FROM notification_settings ORDER BY user_id")
            ).all()
            left = conn.execute(text("SELECT count(*) FROM notification_outbox")).scalar()
        assert [tuple(r) for r in settings] == [(None, None), (None, None)]
        assert left == 0
