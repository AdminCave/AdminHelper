# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""stage count of a check state

Revision ID: d5f7a9c1e3b6
Revises: c4e6a8b0d2f5
Create Date: 2026-12-23

R-2013: ``monitor_states.stage_count`` counts the non-OK results of one stage in a row
(``last_raw_status`` holds the stage), so a change of stage of a problem in effect is
damped on its own. Existing states start at 0; their ``last_raw_status`` is NULL, and
their first result goes through as before. Additive: the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5f7a9c1e3b6"
down_revision: str | Sequence[str] | None = "c4e6a8b0d2f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "monitor_states",
        sa.Column("stage_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("monitor_states", "stage_count")
