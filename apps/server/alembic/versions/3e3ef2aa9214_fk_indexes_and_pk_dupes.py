# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""fk indexes and pk dupes: index five foreign keys, drop two copies of a primary key

Revision ID: 3e3ef2aa9214
Revises: c4e6a8b0d2f4
Create Date: 2026-12-14

Postgres does not index a foreign key column: deleting a user or a server scanned
notification_incident, notification_incident_event, connection_sessions and user_servers
for the rows to set NULL or delete. ix_users_id and ix_api_keys_id duplicate the index of
the primary key and only cost writes.

notification_incident_event grows with every event, so its index is built CONCURRENTLY
as convention 4.130 (alembic/env.py) asks for a growing table.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3e3ef2aa9214"
down_revision: str | Sequence[str] | None = "c4e6a8b0d2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # First, while nothing of this revision is done: autocommit_block commits the open
    # transaction of the run, so whatever stood before it here would stay applied without
    # the version stamp if the build below fails. A failed concurrent build leaves an
    # INVALID index of the same name behind, which the drop clears for the next attempt.
    with op.get_context().autocommit_block():
        op.drop_index(
            op.f("ix_notification_incident_event_actor_id"),
            table_name="notification_incident_event",
            postgresql_concurrently=True,
            if_exists=True,
        )
        op.create_index(
            op.f("ix_notification_incident_event_actor_id"),
            "notification_incident_event",
            ["actor_id"],
            unique=False,
            postgresql_concurrently=True,
        )
    op.create_index(
        op.f("ix_notification_incident_acked_by"), "notification_incident", ["acked_by"]
    )
    op.create_index(
        op.f("ix_notification_incident_resolved_by"), "notification_incident", ["resolved_by"]
    )
    op.create_index(op.f("ix_connection_sessions_user_id"), "connection_sessions", ["user_id"])
    op.create_index(op.f("ix_user_servers_server_id"), "user_servers", ["server_id"])
    op.drop_index(op.f("ix_users_id"), table_name="users")
    op.drop_index(op.f("ix_api_keys_id"), table_name="api_keys")


def downgrade() -> None:
    # First for the same reason as in upgrade; if_exists lets a repeated attempt pass.
    with op.get_context().autocommit_block():
        op.drop_index(
            op.f("ix_notification_incident_event_actor_id"),
            table_name="notification_incident_event",
            postgresql_concurrently=True,
            if_exists=True,
        )
    op.create_index(op.f("ix_api_keys_id"), "api_keys", ["id"], unique=False)
    op.create_index(op.f("ix_users_id"), "users", ["id"], unique=False)
    op.drop_index(op.f("ix_user_servers_server_id"), table_name="user_servers")
    op.drop_index(op.f("ix_connection_sessions_user_id"), table_name="connection_sessions")
    op.drop_index(op.f("ix_notification_incident_resolved_by"), table_name="notification_incident")
    op.drop_index(op.f("ix_notification_incident_acked_by"), table_name="notification_incident")
