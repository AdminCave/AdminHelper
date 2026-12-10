# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""notification targets sealed: ntfy/webhook URLs and outbox addresses

Revision ID: c4e6a8b0d2f4
Revises: 5fd798499b04
Create Date: 2026-12-10

The ntfy and webhook URLs of a person carry their credentials, and every outbox entry
holds a copy of its target. The upgrade seals them with app.core.secretbox under the
current SECRET_KEY (the purpose is the new column's name) and drops the plain columns.
The downgrade opens them again; a value that does not open under the SECRET_KEY of the
downgrade is gone: a person's URL becomes NULL, an outbox entry is deleted (its
address may not be NULL).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core import secretbox

# revision identifiers, used by Alembic.
revision: str = "c4e6a8b0d2f4"
down_revision: str | Sequence[str] | None = "5fd798499b04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, key column, plain column, sealed column, plain type, plain nullable)
_TARGETS = (
    ("notification_settings", "user_id", "ntfy_url", "ntfy_url_enc", sa.Text(), True),
    ("notification_settings", "user_id", "webhook_url", "webhook_url_enc", sa.Text(), True),
    ("notification_outbox", "id", "address", "address_enc", sa.String(), False),
)


def upgrade() -> None:
    conn = op.get_bind()
    for table, key, plain, sealed, _type, nullable in _TARGETS:
        op.add_column(table, sa.Column(sealed, sa.LargeBinary(), nullable=True))
        rows = conn.execute(
            sa.text(f"SELECT {key}, {plain} FROM {table} WHERE {plain} IS NOT NULL")
        ).all()
        if rows:
            conn.execute(
                sa.text(f"UPDATE {table} SET {sealed} = :v WHERE {key} = :k"),
                [{"k": k, "v": secretbox.seal(v, sealed)} for k, v in rows],
            )
        op.drop_column(table, plain)
        if not nullable:
            op.alter_column(table, sealed, nullable=False)


def downgrade() -> None:
    conn = op.get_bind()
    for table, key, plain, sealed, type_, nullable in _TARGETS:
        op.add_column(table, sa.Column(plain, type_, nullable=True))
        rows = conn.execute(
            sa.text(f"SELECT {key}, {sealed} FROM {table} WHERE {sealed} IS NOT NULL")
        ).all()
        opened = [(k, secretbox.unseal(bytes(v), sealed)) for k, v in rows]
        kept = [{"k": k, "v": v} for k, v in opened if v is not None]
        if kept:
            conn.execute(sa.text(f"UPDATE {table} SET {plain} = :v WHERE {key} = :k"), kept)
        if not nullable:
            conn.execute(sa.text(f"DELETE FROM {table} WHERE {plain} IS NULL"))
            op.alter_column(table, plain, nullable=False)
        op.drop_column(table, sealed)
