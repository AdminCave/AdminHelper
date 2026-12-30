# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The login limits per user name (R-0902), next to the one per IP (test_login_brute_force.py): name
and address together answer 429, the name over all unknown addresses first delays, then answers 429.
The wait is replaced by a recorder, so no test sleeps."""

import time
from types import SimpleNamespace

import pytest

from app.core import rate_limit
from app.modules.users import auth_router
from tests.test_mtls_scope import _gateway_headers

NO_WAIT = [0, 0, 0, 0, 0]


@pytest.fixture()
def login(test_client, db_session, monkeypatch):
    """login(ip, username, password) -> (status, seconds waited)."""
    waits = []
    peer = {"ip": ""}

    async def record(seconds):
        assert not db_session.in_transaction(), "waits with a database connection checked out"
        waits.append(seconds)

    monkeypatch.setattr(auth_router, "_pause", record)
    monkeypatch.setattr(auth_router, "resolve_client_ip", lambda request: peer["ip"])

    def _login(ip, username="admin", password="falsch", headers=None):
        peer["ip"] = ip
        waits.clear()
        r = test_client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
            headers=headers or {},
        )
        return r.status_code, sum(waits)

    return _login


def _guess(login, count, username="admin", first=1):
    return [login(f"203.0.113.{first + i}", username) for i in range(count)]


@pytest.mark.parametrize("username", ["admin", "nobody"])
def test_a_name_guessed_from_many_addresses_waits_longer_and_is_then_refused(
    login, admin_user, username
):
    # An unknown name answers like a known one, or the answer would tell which names exist.
    results = _guess(login, 12, username)
    assert [status for status, _ in results] == [401] * 10 + [429] * 2
    assert [wait for _, wait in results] == [*NO_WAIT, 1.5, 3, 4.5, 6, 7.5, 0, 0]


def test_the_tenth_attempt_still_signs_in_and_the_next_one_does_not(login, admin_user):
    _guess(login, 9)
    assert login("198.51.100.1", password="adminpass") == (200, 7.5)
    assert login("198.51.100.2", password="adminpass") == (429, 0)


def test_the_refusal_ends_with_the_window(login, admin_user, monkeypatch):
    start = time.monotonic()
    now = {"t": start}
    monkeypatch.setattr(rate_limit, "time", SimpleNamespace(monotonic=lambda: now["t"]))
    _guess(login, 11)
    now["t"] = start + 59
    assert login("198.51.100.1", password="adminpass") == (429, 0)
    now["t"] = start + 61
    assert login("198.51.100.1", password="adminpass") == (200, 0)


def test_another_name_does_not_wait(login, admin_user, normal_user):
    _guess(login, 12)
    assert login("198.51.100.1", "viewer", "viewerpass") == (200, 0)


def test_a_known_address_neither_waits_nor_is_refused(login, admin_user):
    assert login("198.51.100.1", password="adminpass") == (200, 0)
    _guess(login, 12)
    assert login("198.51.100.1", password="adminpass") == (200, 0)


def test_an_address_stays_known_for_30_days_from_the_last_sign_in(login, admin_user, monkeypatch):
    day = 24 * 60 * 60
    start = time.monotonic()
    now = {"t": start}
    monkeypatch.setattr(rate_limit, "time", SimpleNamespace(monotonic=lambda: now["t"]))

    assert login("198.51.100.1", password="adminpass") == (200, 0)
    now["t"] = start + 29 * day
    assert login("198.51.100.1", password="adminpass") == (200, 0)
    now["t"] = start + 58 * day
    _guess(login, 12)
    assert login("198.51.100.1") == (401, 0)
    now["t"] = start + 60 * day
    _guess(login, 12)
    assert login("198.51.100.1") == (429, 0)


def test_an_address_is_known_only_for_the_name_that_signed_in(login, admin_user, normal_user):
    assert login("198.51.100.1", "viewer", "viewerpass") == (200, 0)
    _guess(login, 12)
    assert login("198.51.100.1") == (429, 0)


def test_a_sign_in_does_not_reset_the_count_of_the_name(login, admin_user):
    _guess(login, 7)
    assert login("198.51.100.1", password="adminpass") == (200, 4.5)
    assert login("198.51.100.2") == (401, 6)


def test_a_sign_in_under_another_name_does_not_reset_name_and_address(
    login, admin_user, normal_user
):
    ip = "203.0.113.1"
    for _ in range(4):
        assert login(ip)[0] == 401
    assert login(ip, "viewer", "viewerpass")[0] == 200
    assert login(ip)[0] == 401
    assert login(ip)[0] == 429


def test_name_and_address_have_a_limit_of_their_own(login, admin_user, monkeypatch):
    # The window of the address starts earlier and ends first: from then on only the count of name
    # and address refuses.
    start = time.monotonic()
    now = {"t": start}
    monkeypatch.setattr(rate_limit, "time", SimpleNamespace(monotonic=lambda: now["t"]))
    ip = "203.0.113.1"
    assert login(ip, "someone")[0] == 401
    now["t"] = start + 50
    assert [login(ip)[0] for _ in range(4)] == [401] * 4
    now["t"] = start + 61
    assert [login(ip)[0] for _ in range(2)] == [401, 429]
    assert login(ip, "someone")[0] == 401


def test_a_sign_in_takes_only_its_own_attempts_off_the_address(login, admin_user, normal_user):
    # R-2661: four guesses at others and a sign-in of one's own, over and over.
    ip = "203.0.113.1"
    for i in range(4):
        assert login(ip, f"user{i}")[0] == 401
    assert login(ip, "viewer", "viewerpass")[0] == 200
    assert login(ip, "user4")[0] == 401
    assert login(ip, "viewer", "viewerpass")[0] == 429


def test_a_password_change_takes_only_its_own_attempts_off_the_address(
    login, test_client, normal_headers
):
    ip = "203.0.113.1"

    def change(current):
        return test_client.post(
            "/api/auth/password",
            json={"current_password": current, "new_password": "a-new-secret"},
            headers=normal_headers,
        ).status_code

    for i in range(3):
        assert login(ip, f"user{i}")[0] == 401
    assert change("falsch") == 400
    assert change("viewerpass") == 204
    # Three of the five are used up, the two of the change are back.
    assert [login(ip, f"user{i}")[0] for i in range(3, 6)] == [401, 401, 429]


def test_a_refused_certificate_does_not_count_for_the_name(login, admin_user):
    for i in range(12):
        status, wait = login(f"203.0.113.{i + 1}", headers=_gateway_headers(cn="viewer"))
        assert (status, wait) == (403, 0)
    assert login("198.51.100.1") == (401, 0)


def test_waits_without_a_database_connection_after_the_certificate_check(login, admin_user):
    # The certificate check reads the database; the recorder asserts that nothing is open.
    headers = _gateway_headers(cn="admin")
    results = [login(f"203.0.113.{i + 1}", headers=headers) for i in range(6)]
    assert results[-1] == (401, 1.5)


def test_no_key_holds_the_name(login, admin_user):
    login("203.0.113.1", password="adminpass")
    login("203.0.113.1")
    keys = list(rate_limit.get_backend()._counters)
    assert any(key.startswith("auth:name:") for key in keys)
    assert not [key for key in keys if "admin" in key]
