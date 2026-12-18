# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Convention 4.130 (alembic/env.py), held by a test (R-2123): from revision 3e3ef2aa9214 on, an
index on a growing table (audit_log, notification) is created CONCURRENTLY inside an
autocommit block. A plain CREATE INDEX blocks every writer for the whole build. Older
revisions predate the test and stay as they are."""

import ast
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

_SERVER_DIR = Path(__file__).resolve().parents[1]
_FIRST = "3e3ef2aa9214"
_GROWING = {"audit_log", "notification"}


def _violations(source: str) -> list[str]:
    """Each op.create_index on a growing table that is not concurrent inside an
    autocommit_block, as 'line N: table'."""
    found: list[str] = []

    def visit(node: ast.AST, in_block: bool) -> None:
        if isinstance(node, ast.With):
            in_block = in_block or any(
                isinstance(item.context_expr, ast.Call)
                and isinstance(item.context_expr.func, ast.Attribute)
                and item.context_expr.func.attr == "autocommit_block"
                for item in node.items
            )
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_index"
        ):
            table = node.args[1] if len(node.args) > 1 else None
            for kw in node.keywords:
                if kw.arg == "table_name":
                    table = kw.value
            name = table.value if isinstance(table, ast.Constant) else None
            concurrent = any(
                kw.arg == "postgresql_concurrently"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            )
            # A table the checker cannot read (a variable) counts as growing.
            if (name is None or name in _GROWING) and not (concurrent and in_block):
                found.append(f"line {node.lineno}: {name or ast.unparse(table)}")
        for child in ast.iter_child_nodes(node):
            visit(child, in_block)

    visit(ast.parse(source), False)
    return found


def _revisions_from_first():
    cfg = Config(str(_SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_DIR / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    newer = []
    # walk_revisions goes from the head down to base.
    for revision in script.walk_revisions():
        newer.append(revision)
        if revision.revision == _FIRST:
            return newer
    raise AssertionError(f"revision {_FIRST} is not in the chain")


def test_new_revisions_index_growing_tables_concurrently():
    revisions = _revisions_from_first()
    bad = {r.revision: v for r in revisions if (v := _violations(Path(r.path).read_text()))}
    assert bad == {}, bad


_PLAIN = """
def upgrade():
    op.create_index("ix_notification_x", "notification", ["x"])
"""

_OUTSIDE = """
def upgrade():
    op.create_index("ix_audit_log_x", "audit_log", ["x"], postgresql_concurrently=True)
"""

_KEYWORD = """
def upgrade():
    with op.get_context().autocommit_block():
        op.create_index("ix_audit_log_x", table_name="audit_log", columns=["x"])
"""

_RIGHT = """
def upgrade():
    op.create_index("ix_users_x", "users", ["x"])
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_notification_x", "notification", ["x"], postgresql_concurrently=True
        )
"""


def test_the_checker_refuses_an_invented_plain_index():
    assert _violations(_PLAIN) == ["line 3: notification"]
    assert _violations(_OUTSIDE) == ["line 3: audit_log"]
    assert _violations(_KEYWORD) == ["line 4: audit_log"]
    assert _violations(_RIGHT) == []
