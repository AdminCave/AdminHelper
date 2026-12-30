# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Migration-chain smoke test (audit T1), monitoring variant.

The monitoring suite is deliberately DB-free, so this test only runs when a
Postgres is available via DATABASE_URL (CI provides a service container; local
runs skip). It builds a fresh database via `alembic upgrade head` and asserts
the result matches the models exactly."""

import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

DB_URL = os.environ.get("DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not DB_URL,
    reason="DATABASE_URL nicht gesetzt — Migrations-Smoke laeuft in CI (Postgres-Service)",
)

MONITORING_DIR = Path(__file__).resolve().parents[1]


def _drop_database(admin_engine, dbname: str) -> None:
    """Drop a throwaway database without the FORCE option.

    FORCE terminates every other backend on that database and needs the privilege to
    do so. An autovacuum worker that happens to be on the freshly migrated database
    advertises no role at all (its roleId is invalid), so FORCE from a plain test role
    fails with "permission denied to terminate process" unless the role has
    pg_signal_backend — the flake seen in the 2026-09-10 weekly run. A plain DROP lets
    Postgres retire its own autovacuum workers (it signals them and waits up to 5 s).
    Our own connections are disposed by the caller before this runs, so there is
    nothing else to wait for.
    """
    from sqlalchemy import text

    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{dbname}"'))


def _normalize(url: str) -> str:
    for old in ("postgresql+psycopg2://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old) :]
    return url


@contextmanager
def scratch_db(monkeypatch, tag: str):
    """A throwaway database plus a ready alembic Config, yielded as (cfg, engine).

    Every test here needs the same four steps — CREATE DATABASE, point
    app.core.config.DATABASE_URL at it (env.py reads that attribute at
    execution time, so patching the ini would not take), build the Config, and
    DROP it afterwards.

    The caller decides how far to migrate: `command.upgrade(cfg, "head")` for
    the parity check, or a specific revision to plant data at an intermediate
    state before applying the next one.
    """
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    import app.core.config as app_config

    admin_engine = create_engine(_normalize(DB_URL), isolation_level="AUTOCOMMIT")
    dbname = f"alembic_{tag}_{uuid.uuid4().hex[:8]}"
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))

    smoke_url = admin_engine.url.set(database=dbname).render_as_string(hide_password=False)
    monkeypatch.setattr(app_config, "DATABASE_URL", smoke_url)
    cfg = Config(str(MONITORING_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(MONITORING_DIR / "alembic"))

    engine = create_engine(smoke_url)
    try:
        yield cfg, engine
    finally:
        engine.dispose()
        _drop_database(admin_engine, dbname)
        admin_engine.dispose()


@pytest.fixture()
def migrated_engine(monkeypatch):
    from alembic import command

    with scratch_db(monkeypatch, "smoke") as (cfg, engine):
        command.upgrade(cfg, "head")
        yield engine


def test_migration_chain_matches_models(migrated_engine):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.models import Base

    with migrated_engine.connect() as conn:
        # Match env.py's autogenerate context (compare_server_default=True) so a model that loses or
        # changes a server_default no longer passes silently (6.151).
        ctx = MigrationContext.configure(conn, opts={"compare_server_default": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == [], (
        "Die Alembic-Kette erzeugt ein anderes Schema als die Modelle:\n"
        + "\n".join(str(d) for d in diff)
    )


def test_uniq_template_assignment_dedupes_before_constraint(monkeypatch):
    # 4.44: the migration must delete content-identical duplicate (template_id, server_id) rows
    # before adding the unique constraint — else ADD CONSTRAINT fails and the container
    # crash-loops on boot. Migrate to just before it, plant duplicates, then apply it.
    from alembic import command
    from sqlalchemy import text

    with scratch_db(monkeypatch, "dedupe") as (cfg, engine):
        command.upgrade(cfg, "c85e6dacd792")  # just before the uniq-constraint migration
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_templates (id, name, check_definitions, alert_definitions)"
                    " VALUES ('t1', 'T', '[]', '[]')"
                )
            )
            for aid in ("a1", "a2"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_template_assignments"
                        " (id, template_id, server_id, server_hostname, server_name)"
                        f" VALUES ('{aid}', 't1', 's1', 'h', 'n')"
                    )
                )
        command.upgrade(cfg, "b1a2c3d4e5f6")  # must dedupe + add the constraint without crashing
        with engine.connect() as conn:
            n = conn.execute(text("SELECT count(*) FROM monitor_template_assignments")).scalar()
        assert n == 1  # exactly one row per (template_id, server_id) pair survived


def test_notified_status_backfill_marks_existing_states_as_reported(monkeypatch):
    # alert-sent-state T1: the upgrade must backfill notified_status = status —
    # without it every pre-existing warning/critical state would count as a
    # discrepancy and trigger a catch-up notification storm on deploy.
    from alembic import command
    from sqlalchemy import text

    with scratch_db(monkeypatch, "sentstate") as (cfg, engine):
        command.upgrade(cfg, "b7d9f1a3c5e7")  # just before the sent-state migration
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks"
                    " (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'ping', '{}', '5m', 'critical')"
                )
            )
            conn.execute(
                text("INSERT INTO monitor_states (check_id, status) VALUES ('c1', 'critical')")
            )
        # A check standing on unknown at deploy time: the last SENT status
        # comes from the alert log (c2 -> critical, recovery after the deploy
        # must not be swallowed); without a log entry it stays unknown (c3).
        with engine.begin() as conn:
            for cid in ("c2", "c3"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks"
                        " (id, name, check_type, config, interval, severity)"
                        f" VALUES ('{cid}', 'C', 'ping', '{{}}', '5m', 'critical')"
                    )
                )
                conn.execute(
                    text(
                        f"INSERT INTO monitor_states (check_id, status) VALUES ('{cid}', 'unknown')"
                    )
                )
            conn.execute(
                text(
                    "INSERT INTO monitor_alert_rules (id, name, channel, channel_config)"
                    " VALUES ('r1', 'R', 'webhook', '{}')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_alert_log"
                    " (alert_rule_id, check_id, old_status, new_status, sent_at, success)"
                    " VALUES ('r1', 'c2', 'ok', 'critical', '2026-01-01 00:00:00', true)"
                )
            )
        command.upgrade(cfg, "c1d3e5f7a9b1")
        with engine.connect() as conn:
            rows = dict(
                conn.execute(
                    text("SELECT check_id, notified_status FROM monitor_states")
                ).fetchall()
            )
        assert rows == {"c1": "critical", "c2": "critical", "c3": "unknown"}


def test_alert_quality_backfill_and_downgrade(monkeypatch):
    # alert-quality T1: every existing check gets consecutive_oks 2 and every state
    # ok_count 0. hub_status follows a REPORTED warning/critical (notified_status, not
    # status: c4 recovered, its recovery is not reported yet), else the bell would
    # never clear a problem it showed before the deploy; hub_sent_at starts empty, so
    # no bell cooldown runs. The downgrade must take all four columns away again.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "alertquality") as (cfg, engine):
        command.upgrade(cfg, "b9d1f3a5c7e9")  # just before the alert-quality migration
        with engine.begin() as conn:
            for cid, status, notified in (
                ("c1", "critical", "critical"),
                ("c2", "ok", "ok"),
                ("c3", "unknown", "unknown"),
                ("c4", "ok", "warning"),
            ):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks"
                        " (id, name, check_type, config, interval, severity)"
                        " VALUES (:id, 'C', 'ping', '{}', '5m', 'critical')"
                    ),
                    {"id": cid},
                )
                conn.execute(
                    text(
                        "INSERT INTO monitor_states (check_id, status, notified_status)"
                        " VALUES (:id, :status, :notified)"
                    ),
                    {"id": cid, "status": status, "notified": notified},
                )
        command.upgrade(cfg, "3c66308d11a7")
        with engine.connect() as conn:
            checks = dict(
                conn.execute(text("SELECT id, consecutive_oks FROM monitor_checks")).fetchall()
            )
            states = {
                row[0]: tuple(row[1:])
                for row in conn.execute(
                    text("SELECT check_id, ok_count, hub_status, hub_sent_at FROM monitor_states")
                ).fetchall()
            }
        assert checks == {"c1": 2, "c2": 2, "c3": 2, "c4": 2}
        assert states == {
            "c1": (0, "critical", None),
            "c2": (0, None, None),
            "c3": (0, None, None),
            "c4": (0, "warning", None),
        }

        command.downgrade(cfg, "b9d1f3a5c7e9")
        insp = inspect(engine)
        check_cols = {c["name"] for c in insp.get_columns("monitor_checks")}
        state_cols = {c["name"] for c in insp.get_columns("monitor_states")}
        assert "consecutive_oks" not in check_cols
        assert {"ok_count", "hub_status", "hub_sent_at"}.isdisjoint(state_cols)
        # Paired with the two negatives: the inspector does read both tables, and the
        # downgrade dropped only its own columns.
        assert {"consecutive_fails"} <= check_cols
        assert {"fail_count", "notified_status"} <= state_cols


def test_module_tombstones_upgrade_and_downgrade(monkeypatch):
    # kern-monitoring-20 T1: additive. A module check from before keeps its row with
    # no hash; one tombstone per (server, module, instance, check key); the
    # downgrade takes the table and the column away again.
    from alembic import command
    from sqlalchemy import exc, inspect, text

    with scratch_db(monkeypatch, "tombstones") as (cfg, engine):
        command.upgrade(cfg, "c1e3a5b7d9f0")  # just before the tombstone migration
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks"
                    " (id, name, check_type, config, interval, severity, module_id)"
                    " VALUES ('c1', 'C', 'tcp', '{}', '5m', 'critical', 'nginx')"
                )
            )
        command.upgrade(cfg, "a7c9e1f3b5d7")
        with engine.connect() as conn:
            hashes = conn.execute(text("SELECT id, module_check_hash FROM monitor_checks")).all()
        assert hashes == [("c1", None)]
        insert = text(
            "INSERT INTO monitor_module_tombstones"
            " (id, server_id, module_id, instance_key, check_key)"
            " VALUES (:id, 's1', 'nginx', '', 'port')"
        )
        with engine.begin() as conn:
            conn.execute(insert, {"id": "t1"})
        with pytest.raises(exc.IntegrityError), engine.begin() as conn:
            conn.execute(insert, {"id": "t2"})

        command.downgrade(cfg, "c1e3a5b7d9f0")
        insp = inspect(engine)
        assert "monitor_module_tombstones" not in insp.get_table_names()
        check_cols = {c["name"] for c in insp.get_columns("monitor_checks")}
        assert "module_check_hash" not in check_cols
        # Paired with the negatives: the inspector reads the schema, and the
        # downgrade dropped only what the migration added.
        assert {"module_id", "module_check_key"} <= check_cols
        assert "monitor_check_tombstones" in insp.get_table_names()


def test_status_log_takes_over_the_alert_log_and_downgrades(monkeypatch):
    # arch-monitoring-neu-p1 T2: every alert-log row becomes a check row of the status
    # change log (origin alert_log, at = sent_at), so the history does not go blank on
    # the update; the log follows its check; the downgrade drops only the new table.
    from datetime import datetime

    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "statuslog") as (cfg, engine):
        command.upgrade(cfg, "a7c9e1f3b5d7")  # just before the status change log
        with engine.begin() as conn:
            for cid in ("c1", "c2"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks"
                        " (id, name, check_type, config, interval, severity)"
                        " VALUES (:id, 'C', 'ping', '{}', '5m', 'critical')"
                    ),
                    {"id": cid},
                )
            for rid in ("r1", "r2"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_alert_rules (id, name, channel, channel_config)"
                        " VALUES (:id, 'R', 'webhook', '{}')"
                    ),
                    {"id": rid},
                )
            conn.execute(
                text(
                    "INSERT INTO monitor_alert_log"
                    " (alert_rule_id, check_id, old_status, new_status, sent_at, success)"
                    " VALUES (:rule, :check, :old, :new, :at, :ok)"
                ),
                [
                    {
                        "rule": "r1",
                        "check": "c1",
                        "old": "ok",
                        "new": "critical",
                        "at": "2026-11-01 10:00:00",
                        "ok": True,
                    },
                    {
                        "rule": "r2",
                        "check": "c1",
                        "old": "ok",
                        "new": "critical",
                        "at": "2026-11-01 10:00:01",
                        "ok": False,
                    },
                    {
                        "rule": "r1",
                        "check": "c2",
                        "old": "critical",
                        "new": "ok",
                        "at": "2026-11-02 08:30:00",
                        "ok": True,
                    },
                ],
            )

        command.upgrade(cfg, "d2f4a6c8e0b1")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT check_id, object_key, old_status, new_status, at, origin"
                    " FROM monitor_status_log ORDER BY at"
                )
            ).all()
        assert [tuple(r) for r in rows] == [
            ("c1", None, "ok", "critical", datetime(2026, 11, 1, 10, 0, 0), "alert_log"),
            ("c1", None, "ok", "critical", datetime(2026, 11, 1, 10, 0, 1), "alert_log"),
            ("c2", None, "critical", "ok", datetime(2026, 11, 2, 8, 30, 0), "alert_log"),
        ]

        with engine.begin() as conn:
            conn.execute(text("DELETE FROM monitor_checks WHERE id = 'c2'"))
        with engine.connect() as conn:
            left = conn.execute(text("SELECT check_id FROM monitor_status_log")).scalars().all()
        assert sorted(left) == ["c1", "c1"]

        command.downgrade(cfg, "a7c9e1f3b5d7")
        insp = inspect(engine)
        assert "monitor_status_log" not in insp.get_table_names()
        # Paired with the negative: the inspector reads the schema, and the alert log
        # keeps its rows (c2's went with its check).
        assert "monitor_alert_log" in insp.get_table_names()
        with engine.connect() as conn:
            kept = conn.execute(text("SELECT count(*) FROM monitor_alert_log")).scalar()
        assert kept == 2


def test_object_state_upgrades_and_downgrades(monkeypatch):
    # arch-monitoring-neu-p1 T4: the object state starts empty, takes a key of the full
    # 200 characters and follows its check; the downgrade drops only the new table.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "objstate") as (cfg, engine):
        command.upgrade(cfg, "d2f4a6c8e0b1")  # just before the object state
        with engine.begin() as conn:
            for cid in ("c1", "c2"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks"
                        " (id, name, check_type, config, interval, severity)"
                        " VALUES (:id, 'C', 'ping', '{}', '5m', 'critical')"
                    ),
                    {"id": cid},
                )
            conn.execute(
                text(
                    "INSERT INTO monitor_status_log (check_id, old_status, new_status, at, origin)"
                    " VALUES ('c1', 'ok', 'critical', '2026-11-01 10:00:00', 'state')"
                )
            )

        command.upgrade(cfg, "e3a5c7e9f1b2")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM monitor_object_state")).scalar() == 0

        long_key = "srv-1/disk/" + "a" * (200 - len("srv-1/disk/"))
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_object_state"
                    " (check_id, object_key, kind, name, status, reason, since, fail_count,"
                    " stable) VALUES (:check, :key, 'disk', 'n', 'ok', '',"
                    " '2026-11-19 12:00:00', 0, true)"
                ),
                [{"check": "c1", "key": long_key}, {"check": "c2", "key": "srv-1/disk/sdb"}],
            )
            conn.execute(text("DELETE FROM monitor_checks WHERE id = 'c2'"))
        with engine.connect() as conn:
            left = conn.execute(text("SELECT check_id, object_key FROM monitor_object_state")).all()
        assert [tuple(r) for r in left] == [("c1", long_key)]

        command.downgrade(cfg, "d2f4a6c8e0b1")
        insp = inspect(engine)
        assert "monitor_object_state" not in insp.get_table_names()
        # Paired with the negative: the status change log keeps its row.
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM monitor_status_log")).scalar() == 1


# arch-monitoring-neu-p1b T1 (R-1636): every maintenance window, of every form.
def _window(id, server_id, kind, **kw):
    row = {
        "id": id,
        "server_id": server_id,
        "kind": kind,
        "starts_at": None,
        "ends_at": None,
        "weekdays": None,
        "start_time": None,
        "duration_minutes": None,
        "timezone": "UTC",
        "note": None,
        "enabled": True,
    }
    row.update(kw)
    return row


_MARCH_29 = {"starts_at": "2026-03-29 00:00", "ends_at": "2026-03-29 03:00"}
_WINDOWS = [
    _window("once-srv1", "srv-1", "once", note="Patch", **_MARCH_29),
    _window("once-all", None, "once", starts_at="2026-10-25 00:30", ends_at="2026-10-25 01:15"),
    # Saturday 23:30 for 90 minutes: across midnight.
    _window(
        "weekly-midnight", "srv-2", "weekly", weekdays="[5]", start_time="23:30",
        duration_minutes=90, note="Backup",
    ),
    # Sunday 02:30 Berlin: missing on 2026-03-29, twice on 2026-10-25.
    _window(
        "weekly-berlin", None, "weekly", weekdays="[6]", start_time="02:30",
        duration_minutes=60, timezone="Europe/Berlin",
    ),
    _window(
        "weekly-ny", "srv-1", "weekly", weekdays="[0, 6]", start_time="01:30",
        duration_minutes=60, timezone="America/New_York",
    ),
    # Saturday and Sunday 22:00 Berlin for three hours, across midnight and DST.
    _window(
        "weekly-days", "srv-3", "weekly", weekdays="[5, 6]", start_time="22:00",
        duration_minutes=180, timezone="Europe/Berlin",
    ),
    # An unknown zone falls back to UTC.
    _window(
        "bad-tz", "srv-3", "weekly", weekdays="[6]", start_time="03:00", duration_minutes=60,
        timezone="Mars/Olympus",
    ),
    _window("off", "srv-1", "once", enabled=False, **_MARCH_29),
    _window("null-enabled", "srv-2", "once", enabled=None, **_MARCH_29),
    _window("no-times-once", "srv-1", "once"),
    _window("no-times-weekly", None, "weekly", weekdays="[0]"),
]  # fmt: skip

# The windows the grid must find active, so the equivalence cannot pass on nothing.
_MUST_MUTE = {
    "once-srv1",
    "once-all",
    "weekly-midnight",
    "weekly-berlin",
    "weekly-ny",
    "weekly-days",
    "bad-tz",
}
_MAINTENANCE_COLUMNS = (
    "id, server_id, kind, starts_at, ends_at, weekdays, start_time, duration_minutes,"
    " timezone, note, enabled, created_at"
)


def _time_grid():
    """Every quarter hour around the DST changes of Berlin and New York in 2026 and the
    weekends they fall on: the window times sit on full and half hours."""
    from datetime import date, datetime, timedelta

    days = [
        date(2026, 3, 7),
        date(2026, 3, 8),
        date(2026, 3, 28),
        date(2026, 3, 29),
        date(2026, 10, 24),
        date(2026, 10, 25),
        date(2026, 10, 31),
        date(2026, 11, 1),
    ]
    grid = set()
    for d in days:
        start = datetime(d.year, d.month, d.day) - timedelta(hours=6)
        grid.update(start + timedelta(minutes=15 * i) for i in range(36 * 4))
    return sorted(grid)


def test_exceptions_take_over_the_maintenance_windows(monkeypatch):
    # Kevin 2026-11-25: the windows move 1:1 and an equivalence test accepts them. For
    # every window and server over the grid, the old evaluator on the old row and the
    # exception scope on the new row agree; the columns carry over; GET /maintenance
    # answers what it answered before (T2); the way back writes the facade's state into
    # monitor_maintenance, and the way up again takes it over.
    from datetime import datetime

    from alembic import command
    from fastapi import Response
    from sqlalchemy import inspect, text
    from sqlalchemy.orm import sessionmaker

    from app.exception_scope import covers, in_force, narrowest
    from app.maintenance import is_in_maintenance
    from app.models import MonitorException, MonitorMaintenance
    from app.routers.maintenance import list_maintenance

    with scratch_db(monkeypatch, "exceptions") as (cfg, engine):
        command.upgrade(cfg, "e3a5c7e9f1b2")  # just before the exceptions
        with engine.begin() as conn:
            conn.execute(
                text(
                    f"INSERT INTO monitor_maintenance ({_MAINTENANCE_COLUMNS})"
                    " VALUES (:id, :server_id, :kind, :starts_at, :ends_at, :weekdays,"
                    " :start_time, :duration_minutes, :timezone, :note, :enabled, :created_at)"
                ),
                [dict(w, created_at=f"2026-01-01 10:{i:02d}:00") for i, w in enumerate(_WINDOWS)],
            )
        select_old = text(f"SELECT {_MAINTENANCE_COLUMNS} FROM monitor_maintenance ORDER BY id")
        with engine.connect() as conn:
            old_rows = [tuple(r) for r in conn.execute(select_old)]
        db = sessionmaker(bind=engine)()
        old = {w.id: w for w in db.query(MonitorMaintenance).all()}
        answered = [
            w.to_dict()
            for w in db.query(MonitorMaintenance).order_by(MonitorMaintenance.created_at)
        ]
        db.close()
        assert len(old) == len(_WINDOWS)

        command.upgrade(cfg, "f4b6d8a0c2e4")
        with engine.connect() as conn:
            new_rows = conn.execute(
                text(
                    "SELECT id, server_id, duration_kind, starts_at, ends_at, weekdays,"
                    " start_time, duration_minutes, timezone, reason, enabled, created_at,"
                    " scope_kind, effect, origin, check_id, check_type, created_by,"
                    " created_by_id, updated_at, ended_at FROM monitor_exceptions ORDER BY id"
                )
            ).all()
            # monitor_maintenance stays as it is.
            assert [tuple(r) for r in conn.execute(select_old)] == old_rows
        assert [tuple(r) for r in new_rows] == [
            (
                *row[:10],
                bool(row[10]),  # NULL becomes false
                row[11],
                "all" if row[1] is None else "server",
                "no_notify",
                "migration",
                None,
                None,
                None,
                None,
                None,
                None,
            )
            for row in old_rows
        ]
        # The model is the head's: later revisions add columns it selects (R-1637).
        command.upgrade(cfg, "head")
        db = sessionmaker(bind=engine)()
        new = {e.id: e for e in db.query(MonitorException).all()}
        # The facade answers as the old router did; enabled NULL is false now.
        assert list_maintenance(Response(), limit=None, offset=0, db=db) == [
            dict(w, enabled=bool(w["enabled"])) for w in answered
        ]
        assert any(w["enabled"] is None for w in answered)
        db.close()

        servers = ["srv-1", "srv-2", "srv-3", None]
        muted = set()
        for now in _time_grid():
            for server in servers:
                for wid, window in old.items():
                    before = is_in_maintenance([window], server, now)
                    after = covers(new[wid], None, None, server) and in_force(new[wid], now)
                    assert before == after, (wid, server, now)
                    if before:
                        muted.add(wid)
                assert is_in_maintenance(list(old.values()), server, now) == (
                    narrowest(new.values(), None, None, server, now) is not None
                ), (server, now)
        assert muted == _MUST_MUTE

        with engine.begin() as conn:
            for cid in ("c1", "c2"):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks"
                        " (id, name, check_type, config, interval, severity)"
                        " VALUES (:id, 'C', 'ping', '{}', '5m', 'critical')"
                    ),
                    {"id": cid},
                )
            conn.execute(
                text(
                    "INSERT INTO monitor_exceptions"
                    " (id, scope_kind, server_id, check_id, effect, duration_kind, origin)"
                    " VALUES (:id, :scope, 'srv-1', :check, 'no_notify', 'permanent', 'api')"
                ),
                [
                    {"id": "on-c1", "scope": "check", "check": "c1"},
                    {"id": "on-c2", "scope": "check", "check": "c2"},
                    {"id": "srv1-permanent", "scope": "server", "check": None},
                ],
            )
            # A server exception without a server is no window: written back it would
            # read as one of all servers.
            conn.execute(
                text(
                    "INSERT INTO monitor_exceptions"
                    " (id, scope_kind, effect, duration_kind, starts_at, ends_at, origin)"
                    " VALUES ('srv-null', 'server', 'no_notify', 'once', :at, :at, 'api')"
                ),
                {"at": datetime(2026, 11, 25, 10, 0)},
            )
            # Ended through the facade: gone from its list, and so from the way back.
            conn.execute(
                text("UPDATE monitor_exceptions SET ended_at = :at WHERE id = 'once-srv1'"),
                {"at": datetime(2026, 11, 25, 10, 0)},
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_object_state"
                    " (check_id, object_key, kind, name, status, reason, since, fail_count,"
                    " stable, excluded) VALUES ('c1', 'srv-1/disk/tmpfs', 'disk', 'tmpfs',"
                    " 'not_collected', '', '2026-11-25 10:00:00', 0, true, :excluded)"
                ),
                {"excluded": "x" * 40},
            )
            conn.execute(text("DELETE FROM monitor_checks WHERE id = 'c2'"))
        with engine.connect() as conn:
            left = conn.execute(
                text("SELECT id FROM monitor_exceptions WHERE scope_kind = 'check'")
            ).scalars()
            assert list(left) == ["on-c1"]  # a check exception goes with its check
            assert (
                conn.execute(
                    text("SELECT enabled FROM monitor_exceptions WHERE id = 'on-c1'")
                ).scalar()
                is True
            )  # the server default

        command.downgrade(cfg, "e3a5c7e9f1b2")
        insp = inspect(engine)
        assert "monitor_exceptions" not in insp.get_table_names()
        assert "excluded" not in {c["name"] for c in insp.get_columns("monitor_object_state")}
        with engine.connect() as conn:
            back = [tuple(r) for r in conn.execute(select_old)]
            # Paired with the negatives: the object state keeps its row.
            assert conn.execute(text("SELECT count(*) FROM monitor_object_state")).scalar() == 1
        assert back == [
            (*row[:10], bool(row[10]), row[11]) for row in old_rows if row[0] != "once-srv1"
        ]

        command.upgrade(cfg, "f4b6d8a0c2e4")
        with engine.connect() as conn:
            again = conn.execute(
                text("SELECT id, scope_kind, origin, enabled FROM monitor_exceptions ORDER BY id")
            ).all()
        assert [tuple(r) for r in again] == [
            (row[0], "all" if row[1] is None else "server", "migration", bool(row[10]))
            for row in old_rows
            if row[0] != "once-srv1"
        ]


def test_the_rule_layer_upgrades_empty_and_downgrades(monkeypatch):
    # arch-monitoring-neu-p1d T5: the column starts NULL on every check (record_rule_layers
    # fills it at start-up); the downgrade drops only the column.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "rulelayer") as (cfg, engine):
        command.upgrade(cfg, "f4b6d8a0c2e4")  # just before the rule layer
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'probe', '{\"rules\": []}', '5m', 'critical')"
                )
            )

        command.upgrade(cfg, "b6d8f0a2c4e6")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_checks")}
        assert columns["rule_layer"]["nullable"] is True
        with engine.connect() as conn:
            assert conn.execute(text("SELECT rule_layer FROM monitor_checks")).all() == [(None,)]

        command.downgrade(cfg, "f4b6d8a0c2e4")
        assert "rule_layer" not in {
            c["name"] for c in inspect(engine).get_columns("monitor_checks")
        }
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id, config FROM monitor_checks")).all() == [
                ("c1", '{"rules": []}')
            ]


def test_object_exceptions_upgrade_and_downgrade_writes_back(monkeypatch):
    # arch-monitoring-neu-p1c T2 (R-1637): the upgrade adds the object columns and their
    # index only. The downgrade puts what stands back where the code before reads it: a
    # skip turns the column off, a no_rating its name into the check's list, with the
    # marks of a template check; then it drops the rows that code does not know.
    from alembic import command
    from sqlalchemy import inspect, text

    def checks(conn):
        rows = conn.execute(
            text("SELECT id, config, overridden_fields, enabled FROM monitor_checks ORDER BY id")
        ).all()
        return {
            r.id: (json.loads(r.config), json.loads(r.overridden_fields), r.enabled) for r in rows
        }

    with scratch_db(monkeypatch, "objexc") as (cfg, engine):
        command.upgrade(cfg, "c8e0a2b4d6f8")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_exceptions")}
        assert columns["object_kind"]["nullable"] and columns["object_pattern"]["nullable"]
        assert "ix_monitor_exceptions_object" in {
            i["name"] for i in inspect(engine).get_indexes("monitor_exceptions")
        }
        with engine.begin() as conn:
            for id, check_type, config, template in (
                ("disks", "smart_health", {"ignore_devices": ["/dev/sdz"]}, "tpl"),
                ("units", "service_process", {"ignore": "a.service, b.service"}, None),
                ("guests", "proxmox_backup", {}, None),
                ("tpl-off", "ping", {}, "tpl"),
                ("own-off", "ping", {}, None),
                ("was-off", "ping", {}, None),
            ):
                conn.execute(
                    text(
                        "INSERT INTO monitor_checks (id, name, check_type, config, interval,"
                        " severity, enabled, template_id, template_def_id)"
                        " VALUES (:id, :id, :type, :config, '5m', 'critical', true, :tpl, :tpl)"
                    ),
                    {"id": id, "type": check_type, "config": json.dumps(config), "tpl": template},
                )
            for id, scope, check_id, effect, kind, pattern, ended in (
                (
                    "e1",
                    "object",
                    "disks",
                    "no_rating",
                    "disk",
                    "/dev/bus/0 [[]megaraid_disk_00]",
                    False,
                ),
                ("e2", "object", "disks", "no_rating", "disk", "/dev/sdz", False),
                ("e3", "object", "units", "no_rating", "service", "nginx*", False),
                ("e4", "object", "guests", "no_rating", "guest-backup", "101", False),
                ("e5", "object", "guests", "no_rating", "guest-backup", "102", True),
                ("e6", "check", "tpl-off", "skip", None, None, False),
                ("e7", "check", "own-off", "skip", None, None, False),
                ("e8", "check", "was-off", "skip", None, None, True),
                ("e9", "check", "disks", "no_notify", None, None, False),
            ):
                conn.execute(
                    text(
                        "INSERT INTO monitor_exceptions (id, scope_kind, check_id, effect,"
                        " duration_kind, origin, object_kind, object_pattern, ended_at)"
                        " VALUES (:id, :scope, :check_id, :effect, 'permanent', 'api', :kind,"
                        " :pattern, CASE WHEN :ended THEN timezone('UTC', now()) END)"
                    ),
                    {
                        "id": id,
                        "scope": scope,
                        "check_id": check_id,
                        "effect": effect,
                        "kind": kind,
                        "pattern": pattern,
                        "ended": ended,
                    },
                )
            conn.execute(
                text(
                    "INSERT INTO monitor_seed_state (slug)"
                    " VALUES ('migration:exceptions-p1c'), ('linux-base')"
                )
            )

        command.downgrade(cfg, "b6d8f0a2c4e6")
        with engine.connect() as conn:
            assert checks(conn) == {
                "disks": (
                    {"ignore_devices": ["/dev/sdz", "/dev/bus/0 [megaraid_disk_00]"]},
                    ["config"],
                    True,
                ),
                "units": ({"ignore": ["a.service", "b.service", "nginx*"]}, [], True),
                "guests": ({"exclude_vmids": [101]}, [], True),
                "tpl-off": ({}, ["enabled"], False),
                "own-off": ({}, [], False),
                "was-off": ({}, [], True),
            }
            assert conn.execute(text("SELECT id FROM monitor_exceptions")).scalars().all() == ["e9"]
            assert conn.execute(text("SELECT slug FROM monitor_seed_state")).scalars().all() == [
                "linux-base"
            ]
        assert {"object_kind", "object_pattern"}.isdisjoint(
            c["name"] for c in inspect(engine).get_columns("monitor_exceptions")
        )
        assert "ix_monitor_exceptions_object" not in {
            i["name"] for i in inspect(engine).get_indexes("monitor_exceptions")
        }

        command.upgrade(cfg, "head")
        assert {"object_kind", "object_pattern"} <= {
            c["name"] for c in inspect(engine).get_columns("monitor_exceptions")
        }


def test_the_object_values_upgrade_empty_and_downgrade(monkeypatch):
    # arch-monitoring-neu-p2 T1 (R-1560): the column starts NULL on every state (the next
    # result of each check fills it); the downgrade drops only the column.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "objvalues") as (cfg, engine):
        command.upgrade(cfg, "c8e0a2b4d6f8")  # just before the object values
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'agent_resources', '{}', '5m', 'critical')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_states (check_id, status, details)"
                    " VALUES ('c1', 'ok', '{\"cpu\": 3}')"
                )
            )

        command.upgrade(cfg, "d0f2a4c6e8b0")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_states")}
        assert columns["object_values"]["nullable"] is True
        with engine.connect() as conn:
            assert conn.execute(text("SELECT object_values FROM monitor_states")).all() == [(None,)]

        command.downgrade(cfg, "c8e0a2b4d6f8")
        assert "object_values" not in {
            c["name"] for c in inspect(engine).get_columns("monitor_states")
        }
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT check_id, status, details FROM monitor_states")
            ).all() == [("c1", "ok", '{"cpu": 3}')]


def test_the_exception_scopes_upgrade_empty_and_downgrade_drops_what_the_code_before_misreads(
    monkeypatch,
):
    # arch-monitoring-neu-p2b T1 (R-1885, R-1826): the upgrade only adds; a row standing
    # before keeps every value and reads NULL in the new columns. The downgrade drops the
    # rows the code before would read wrongly (rule and tag scopes, a tag on a check type,
    # a bound or conditional exception, a timed no_rating) and keeps every other.
    from alembic import command
    from sqlalchemy import inspect, text

    new = (
        "rule_key",
        "tag",
        "bound_metric",
        "bound_value",
        "cond_check_id",
        "cond_object_key",
        "cond_field",
        "cond_value",
        "reviewed_at",
        "reviewed_by",
        "reviewed_by_id",
        "ended_reason",
    )

    def insert(conn, id, scope, effect, duration="permanent", **extra):
        cols = {
            "id": id,
            "scope_kind": scope,
            "effect": effect,
            "duration_kind": duration,
            "origin": "api",
            **extra,
        }
        conn.execute(
            text(
                f"INSERT INTO monitor_exceptions ({', '.join(cols)})"
                f" VALUES ({', '.join(':' + c for c in cols)})"
            ),
            cols,
        )

    with scratch_db(monkeypatch, "excscopes") as (cfg, engine):
        command.upgrade(cfg, "d0f2a4c6e8b0")  # just before the exception scopes
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'probe', '{}', '5m', 'critical')"
                )
            )
            insert(conn, "old", "check", "no_notify", "once", check_id="c1")
        before = None
        with engine.connect() as conn:
            before = conn.execute(text("SELECT * FROM monitor_exceptions")).mappings().one()

        command.upgrade(cfg, "a2c4e6f8b0d2")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_exceptions")}
        assert all(columns[n]["nullable"] is True for n in new)
        assert {c["name"] for c in inspect(engine).get_columns("monitor_server_tags")} == {
            "server_id",
            "tag",
        }
        assert inspect(engine).get_pk_constraint("monitor_server_tags")["constrained_columns"] == [
            "server_id",
            "tag",
        ]
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM monitor_exceptions")).mappings().one()
        assert {k: row[k] for k in before} == dict(before)
        assert all(row[n] is None for n in new)

        with engine.begin() as conn:
            conn.execute(text("INSERT INTO monitor_server_tags VALUES ('s1', 'prod')"))
            insert(conn, "rule", "rule", "no_rating", check_id="c1", rule_key="load")
            insert(conn, "tag", "tag", "no_notify", tag="prod")
            insert(conn, "typetag", "check_type", "no_notify", check_type="ping", tag="prod")
            insert(
                conn,
                "bound",
                "object",
                "no_rating",
                check_id="c1",
                object_kind="disk",
                object_pattern="sda",
                bound_metric="serial",
                bound_value='"X1"',
            )
            insert(
                conn,
                "cond",
                "server",
                "no_notify",
                server_id="s1",
                cond_check_id="c1",
                cond_object_key="s1/service/x",
                cond_field="status",
                cond_value="critical",
            )
            insert(
                conn,
                "timed",
                "object",
                "no_rating",
                "once",
                check_id="c1",
                object_kind="disk",
                object_pattern="sdb",
            )
            insert(
                conn,
                "plain",
                "object",
                "no_rating",
                check_id="c1",
                object_kind="disk",
                object_pattern="sdc",
                reviewed_by="admin",
            )
            insert(conn, "type", "check_type", "no_notify", check_type="ping")

        command.downgrade(cfg, "d0f2a4c6e8b0")
        assert "monitor_server_tags" not in inspect(engine).get_table_names()
        assert set(new).isdisjoint(
            c["name"] for c in inspect(engine).get_columns("monitor_exceptions")
        )
        with engine.connect() as conn:
            ids = conn.execute(text("SELECT id FROM monitor_exceptions ORDER BY id")).scalars()
            assert ids.all() == ["old", "plain", "type"]
            assert dict(
                conn.execute(text("SELECT * FROM monitor_exceptions WHERE id = 'old'"))
                .mappings()
                .one()
            ) == dict(before)

        command.upgrade(cfg, "head")
        assert set(new) <= {c["name"] for c in inspect(engine).get_columns("monitor_exceptions")}


def test_the_exception_dry_run_migrates_in_a_transaction_it_rolls_back(monkeypatch):
    # arch-monitoring-neu-p1c T11 (R-1637): the dry run upgrades the schema and migrates
    # as the start does, in one transaction on the given database, and rolls it back:
    # version, schema and data stay as they were, the report names what would change.
    from alembic import command
    from sqlalchemy import inspect, text

    from app.exception_migration import dry_run

    def snapshot(conn):
        return (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all(),
            conn.execute(
                text("SELECT id, config, overridden_fields, enabled FROM monitor_checks")
            ).all(),
            conn.execute(text("SELECT count(*) FROM monitor_exceptions")).scalar(),
            conn.execute(text("SELECT slug FROM monitor_seed_state ORDER BY slug")).all(),
        )

    with scratch_db(monkeypatch, "dryrun") as (cfg, engine):
        command.upgrade(cfg, "b6d8f0a2c4e6")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval,"
                    " severity, enabled) VALUES ('disks', 'disks', 'smart_health', :config,"
                    " '5m', 'critical', false)"
                ),
                {"config": json.dumps({"ignore_devices": ["/dev/sdb"]})},
            )
        with engine.connect() as conn:
            before = snapshot(conn)

        result = dry_run(bind=engine)

        assert result == {
            "migrated": False,
            "checks": [
                {
                    "check_id": "disks",
                    "name": "disks",
                    "server_id": None,
                    "skip": True,
                    "enabled": [False, True],
                    "exceptions": [{"kind": "disk", "pattern": "/dev/sdb", "unstable": True}],
                    "fallback": False,
                    "config": {"ignore_devices": [["/dev/sdb"], []]},
                }
            ],
        }
        with engine.connect() as conn:
            assert snapshot(conn) == before
        assert "object_kind" not in {
            c["name"] for c in inspect(engine).get_columns("monitor_exceptions")
        }

        # Nothing of the dry run is left in the way of the real upgrade.
        command.upgrade(cfg, "head")
        assert dry_run(bind=engine)["migrated"] is False


def test_template_unique_keeps_the_oldest_duplicate_then_refuses_a_new_one(monkeypatch):
    # kern-monitoring-67 T1 (R-2003): a sync race left two rows for one template,
    # server and definition. The migration keeps the oldest, leaves hand-made rows
    # and other servers alone, then adds the constraint.
    from alembic import command
    from sqlalchemy import exc, inspect, text

    check = text(
        "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity,"
        " server_id, template_id, template_def_id, created_at)"
        " VALUES (:id, 'C', 'ping', '{}', '5m', 'critical', :srv, :tpl, :d, :at)"
    )
    rule = text(
        "INSERT INTO monitor_alert_rules (id, name, channel, channel_config,"
        " match_server_id, template_id, template_def_id, created_at)"
        " VALUES (:id, 'R', 'email', '{}', :srv, :tpl, :d, :at)"
    )
    rows = [
        ("old", "s1", "t1", "ping", "2026-01-01"),
        ("new", "s1", "t1", "ping", "2026-02-01"),
        ("other-srv", "s2", "t1", "ping", "2026-02-01"),
        ("hand-1", "s1", None, None, "2026-01-01"),
        ("hand-2", "s1", None, None, "2026-02-01"),
    ]
    with scratch_db(monkeypatch, "tplunique") as (cfg, engine):
        command.upgrade(cfg, "a2c4e6f8b0d2")  # just before the constraint migration
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_templates (id, name, check_definitions, alert_definitions)"
                    " VALUES ('t1', 'T', '[]', '[]')"
                )
            )
            for rid, srv, tpl, d, at in rows:
                conn.execute(check, {"id": rid, "srv": srv, "tpl": tpl, "d": d, "at": at})
                conn.execute(rule, {"id": rid, "srv": srv, "tpl": tpl, "d": d, "at": at})
        command.upgrade(cfg, "b3d5f7a9c1e4")
        kept = {"old", "other-srv", "hand-1", "hand-2"}
        with engine.connect() as conn:
            for table in ("monitor_checks", "monitor_alert_rules"):
                ids = {r[0] for r in conn.execute(text(f"SELECT id FROM {table}"))}
                assert ids == kept, table
        with pytest.raises(exc.IntegrityError), engine.begin() as conn:
            conn.execute(
                check, {"id": "again", "srv": "s1", "tpl": "t1", "d": "ping", "at": "2026-03-01"}
            )
        with pytest.raises(exc.IntegrityError), engine.begin() as conn:
            conn.execute(
                rule, {"id": "again", "srv": "s1", "tpl": "t1", "d": "ping", "at": "2026-03-01"}
            )

        command.downgrade(cfg, "a2c4e6f8b0d2")
        insp = inspect(engine)
        names = {u["name"] for u in insp.get_unique_constraints("monitor_checks")}
        names |= {u["name"] for u in insp.get_unique_constraints("monitor_alert_rules")}
        assert not names & {"uq_check_template_server_def", "uq_rule_template_server_def"}
        with engine.begin() as conn:
            conn.execute(
                check, {"id": "again", "srv": "s1", "tpl": "t1", "d": "ping", "at": "2026-03-01"}
            )


def test_the_rule_overrides_and_raw_status_downgrade_and_come_back(monkeypatch):
    # R-2007, R-2549: the downgrade drops the overridden fields, the rule tombstones and the
    # raw status and nothing else; going up again starts them empty.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "ruleoverrides") as (cfg, engine):
        command.upgrade(cfg, "c4e6a8b0d2f5")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_templates (id, name, check_definitions,"
                    " alert_definitions) VALUES ('t1', 'T', '[]', '[]')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_alert_rules (id, name, channel, channel_config,"
                    " overridden_fields) VALUES ('r1', 'R', 'webhook', '{}', '[\"channel\"]')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_alert_rule_tombstones (id, template_id, server_id,"
                    " def_id) VALUES ('x1', 't1', 's1', 'down')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'ping', '{}', '5m', 'critical')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO monitor_states (check_id, status, last_raw_status)"
                    " VALUES ('c1', 'warning', 'critical')"
                )
            )

        command.downgrade(cfg, "b3d5f7a9c1e4")
        insp = inspect(engine)
        assert not insp.has_table("monitor_alert_rule_tombstones")
        assert "overridden_fields" not in {
            c["name"] for c in insp.get_columns("monitor_alert_rules")
        }
        assert "last_raw_status" not in {c["name"] for c in insp.get_columns("monitor_states")}
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT id, name, channel FROM monitor_alert_rules")
            ).all() == [("r1", "R", "webhook")]
            assert conn.execute(text("SELECT id FROM monitor_templates")).all() == [("t1",)]
            assert conn.execute(text("SELECT check_id, status FROM monitor_states")).all() == [
                ("c1", "warning")
            ]

        command.upgrade(cfg, "c4e6a8b0d2f5")
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT overridden_fields FROM monitor_alert_rules")
            ).all() == [("[]",)]
            assert conn.execute(text("SELECT last_raw_status FROM monitor_states")).all() == [
                (None,)
            ]
            assert (
                conn.execute(text("SELECT count(*) FROM monitor_alert_rule_tombstones")).scalar()
                == 0
            )


def test_the_stage_count_upgrades_to_zero_and_downgrades(monkeypatch):
    # R-2013: existing states start at 0 (their last_raw_status is NULL, so the first result
    # goes through as before); the downgrade drops only the column.
    from alembic import command
    from sqlalchemy import inspect, text

    with scratch_db(monkeypatch, "stagecount") as (cfg, engine):
        command.upgrade(cfg, "c4e6a8b0d2f5")  # just before the stage count
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'ping', '{}', '5m', 'critical')"
                )
            )
            conn.execute(
                text("INSERT INTO monitor_states (check_id, status) VALUES ('c1', 'warning')")
            )

        command.upgrade(cfg, "d5f7a9c1e3b6")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_states")}
        assert columns["stage_count"]["nullable"] is False
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT stage_count, last_raw_status FROM monitor_states")
            ).all() == [(0, None)]

        command.downgrade(cfg, "c4e6a8b0d2f5")
        assert "stage_count" not in {
            c["name"] for c in inspect(engine).get_columns("monitor_states")
        }
        with engine.connect() as conn:
            assert conn.execute(text("SELECT check_id, status FROM monitor_states")).all() == [
                ("c1", "warning")
            ]


def test_the_cluster_of_an_exception_upgrades_to_none_and_downgrades(monkeypatch):
    # R-1535: existing exceptions name no cluster; the downgrade ends the rows of the scope
    # the code before does not know, then drops the column.
    from alembic import command
    from sqlalchemy import inspect, text

    def insert(conn, id, scope, **extra):
        cols = {
            "id": id,
            "scope_kind": scope,
            "effect": "no_rating",
            "duration_kind": "permanent",
            "origin": "api",
            "object_kind": "guest-backup",
            "object_pattern": "101",
            **extra,
        }
        conn.execute(
            text(
                f"INSERT INTO monitor_exceptions ({', '.join(cols)})"
                f" VALUES ({', '.join(':' + c for c in cols)})"
            ),
            cols,
        )

    with scratch_db(monkeypatch, "exccluster") as (cfg, engine):
        command.upgrade(cfg, "d5f7a9c1e3b6")  # just before the cluster scope
        with engine.begin() as conn:
            insert(conn, "e-object", "object")

        command.upgrade(cfg, "e7a9c1d3f5b8")
        columns = {c["name"]: c for c in inspect(engine).get_columns("monitor_exceptions")}
        assert columns["cluster"]["nullable"] is True
        with engine.begin() as conn:
            insert(conn, "e-cluster", "cluster", cluster="pve")
            assert conn.execute(
                text("SELECT id, cluster FROM monitor_exceptions ORDER BY id")
            ).all() == [("e-cluster", "pve"), ("e-object", None)]

        command.downgrade(cfg, "d5f7a9c1e3b6")
        assert "cluster" not in {
            c["name"] for c in inspect(engine).get_columns("monitor_exceptions")
        }
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id, scope_kind FROM monitor_exceptions")).all() == [
                ("e-object", "object")
            ]


def test_the_matrix_columns_upgrade_to_none_and_the_downgrade_ends_the_new_forms(monkeypatch):
    # R-1903: existing checks and states carry no mark; the downgrade deletes the exceptions
    # the code before does not know and keeps every other one.
    from alembic import command
    from sqlalchemy import inspect, text

    timed = ("permanent", "once")
    known = {
        ("skip", "check", "permanent"),
        *(("no_rating", s, d) for s in ("object", "rule", "cluster") for d in timed),
        *(
            ("no_notify", s, d)
            for s in ("check", "check_type", "server", "tag", "all")
            for d in timed
        ),
    }
    new = {
        ("skip", "check", "once"),
        *(("skip", s, d) for s in ("object", "check_type", "server", "tag") for d in timed),
        *(("no_rating", s, d) for s in ("check", "check_type", "server", "tag") for d in timed),
        *(("no_notify", s, d) for s in ("object", "rule") for d in timed),
    }

    def rows(conn):
        query = text("SELECT effect, scope_kind, duration_kind FROM monitor_exceptions")
        return {tuple(row) for row in conn.execute(query)}

    with scratch_db(monkeypatch, "excmatrix") as (cfg, engine):
        command.upgrade(cfg, "e7a9c1d3f5b8")  # just before the matrix
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO monitor_checks (id, name, check_type, config, interval, severity)"
                    " VALUES ('c1', 'C', 'ping', '{}', '5m', 'critical')"
                )
            )
            conn.execute(text("INSERT INTO monitor_states (check_id, status) VALUES ('c1', 'ok')"))

        command.upgrade(cfg, "a9c1e3d5f7b0")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT skipped_by FROM monitor_checks")).all() == [(None,)]
            assert conn.execute(text("SELECT reporting FROM monitor_states")).all() == [(None,)]
            for i, (effect, scope, duration) in enumerate(sorted(known | new)):
                conn.execute(
                    text(
                        "INSERT INTO monitor_exceptions"
                        " (id, scope_kind, effect, duration_kind, origin)"
                        " VALUES (:id, :scope, :effect, :duration, 'api')"
                    ),
                    {"id": f"e{i}", "scope": scope, "effect": effect, "duration": duration},
                )
            assert rows(conn) == known | new

        command.downgrade(cfg, "e7a9c1d3f5b8")
        insp = inspect(engine)
        assert "skipped_by" not in {c["name"] for c in insp.get_columns("monitor_checks")}
        assert "reporting" not in {c["name"] for c in insp.get_columns("monitor_states")}
        with engine.connect() as conn:
            assert rows(conn) == known
            assert conn.execute(text("SELECT check_id, status FROM monitor_states")).all() == [
                ("c1", "ok")
            ]
