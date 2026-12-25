# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The error of a failed statement goes to the service log with a traceback: SQLAlchemy must not
append the values bound to the statement (R-2579)."""

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ah_common.database import make_engine
from app.core import config


def test_the_error_of_a_failed_statement_names_no_bound_value():
    engine = make_engine(config.DATABASE_URL, pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn, pytest.raises(DBAPIError) as caught:
            conn.execute(
                text("SELECT 1 / (length(CAST(:value AS text)) - 16)"),
                {"value": "bound-value-7c1d"},
            )
    finally:
        engine.dispose()
    # An error whose text from postgres quotes no value itself, unlike a failed cast.
    assert isinstance(caught.value.orig, psycopg.errors.DivisionByZero)
    assert "bound-value-7c1d" not in str(caught.value)
