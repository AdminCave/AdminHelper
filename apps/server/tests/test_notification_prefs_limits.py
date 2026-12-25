# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bounds of a person's own notification settings (R-1946, R-1950): contact fields
and the rule list are limited at the boundary, and the e-mail check stays linear in
its input."""

import re
import time
from contextlib import contextmanager

from sqlalchemy import event

from app.modules.notifications import schemas
from app.modules.notifications.models import NotificationSubscription
from app.modules.notifications.service import resolve_recipients
from tests.test_notifications import _event, _login, _sub, _user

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
        "a@x.org:",
        "a:b@x.org",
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


@contextmanager
def _statements(db_session):
    seen: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(connection, "before_cursor_execute", _record)


def _from_users(statements: list[str]) -> list[str]:
    return [s for s in statements if re.search(r"\bFROM users\b", s)]


def _rule(scope_type="all"):
    return {"scope_type": scope_type, "min_severity": "warning", "enabled": True}


def test_at_most_fifty_rules(test_client, db_session):
    _user(db_session, "alice")
    headers = _login(test_client, "alice")
    assert schemas.SUBSCRIPTIONS_MAX == 50
    res = _put(test_client, headers, subscriptions=[_rule()] * 50)
    assert res.status_code == 200, res.text
    assert _put(test_client, headers, subscriptions=[_rule()] * 51).status_code == 422
    assert len(test_client.get(PATH, headers=headers).json()["subscriptions"]) == 50


def test_the_categories_of_a_rule_are_bounded(test_client, db_session):
    _user(db_session, "alice")
    headers = _login(test_client, "alice")
    fits = [{**_rule(), "categories": [f"c{i}" for i in range(32)]}]
    assert _put(test_client, headers, subscriptions=fits).status_code == 200
    for bad in (
        [f"c{i}" for i in range(33)],
        [""],
        ["x" * (schemas.CATEGORY_MAX + 1)],
    ):
        rule = {**_rule(), "categories": bad}
        assert _put(test_client, headers, subscriptions=[rule]).status_code == 422, bad[:2]


def test_the_users_of_all_rules_load_in_one_query(db_session):
    people = [_user(db_session, f"u{i}", is_admin=True) for i in range(5)]
    for person in people:
        _sub(db_session, person, min_severity="warning")
        _sub(db_session, person, min_severity="info")
    db_session.expire_all()
    with _statements(db_session) as seen:
        got = resolve_recipients(db_session, _event(severity="critical", source_id=None))
    assert sorted(u.username for u, _ in got) == [p.username for p in people]
    assert len(_from_users(seen)) == 1


def test_rules_above_the_severity_are_not_loaded(db_session):
    people = [_user(db_session, f"u{i}", is_admin=True) for i in range(3)]
    for person in people:
        _sub(db_session, person, min_severity="critical")
    db_session.expire_all()
    with _statements(db_session) as seen:
        got = resolve_recipients(db_session, _event(severity="info", source_id=None))
    assert got == []
    # Filtered in SQL: no rule came back, so no person was loaded for one.
    assert _from_users(seen) == []


def test_an_unknown_threshold_still_delivers(db_session):
    # A stored threshold outside the known levels fails toward delivery (severity_at_least).
    person = _user(db_session, "alice", is_admin=True)
    db_session.add(
        NotificationSubscription(
            user_id=person.id, scope_type="all", min_severity="bogus", enabled=True
        )
    )
    db_session.commit()
    got = resolve_recipients(db_session, _event(severity="info", source_id=None))
    assert [u.username for u, _ in got] == ["alice"]


def test_the_body_of_an_event_is_cut_to_its_bound():
    # Cut, not refused: the monitoring service sends the text with the check name,
    # which has no bound, and a 422 would drop the event from the bell (T9).
    from app.modules.notifications.schemas import EVENT_BODY_MAX, IncomingEvent

    event = {"event_type": "x.y", "severity": "warning", "category": "monitoring", "title": "t"}
    assert IncomingEvent(**event, body="b" * EVENT_BODY_MAX).body == "b" * EVENT_BODY_MAX
    cut = IncomingEvent(**event, body="b" * (EVENT_BODY_MAX + 1)).body
    assert cut == "b" * (EVENT_BODY_MAX - 1) + "\u2026"
    assert IncomingEvent(**event).body is None
