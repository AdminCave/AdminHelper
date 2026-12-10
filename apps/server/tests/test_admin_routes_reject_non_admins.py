# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every route that hangs on ``get_current_admin`` answers a non-admin with 403.

``test_route_auth_gate`` only asks whether *some* auth marker is wired; swapping
``get_current_admin`` for ``get_current_user`` keeps it green. Here each admin route is
called as a plain user. Two lists keep the check from emptying itself: the routes found
by walking the app must include the pinned secret-bearing ones (a route that lost its
admin dependency drops out of the walk and out of the set), and a probe route proves the
walk sees a plain-user route as not admin-only.
"""

import re

import pytest
from fastapi import Depends, FastAPI

from app.core.auth import get_current_admin, get_current_user

from .test_route_auth_gate import _api_methods, _collect_api_routes, _dependency_qualnames

_ADMIN = "app.core.auth:get_current_admin"

# Routes that hand out secrets (frps auth.token, secretKeys, provision token) or run code.
# Pinned by hand: removing the admin dependency drops a route out of the discovered set.
_MUST_BE_ADMIN = {
    ("GET", "/api/frp/server-config"),
    ("GET", "/api/frp/generate/frps-toml"),
    ("GET", "/api/frp/generate/frpc-toml/{server_id}"),
    ("GET", "/api/frp/generate/bulk-zip"),
    ("GET", "/api/frp/status"),
    ("GET", "/api/hooks/{hook_id}"),
    ("PUT", "/api/hooks/{hook_id}"),
    ("DELETE", "/api/hooks/{hook_id}"),
    ("POST", "/api/hooks/{hook_id}/rotate"),
    ("POST", "/api/hooks/{hook_id}/run"),
    ("POST", "/api/servers/{server_id}/provision/token"),
    ("GET", "/api/servers/{server_id}/provision/tokens"),
    ("GET", "/api/ansible/playbooks/{playbook_id}"),
    ("PUT", "/api/ansible/playbooks/{playbook_id}"),
    ("DELETE", "/api/ansible/playbooks/{playbook_id}"),
    # user and API-key management: a downgrade to get_current_user would hand every user
    # the roles, passwords, devices and keys of everyone else
    ("GET", "/api/users"),
    ("POST", "/api/users"),
    ("PUT", "/api/users/{user_id}"),
    ("DELETE", "/api/users/{user_id}"),
    ("GET", "/api/users/{user_id}/devices"),
    ("DELETE", "/api/users/{user_id}/devices/{device_id}"),
    ("GET", "/api/api-keys"),
    ("POST", "/api/api-keys"),
    ("DELETE", "/api/api-keys/{key_id}"),
}


def _admin_routes() -> dict[tuple[str, str], object]:
    from app.main import app

    found = {}
    for method, path, route in _api_methods(_collect_api_routes(app)):
        if any(name == _ADMIN for name in _dependency_qualnames(route, app)):
            found[(method, path)] = route
    return found


def _fill(path: str) -> str:
    # The dependency answers before the handler looks the object up, so any id will do.
    return re.sub(r"\{[^}]+\}", "x", path)


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_the_walk_finds_the_secret_bearing_admin_routes():
    found = set(_admin_routes())
    assert found, "no admin route found: the walk no longer understands this FastAPI"
    missing = sorted(_MUST_BE_ADMIN - found)
    assert not missing, f"no longer admin-only (or renamed): {missing}"


def test_the_walk_tells_an_admin_route_from_a_plain_user_route():
    probe = FastAPI()

    @probe.get("/admin-only")
    def _a(_admin=Depends(get_current_admin)):
        return {}

    @probe.get("/any-user")
    def _u(_user=Depends(get_current_user)):
        return {}

    routes = {r.path: r for r in probe.routes if hasattr(r, "dependant")}
    assert _ADMIN in _dependency_qualnames(routes["/admin-only"], probe)
    assert _ADMIN not in _dependency_qualnames(routes["/any-user"], probe)


@pytest.mark.parametrize(("method", "path"), sorted(_admin_routes()))
def test_a_non_admin_gets_403(test_client, normal_user, method, path):
    headers = _login(test_client, "viewer", "viewerpass")
    r = test_client.request(method, _fill(path), headers=headers, json={})
    assert r.status_code == 403, (method, path, r.status_code, r.text)
