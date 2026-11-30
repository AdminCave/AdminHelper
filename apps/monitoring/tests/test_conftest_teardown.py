# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The drop of the unit database at the end of the run (R-1850): a backend the test user
may not end makes DROP DATABASE ... WITH (FORCE) fail for a moment, the drop tries again."""

import pytest
from sqlalchemy.exc import ProgrammingError

from . import _helpers
from ._helpers import drop_database


class _Orig(Exception):
    def __init__(self, sqlstate):
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


class _Conn:
    def __init__(self, fails, sqlstate="42501"):
        self.fails, self.sqlstate, self.statements = fails, sqlstate, []

    def execute(self, stmt):
        self.statements.append(str(stmt))
        if len(self.statements) <= self.fails:
            raise ProgrammingError(str(stmt), {}, _Orig(self.sqlstate))


def test_a_backend_it_may_not_end_makes_it_try_again():
    conn = _Conn(fails=1)
    drop_database(conn, "x_mon_unit", wait=0)
    assert conn.statements == ['DROP DATABASE IF EXISTS "x_mon_unit" WITH (FORCE)'] * 2


def test_it_gives_up_with_the_error_after_the_last_attempt():
    conn = _Conn(fails=99)
    with pytest.raises(ProgrammingError):
        drop_database(conn, "x_mon_unit", attempts=3, wait=0)
    assert len(conn.statements) == 3


def test_another_error_is_raised_at_once():
    conn = _Conn(fails=1, sqlstate="42P01")
    with pytest.raises(ProgrammingError):
        drop_database(conn, "x_mon_unit", wait=0)
    assert len(conn.statements) == 1


def test_by_default_it_waits_up_to_30_seconds(monkeypatch):
    # testing.md (Fristen): a wait for a condition has a bound of at least 30 s.
    slept = []
    monkeypatch.setattr(_helpers.time, "sleep", slept.append)
    with pytest.raises(ProgrammingError):
        drop_database(_Conn(fails=999), "x_mon_unit")
    assert sum(slept) >= 29.5
