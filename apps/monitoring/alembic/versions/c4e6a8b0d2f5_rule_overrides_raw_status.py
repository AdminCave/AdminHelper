# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""template rule overrides and tombstones, raw status of a check

Revision ID: c4e6a8b0d2f5
Revises: b3d5f7a9c1e4
Create Date: 2026-12-23

R-2007: ``monitor_alert_rules.overridden_fields`` lists the fields a user changed on
a template alert rule, so the template sync keeps them; until now the sync wrote
every field, so existing rules start with ``[]``. ``monitor_alert_rule_tombstones``
records a deleted template rule per (template, server, def_id) so the sync does not
create it again. R-2013: ``monitor_states.last_raw_status`` is the undamped result of
the last run, so the damping counts each non-OK level on its own. Additive: the
downgrade drops it all and the old behaviour returns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e6a8b0d2f5"
down_revision: str | Sequence[str] | None = "b3d5f7a9c1e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "monitor_alert_rules",
        sa.Column("overridden_fields", sa.Text(), nullable=False, server_default="[]"),
    )
    op.create_table(
        "monitor_alert_rule_tombstones",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("template_id", sa.String(), nullable=False),
        sa.Column("server_id", sa.String(), nullable=False),
        sa.Column("def_id", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["template_id"], ["monitor_templates.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "template_id", "server_id", "def_id", name="uq_rule_tombstone_template_server_def"
        ),
    )
    op.create_index(
        op.f("ix_monitor_alert_rule_tombstones_server_id"),
        "monitor_alert_rule_tombstones",
        ["server_id"],
    )
    op.add_column("monitor_states", sa.Column("last_raw_status", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("monitor_states", "last_raw_status")
    op.drop_index(
        op.f("ix_monitor_alert_rule_tombstones_server_id"),
        table_name="monitor_alert_rule_tombstones",
    )
    op.drop_table("monitor_alert_rule_tombstones")
    op.drop_column("monitor_alert_rules", "overridden_fields")
