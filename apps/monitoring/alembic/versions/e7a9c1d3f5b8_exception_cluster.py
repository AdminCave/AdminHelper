# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""cluster scope of an exception

Revision ID: e7a9c1d3f5b8
Revises: d5f7a9c1e3b6
Create Date: 2026-12-25

R-1535: ``monitor_exceptions.cluster`` names the cluster whose guest backups an exception
of scope_kind cluster takes out of the rating, on every node of it (ADR 0004 §7). Existing
rows read NULL. Additive: the downgrade deletes the rows of that scope first, which the
code before does not know and would list as exceptions that do nothing, then drops the
column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7a9c1d3f5b8"
down_revision: str | Sequence[str] | None = "d5f7a9c1e3b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("monitor_exceptions", sa.Column("cluster", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM monitor_exceptions WHERE scope_kind = 'cluster'")
    op.drop_column("monitor_exceptions", "cluster")
