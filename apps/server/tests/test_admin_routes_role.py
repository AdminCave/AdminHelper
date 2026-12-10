# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every route behind ``get_current_admin`` rejects a signed-in non-admin with 403.

The structural gate (test_route_auth_gate.py) only proves that *some* guard is wired; swapping
``get_current_admin`` for ``get_current_user`` on one endpoint keeps it green. The routes are read
off the app, so a new admin route is covered without anyone adding a line here."""

import re

import pytest

from tests.test_route_auth_gate import _api_methods, _collect_api_routes, _dependency_qualnames


def _admin_routes() -> list[tuple[str, str]]:
    from app.main import app

    return sorted(
        (method, path)
        for method, path, route in _api_methods(_collect_api_routes(app))
        if any("get_current_admin" in q for q in _dependency_qualnames(route))
    )


# The admin check runs before the handler, so any id works and the body is never read.
def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def test_the_walker_finds_the_admin_routes():
    routes = _admin_routes()
    assert len(routes) > 20, routes
    assert ("DELETE", "/api/users/{user_id}") in routes
    assert ("GET", "/api/api-keys") in routes
    # A route downgraded to a plain user check would drop out of the walk and out of the
    # parametrization with it: pin the ones whose role matters most.
    assert ("GET", "/api/users") in routes
    assert ("POST", "/api/users") in routes


@pytest.mark.parametrize("method,path", _admin_routes())
def test_a_non_admin_is_refused(test_client, db_session, normal_user, method, path):
    login = test_client.post(
        "/api/auth/login", json={"username": "viewer", "password": "viewerpass"}
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    resp = test_client.request(method, _concrete(path), headers=headers, json={})
    assert resp.status_code == 403, f"{method} {path}: {resp.status_code} {resp.text}"
