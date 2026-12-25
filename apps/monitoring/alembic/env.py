# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Alembic env.py — reads DATABASE_URL from app.core.config, imports all
models so autogenerate sees the full Base.metadata."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text
from sqlalchemy.engine import Connection

# All tables are defined in app/models.py — a single import is enough.
import app.models  # noqa: F401

# App imports — must come before target_metadata.
from app.core.config import DATABASE_URL
from app.core.database import Base

config = context.config

# Set DATABASE_URL from app config (overrides sqlalchemy.url from alembic.ini)
config.set_main_option("sqlalchemy.url", DATABASE_URL)

# Logging
if config.config_file_name is not None:
    # disable_existing_loggers=False: the default (True) deactivates every already-created logger not
    # named in alembic.ini — including the app's own loggers (monitor.*, ah_common.ssrf) — so running a
    # migration after the app is imported silently kills that logger for the rest of the process. In
    # tests that surfaced as a lost caplog assertion; in a combined "migrate then serve" process it
    # would drop real log lines. The server copy has passed False since the audit; this one had not.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# Advisory-lock key for the migration run. DISTINCT from the server's (0xAD314B): both services
# share one Postgres cluster (separate DBs adminhelper / adminhelper_monitor) and advisory locks
# are cluster-wide, so a shared key would needlessly serialize server vs monitoring migrations.
_MIGRATION_LOCK = 0xAD314C


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # A caller that hands in its connection (config.attributes["connection"], the Alembic
    # cookbook's "Sharing a Connection") owns the transaction: the dry run of
    # app.exception_migration migrates inside its own and rolls it back. Neither the
    # advisory lock below nor a commit, both of which would end that transaction;
    # begin_transaction() adds none inside one the connection already has. Only a
    # Connection: pytest-alembic puts an Engine under the same key, and that goes the
    # usual way below.
    shared = config.attributes.get("connection")
    if isinstance(shared, Connection):
        context.configure(
            connection=shared,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        hide_parameters=True,  # as make_engine (ah_common/database.py)
    )

    with connectable.connect() as connection:
        # Serialize concurrent migration runs (scaled replicas / rolling update): a session-level
        # advisory lock makes the second starter block here until the first releases it, instead
        # of both reading the same alembic_version and racing into a DuplicateTable/unique
        # violation. commit() ends the autobegun transaction so Alembic owns its own; the
        # session-level lock survives it and is released explicitly in finally — reliably even for
        # a no-op run (4.61).
        connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _MIGRATION_LOCK})
        connection.commit()
        try:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )

            with context.begin_transaction():
                context.run_migrations()
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _MIGRATION_LOCK})
            connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
