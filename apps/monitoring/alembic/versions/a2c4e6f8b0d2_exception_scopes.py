# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""exception scopes: rule, tag, bound and conditional exceptions, review marks

Revision ID: a2c4e6f8b0d2
Revises: d0f2a4c6e8b0
Create Date: 2026-11-30

The columns of the scopes rule and tag, of exceptions bound to a value or applying under
a condition, of the review mark and of the reason the system ended one, plus the tags of
each server as the inventory has them (docs/features/arch-monitoring-neu-p2b.md, R-1885,
R-1826). The upgrade only adds: every row keeps what it had and the next tag sync fills
monitor_server_tags.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2c4e6f8b0d2"
down_revision: str | Sequence[str] | None = "d0f2a4c6e8b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("rule_key", sa.String(100)),
    ("tag", sa.String(100)),
    ("bound_metric", sa.String(100)),
    ("bound_value", sa.Text()),
    ("cond_check_id", sa.String()),
    ("cond_object_key", sa.String(200)),
    ("cond_field", sa.String(100)),
    ("cond_value", sa.String(200)),
    ("reviewed_at", sa.DateTime()),
    ("reviewed_by", sa.String()),
    ("reviewed_by_id", sa.String()),
    ("ended_reason", sa.String(40)),
)


def upgrade() -> None:
    for name, type_ in _COLUMNS:
        op.add_column("monitor_exceptions", sa.Column(name, type_, nullable=True))
    op.create_table(
        "monitor_server_tags",
        sa.Column("server_id", sa.String(), nullable=False),
        sa.Column("tag", sa.String(100), nullable=False),
        sa.PrimaryKeyConstraint("server_id", "tag"),
    )
    op.create_index(op.f("ix_monitor_server_tags_tag"), "monitor_server_tags", ["tag"])


def downgrade() -> None:
    # The code before reads a bound or conditional exception as a plain one, a tag on a
    # check type not at all (so it would cover every server) and a timed no_rating as
    # never applying: it would rate, mute or list them wrongly. Those rows go, like the
    # rows of a scope it does not know.
    op.execute(
        "DELETE FROM monitor_exceptions"
        " WHERE scope_kind IN ('rule', 'tag')"
        " OR tag IS NOT NULL"
        " OR bound_metric IS NOT NULL"
        " OR cond_object_key IS NOT NULL"
        " OR (effect = 'no_rating' AND duration_kind <> 'permanent')"
    )
    op.drop_index(op.f("ix_monitor_server_tags_tag"), table_name="monitor_server_tags")
    op.drop_table("monitor_server_tags")
    for name, _type in reversed(_COLUMNS):
        op.drop_column("monitor_exceptions", name)
