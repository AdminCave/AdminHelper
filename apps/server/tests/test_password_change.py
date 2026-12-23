# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""POST /api/auth/password: a user changes their own password (R-2112)."""

from app.modules.audit.models import AuditLog

URL = "/api/auth/password"


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _bearer(client, username, password):
    r = _login(client, username, password)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _audit(db_session, status):
    return (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "user.password_changed", AuditLog.status == status)
        .all()
    )


def test_a_user_changes_their_own_password(test_client, normal_user, db_session):
    headers = _bearer(test_client, "viewer", "viewerpass")
    r = test_client.post(
        URL,
        json={"current_password": "viewerpass", "new_password": "a-new-secret"},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    assert _login(test_client, "viewer", "viewerpass").status_code == 401
    assert _login(test_client, "viewer", "a-new-secret").status_code == 200
    assert len(_audit(db_session, "success")) == 1


def test_the_change_ends_the_sessions_of_the_account(test_client, normal_user):
    headers = _bearer(test_client, "viewer", "viewerpass")
    r = test_client.post(
        URL,
        json={"current_password": "viewerpass", "new_password": "a-new-secret"},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    assert test_client.get("/api/auth/me", headers=headers).status_code == 401


def test_a_wrong_current_password_changes_nothing(test_client, normal_user, db_session):
    headers = _bearer(test_client, "viewer", "viewerpass")
    r = test_client.post(
        URL,
        json={"current_password": "not-it", "new_password": "a-new-secret"},
        headers=headers,
    )
    # 400, not 401: a 401 would make the clients renew the token or sign out.
    assert r.status_code == 400, r.text
    assert test_client.get("/api/auth/me", headers=headers).status_code == 200
    assert _login(test_client, "viewer", "viewerpass").status_code == 200
    assert len(_audit(db_session, "failure")) == 1


def test_guessing_the_current_password_hits_the_limit(test_client, normal_user):
    headers = _bearer(test_client, "viewer", "viewerpass")
    codes = [
        test_client.post(
            URL,
            json={"current_password": f"guess-{i}", "new_password": "a-new-secret"},
            headers=headers,
        ).status_code
        for i in range(6)
    ]
    assert codes == [400] * 5 + [429]


def test_a_short_new_password_is_refused(test_client, normal_user):
    headers = _bearer(test_client, "viewer", "viewerpass")
    r = test_client.post(
        URL, json={"current_password": "viewerpass", "new_password": "short"}, headers=headers
    )
    assert r.status_code == 422
    assert _login(test_client, "viewer", "viewerpass").status_code == 200


def test_without_a_session_nothing_changes(test_client, normal_user):
    r = test_client.post(
        URL, json={"current_password": "viewerpass", "new_password": "a-new-secret"}
    )
    assert r.status_code == 401
    assert _login(test_client, "viewer", "viewerpass").status_code == 200


def test_an_admin_changes_their_own_password_too(test_client, admin_user):
    headers = _bearer(test_client, "admin", "adminpass")
    r = test_client.post(
        URL,
        json={"current_password": "adminpass", "new_password": "a-new-secret"},
        headers=headers,
    )
    assert r.status_code == 204, r.text
    assert _login(test_client, "admin", "a-new-secret").status_code == 200
