# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""An update that sends `null` for one field of an existing resource is answered below 500,
and the resource can still be listed and read afterwards. The fields come from the update
models, so a new field is covered without touching this file."""

import pytest
from fastapi.testclient import TestClient

from app.modules.ansible.schemas import PlaybookUpdate
from app.modules.connections.schemas import ConnectionUpdate
from app.modules.frp.schemas import FrpServerConfigUpdate, FrpTunnelUpdate
from app.modules.hooks.schemas import HookUpdate
from app.modules.notifications.schemas import (
    MuteRequest,
    NotificationPrefsUpdate,
    NotifyChannelsIn,
    NotifyTemplateIn,
    NotifyTemplateLogoIn,
)
from app.modules.servers.schemas import ServerUpdate
from app.modules.users.schemas import UserUpdate


def _post(client, url, body):
    res = client.post(url, json=body)
    assert res.status_code == 201, res.text
    return res.json()


def _crud(url, body, detail=True):
    def make(client):
        one = f"{url}/{_post(client, url, body)['id']}"
        return one, [url, one] if detail else [url], {}

    return make


def _frp_config(client):
    return _post(
        client, "/api/frp/server-config", {"name": "frps-null", "server_addr": "192.0.2.10"}
    )


def _server_config(client):
    url = "/api/frp/server-config"
    one = f"{url}/{_frp_config(client)['id']}"
    return one, [url, one], {}


def _tunnel(client):
    server = _post(client, "/api/servers", {"name": "srv-null"})
    body = {
        "server_id": server["id"],
        "frp_config_id": _frp_config(client)["id"],
        "tunnel_type": "stcp",
        "protocol": "ssh",
        "local_port": 22,
    }
    url = "/api/frp/tunnels"
    one = f"{url}/{_post(client, url, body)['id']}"
    return one, [url, one], {}


def _fixed(url, reads, rest=None):
    return lambda client: (url, reads, rest or {})


def _server_mute(client):
    server = _post(client, "/api/servers", {"name": "srv-mute"})
    url = f"/api/notifications/server-mutes/{server['id']}"
    return url, ["/api/notifications/server-mutes"], {}


RESOURCES = {
    "server": (ServerUpdate, _crud("/api/servers", {"name": "srv-null", "tags": ["a"]})),
    "connection": (
        ConnectionUpdate,
        _crud(
            "/api/connections",
            {"kind": "ssh", "name": "c-null", "host": "192.0.2.1"},
            detail=False,
        ),
    ),
    "user": (
        UserUpdate,
        _crud("/api/users", {"username": "nulluser", "password": "nullpass-1234"}, detail=False),
    ),
    "hook": (
        HookUpdate,
        _crud("/api/hooks", {"name": "h-null", "hook_type": "webhook", "script": "x = 1"}),
    ),
    "playbook": (
        PlaybookUpdate,
        _crud(
            "/api/ansible/playbooks",
            {"name": "p-null", "filename": "p-null.yml", "content": "- hosts: all\n"},
        ),
    ),
    "frp-server-config": (FrpServerConfigUpdate, _server_config),
    "frp-tunnel": (FrpTunnelUpdate, _tunnel),
    "notification-prefs": (
        NotificationPrefsUpdate,
        _fixed(
            "/api/users/me/notification-prefs",
            ["/api/users/me/notification-prefs"],
            {"subscriptions": []},
        ),
    ),
    "server-mute": (MuteRequest, _server_mute),
    "notify-channels": (
        NotifyChannelsIn,
        _fixed("/api/admin/notify/channels", ["/api/admin/notify/channels"]),
    ),
    "notify-template": (
        NotifyTemplateIn,
        _fixed("/api/admin/notify/template", ["/api/admin/notify/template"]),
    ),
    "notify-template-logo": (
        NotifyTemplateLogoIn,
        _fixed("/api/admin/notify/template/logo", ["/api/admin/notify/template"]),
    ),
}

# Their first read is a list of rows with an `id`; the updated row has to stay in it.
LISTED = {"server", "connection", "user", "hook", "playbook", "frp-server-config", "frp-tunnel"}

CASES = [
    pytest.param(name, field.alias or attr, id=f"{name}-{field.alias or attr}")
    for name, (model, _) in RESOURCES.items()
    for attr, field in model.model_fields.items()
]


@pytest.mark.parametrize(("resource", "field"), CASES)
def test_null_for_one_field_never_breaks_the_resource(test_client, admin_headers, resource, field):
    client = TestClient(test_client.app, raise_server_exceptions=False, headers=admin_headers)
    url, reads, rest = RESOURCES[resource][1](client)

    res = client.put(url, json={**rest, field: None})

    assert res.status_code < 500, res.text
    # Authenticated and routed: a 401 or 404 here would test nothing.
    assert res.status_code not in (401, 403, 404, 405), res.text
    for read in reads:
        after = client.get(read)
        assert after.status_code == 200, f"{read}: {after.text}"
    if resource in LISTED:
        rows = client.get(reads[0]).json()
        assert url.rsplit("/", 1)[1] in [str(row["id"]) for row in rows], rows
