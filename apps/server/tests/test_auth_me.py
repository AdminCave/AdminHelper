# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""GET /api/auth/me carries the server version for the panel (R-2219)."""

from app.core import config


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_me_reports_the_server_version(test_client, admin_user, monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "9.8.7")
    me = test_client.get("/api/auth/me", headers=_login(test_client))
    assert me.status_code == 200, me.text
    assert me.json()["version"] == "9.8.7"


def test_me_without_a_token_reveals_no_version(test_client):
    r = test_client.get("/api/auth/me")
    assert r.status_code == 401
    assert "version" not in r.text
