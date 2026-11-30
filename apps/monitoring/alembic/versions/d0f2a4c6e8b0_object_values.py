# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""object values: metrics and attributes of a check's objects

Revision ID: d0f2a4c6e8b0
Revises: c8e0a2b4d6f8
Create Date: 2026-11-30

The metrics and attributes the objects of a check carried at its last result
(docs/features/arch-monitoring-neu-p2.md, R-1560). The column only: the next result of
each check fills it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d0f2a4c6e8b0"
down_revision: str | Sequence[str] | None = "c8e0a2b4d6f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("monitor_states", sa.Column("object_values", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("monitor_states", "object_values")
