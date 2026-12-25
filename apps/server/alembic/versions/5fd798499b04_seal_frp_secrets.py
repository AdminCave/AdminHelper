# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""seal_frp_secrets: the FRP auth token, dashboard password and STCP secrets are sealed

Revision ID: 5fd798499b04
Revises: 6a4e9feea1c5
Create Date: 2026-12-10

The three columns now hold the text form of app.core.secretbox (R-2000): the model type
SealedString seals on write and opens on read. The upgrade seals every stored value that
is not sealed yet, the downgrade opens them again. The columns keep their type. A value
the downgrade cannot open (another SECRET_KEY) stops it: a plain empty value in its place
would hand frps or a visitor a wrong secret.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core import secretbox

# revision identifiers, used by Alembic.
revision: str = "5fd798499b04"
down_revision: str | Sequence[str] | None = "6a4e9feea1c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column); the purpose of each value is "table.column", as in frp/models.py.
_COLUMNS = (
    ("frp_server_config", "auth_token"),
    ("frp_server_config", "dashboard_password"),
    ("frp_tunnels", "secret_key"),
)


def _rewrite(change) -> None:
    conn = op.get_bind()
    for table, column in _COLUMNS:
        rows = conn.execute(
            sa.text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL")
        ).fetchall()
        for row_id, value in rows:
            new = change(value, f"{table}.{column}")
            if new != value:
                conn.execute(
                    sa.text(f"UPDATE {table} SET {column} = :value WHERE id = :id"),
                    {"value": new, "id": row_id},
                )


def _sealed(value: str, purpose: str) -> str:
    # Sealed already when it opens here: a second run leaves it, while a plain value that
    # only looks like the text form is still sealed.
    try:
        secretbox.unseal_text(value, purpose)
        return value
    except secretbox.SealedValueError:
        return secretbox.seal_text(value, purpose)


def upgrade() -> None:
    _rewrite(_sealed)


def downgrade() -> None:
    _rewrite(
        lambda value, purpose: (
            secretbox.unseal_text(value, purpose) if secretbox.is_sealed_text(value) else value
        )
    )
