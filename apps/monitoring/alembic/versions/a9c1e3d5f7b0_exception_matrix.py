# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""every effect of an exception on every scope it makes sense for

Revision ID: a9c1e3d5f7b0
Revises: e7a9c1d3f5b8
Create Date: 2026-12-29

R-1903: ``monitor_checks.skipped_by`` names the timed or wide skip that keeps a check from
running now, ``monitor_states.reporting`` holds what the check reports while an exception
mutes some of its objects or rules (docs/features/arch-monitoring-neu-p2b-matrix.md).
Existing rows read NULL. Additive: the downgrade deletes first the exceptions the code
before does not know, which it would list as active and not apply, then drops the columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a9c1e3d5f7b0"
down_revision: str | Sequence[str] | None = "e7a9c1d3f5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("monitor_checks", sa.Column("skipped_by", sa.String(), nullable=True))
    op.add_column("monitor_states", sa.Column("reporting", sa.Text(), nullable=True))


def downgrade() -> None:
    op.execute(
        "DELETE FROM monitor_exceptions WHERE"
        " (effect = 'skip' AND NOT (scope_kind = 'check' AND duration_kind = 'permanent'))"
        " OR (effect = 'no_rating' AND scope_kind IN ('check', 'check_type', 'server', 'tag'))"
        " OR (effect = 'no_notify' AND scope_kind IN ('object', 'rule'))"
    )
    op.drop_column("monitor_states", "reporting")
    op.drop_column("monitor_checks", "skipped_by")
