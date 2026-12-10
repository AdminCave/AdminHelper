# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bounds of a person's own notification settings (R-1946, R-1950): contact fields
and the rule list are limited at the boundary, and the e-mail check stays linear in
its input."""

import re
import time

from app.modules.notifications import schemas
from tests.test_notifications import _login, _user

PATH = "/api/users/me/notification-prefs"


def _put(client, headers, **fields):
    return client.put(PATH, headers=headers, json={"subscriptions": [], **fields})


def test_the_email_pattern_stays_linear_on_a_long_input():
    # Many dots after the @ and no valid end: an overlapping pattern tries every split.
    hostile = "a@" + "." * 20000 + "@"
    started = time.perf_counter()
    assert re.fullmatch(schemas._EMAIL_PATTERN, hostile) is None
    assert time.perf_counter() - started < 0.5


def test_the_email_pattern_takes_ordinary_addresses():
    for good in ("ops@example.org", "a.b+c@mail.example.co.uk"):
        assert re.fullmatch(schemas._EMAIL_PATTERN, good), good
    for bad in (
        "ops@example",
        "ops@@example.org",
        "ops @example.org",
        "ops@.example.org",
        "a,b@example.org",
        "<a@example.org>",
        '"a"@example.org',
        "a@x.org,root",
        "a@x.org>,<root",
    ):
        assert re.fullmatch(schemas._EMAIL_PATTERN, bad) is None, bad


def test_an_email_over_254_characters_is_refused(test_client, db_session):
    _user(db_session, "alice")
    headers = _login(test_client, "alice")
    long = "a" * 243 + "@example.org"  # 255 characters
    assert _put(test_client, headers, email=long).status_code == 422
    fits = "a" * 242 + "@example.org"
    res = _put(test_client, headers, email=fits)
    assert res.status_code == 200, res.text
    assert test_client.get(PATH, headers=headers).json()["email"] == fits


def test_an_email_with_trailing_text_is_refused(test_client, db_session):
    _user(db_session, "alice")
    headers = _login(test_client, "alice")
    # A single trailing line break: `$` of re.match takes it, fullmatch does not.
    assert _put(test_client, headers, email="ops@example.org\n").status_code == 422
    assert _put(test_client, headers, email="ops@example.org\nBcc: x").status_code == 422


def test_the_telegram_chat_takes_an_id_or_a_channel_name(test_client, db_session):
    _user(db_session, "alice")
    headers = _login(test_client, "alice")
    for good in ("123456789", "-1001234567890", "@admin_alerts", ""):
        res = _put(test_client, headers, telegram_chat_id=good)
        assert res.status_code == 200, (good, res.text)
    for bad in ("12 34", "x" * 40, "@ab", "1" * 21, "-"):
        assert _put(test_client, headers, telegram_chat_id=bad).status_code == 422, bad
