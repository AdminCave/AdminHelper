# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""template objects unique per (template, server, def_id)

Revision ID: b3d5f7a9c1e4
Revises: a2c4e6f8b0d2
Create Date: 2026-12-23

Two template syncs at once could create the same template check or alert rule twice;
the next sync looked after one of them and left the other an orphan that counted twice
(R-2003). The upgrade keeps the oldest row of each group (created_at, then id) and
deletes the others, their state, log and objects with them through ON DELETE CASCADE;
then it adds the constraints, which would fail on a duplicate. Rows without a template
(NULL) stay free. The downgrade drops the constraints; the deleted duplicates stay gone.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3d5f7a9c1e4"
down_revision: str | Sequence[str] | None = "a2c4e6f8b0d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, server column, constraint name)
_TABLES = (
    ("monitor_checks", "server_id", "uq_check_template_server_def"),
    ("monitor_alert_rules", "match_server_id", "uq_rule_template_server_def"),
)


def upgrade() -> None:
    for table, server_col, name in _TABLES:
        op.execute(
            f"DELETE FROM {table} WHERE id IN ("
            f" SELECT id FROM ("
            f"  SELECT id, row_number() OVER ("
            f"   PARTITION BY template_id, {server_col}, template_def_id"
            f"   ORDER BY created_at NULLS LAST, id"
            f"  ) AS n FROM {table}"
            f"  WHERE template_id IS NOT NULL AND {server_col} IS NOT NULL"
            f"   AND template_def_id IS NOT NULL"
            f" ) ranked WHERE n > 1)"
        )
        op.create_unique_constraint(name, table, ["template_id", server_col, "template_def_id"])


def downgrade() -> None:
    for table, _server_col, name in reversed(_TABLES):
        op.drop_constraint(name, table, type_="unique")
