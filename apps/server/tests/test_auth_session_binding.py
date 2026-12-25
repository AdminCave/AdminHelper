# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every token of a sign-in carries its session id, and a logout ends that session (R-2466)."""

from datetime import timedelta

import jwt
import pytest
from sqlalchemy import event

from app.core.auth import (
    ALGORITHM,
    SECRET_KEY,
    cleanup_expired_blacklist,
    create_access_token,
    create_refresh_token,
)
from app.core.config import ACCESS_TOKEN_EXPIRE_MINUTES, REFRESH_TOKEN_EXPIRE_DAYS
from app.core.time import utcnow_naive
from app.modules.audit.models import AuditLog
from app.modules.users import auth_router
from app.modules.users.models import TokenBlacklist
from tests.token_claims import claims_for


def _login(client) -> tuple[str, str]:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return r.json()["access_token"], r.json()["refresh_token"]


def _refresh(client, refresh: str):
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    client.cookies.clear()
    return r


def _me(client, access: str) -> int:
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code


def _logout(client, access: str | None = None, refresh: str | None = None) -> None:
    r = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {access}"} if access else {},
        json={"refresh_token": refresh} if refresh else None,
    )
    assert r.status_code == 200, r.text


def _sid(token: str) -> str | None:
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM]).get("sid")


def test_a_login_gives_both_tokens_one_session_id_and_a_refresh_keeps_it(test_client, admin_user):
    access, refresh = _login(test_client)
    sid = _sid(access)
    assert sid
    assert _sid(refresh) == sid
    pair = _refresh(test_client, refresh).json()
    assert (_sid(pair["access_token"]), _sid(pair["refresh_token"])) == (sid, sid)
    other_access, _ = _login(test_client)
    assert _sid(other_access) not in (None, sid)


@pytest.mark.parametrize("by", ["access", "refresh"])
def test_a_logout_ends_every_token_of_its_session(test_client, admin_user, by):
    first_access, first_refresh = _login(test_client)
    pair = _refresh(test_client, first_refresh).json()
    assert _me(test_client, first_access) == 200

    if by == "access":
        _logout(test_client, access=pair["access_token"])
    else:
        _logout(test_client, refresh=pair["refresh_token"])

    assert _me(test_client, first_access) == 401
    assert _me(test_client, pair["access_token"]) == 401
    assert _refresh(test_client, pair["refresh_token"]).status_code == 401


def test_a_logout_leaves_the_other_sessions_of_the_account_signed_in(test_client, admin_user):
    access, refresh = _login(test_client)
    other_access, other_refresh = _login(test_client)
    _logout(test_client, access=access, refresh=refresh)
    # A late refresh of the ended session is no reuse: it must not end the others either.
    assert _refresh(test_client, refresh).status_code == 401
    assert _me(test_client, other_access) == 200
    assert _refresh(test_client, other_refresh).status_code == 200


def test_a_pair_from_a_refresh_during_the_logout_does_not_hold(
    test_client, db_session, monkeypatch, admin_user
):
    access, refresh = _login(test_client)
    real_blacklist_token = auth_router.blacklist_token

    def logout_first(token, db):
        # The logout commits after the refresh has checked its token.
        assert auth_router.end_session(access, db) is True
        return real_blacklist_token(token, db)

    with monkeypatch.context() as m:
        m.setattr(auth_router, "blacklist_token", logout_first)
        rot = _refresh(test_client, refresh)
    assert rot.status_code == 200, rot.text
    assert _me(test_client, rot.json()["access_token"]) == 401
    assert _refresh(test_client, rot.json()["refresh_token"]).status_code == 401


def test_a_second_logout_of_the_session_is_not_audited(test_client, db_session, admin_user):
    access, refresh = _login(test_client)
    pair = _refresh(test_client, refresh).json()
    _logout(test_client, access=access)
    _logout(test_client, access=pair["access_token"], refresh=pair["refresh_token"])
    assert db_session.query(AuditLog).filter(AuditLog.action == "auth.logout").count() == 1


def test_the_ended_session_is_remembered_until_its_last_token_has_expired(
    test_client, db_session, admin_user
):
    access, _ = _login(test_client)
    before = utcnow_naive()
    _logout(test_client, access=access)
    row = db_session.query(TokenBlacklist).filter(TokenBlacklist.jti == _sid(access)).one()
    assert row.expires_at >= before + timedelta(
        days=REFRESH_TOKEN_EXPIRE_DAYS, minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    cleanup_expired_blacklist(db_session)
    assert _me(test_client, access) == 401


def test_a_token_from_before_the_session_id_holds_and_is_logged_out_alone(test_client, admin_user):
    old, other = (create_access_token(claims_for("admin")) for _ in range(2))
    assert _me(test_client, old) == 200
    _logout(test_client, access=old)
    assert _me(test_client, old) == 401
    assert _me(test_client, other) == 200


def test_the_first_refresh_of_a_token_without_a_session_id_gives_it_one(test_client, admin_user):
    pair = _refresh(test_client, create_refresh_token(claims_for("admin"))).json()
    assert _sid(pair["access_token"])
    assert _sid(pair["access_token"]) == _sid(pair["refresh_token"])


def test_a_logout_with_both_tokens_of_a_session_hits_no_key_conflict(
    test_client, admin_user, db_session
):
    # Both tokens name one session, so the second one meets the row of the first.
    access, refresh = _login(test_client)
    errors = []
    engine = db_session.get_bind()
    engine = getattr(engine, "engine", engine)

    def note(context):
        errors.append(type(context.original_exception).__name__)

    event.listen(engine, "handle_error", note)
    try:
        _logout(test_client, access=access, refresh=refresh)
    finally:
        event.remove(engine, "handle_error", note)
    assert errors == []
    assert _me(test_client, access) == 401
    assert _refresh(test_client, refresh).status_code == 401
