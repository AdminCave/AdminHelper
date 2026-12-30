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
from app.modules.notifications.incidents import ingest
from app.modules.notifications.schemas import (
    MuteRequest,
    NotificationPrefsUpdate,
    NotifyChannelsIn,
    NotifyTemplateIn,
    NotifyTemplateLogoIn,
)
from app.modules.servers.schemas import ServerUpdate
from app.modules.users.schemas import UserUpdate

from .test_notification_incident_api import API, _incidents
from .test_notification_incidents import _at, _check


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
    body = {
        "name": "frps-null",
        "server_addr": "192.0.2.10",
        "vhost_https_port": 8443,
        "subdomain_host": "example.org",
        "max_ports_per_client": 5,
        "dashboard_port": 7500,
        "dashboard_user": "admin",
        "dashboard_password": "nullpass-dashboard",
        "auth_token": "null-auth-token-0123456789",
        "extra_config": {"transport.tcpMux": True},
    }
    return _post(client, "/api/frp/server-config", body)


def _server_config(client):
    url = "/api/frp/server-config"
    one = f"{url}/{_frp_config(client)['id']}"
    return one, [url, one], {}


def _tunnel(client):
    server = _post(client, "/api/servers", {"name": "srv-null"})
    connection = _post(
        client, "/api/connections", {"kind": "ssh", "name": "c-tunnel", "host": "192.0.2.1"}
    )
    body = {
        "server_id": server["id"],
        "name": "t-null",
        "connection_id": connection["id"],
        "extra_config": {"transport.useEncryption": True},
        "frp_config_id": _frp_config(client)["id"],
        "tunnel_type": "stcp",
        "protocol": "ssh",
        "local_port": 22,
        "label": "l",
        "visitor_port": 6022,
        "secret_key": "null-secret-key-0123456789",
        "tags": ["a"],
    }
    url = "/api/frp/tunnels"
    one = f"{url}/{_post(client, url, body)['id']}"
    return one, [url, one], {}


def _connection(client):
    body = {
        "kind": "ssh",
        "name": "c-null",
        "label": "l",
        "host": "192.0.2.1",
        "port": 22,
        "username": "u",
        "domain": "d",
        "keyPath": "/k",
        "url": "https://example.org",
        "notes": "n",
        "tags": ["a"],
        "trustCert": True,
        "options": {"rdp": {"customSize": "800x600"}},
        "lastUsed": "2026-12-30T00:00:00Z",
        "serverId": _post(client, "/api/servers", {"name": "srv-conn"})["id"],
    }
    url = "/api/connections"
    one = f"{url}/{_post(client, url, body)['id']}"
    return one, [url], {}


def _user_with_server(client):
    body = {
        "username": "nulluser",
        "password": "nullpass-1234",
        "is_admin": True,
        "server_ids": [_post(client, "/api/servers", {"name": "srv-user"})["id"]],
    }
    url = "/api/users"
    one = f"{url}/{_post(client, url, body)['id']}"
    return one, [url], {}


def _fixed(url, reads, rest=None):
    return lambda client: (url, reads, rest or {})


def _server_mute(client):
    server = _post(client, "/api/servers", {"name": "srv-mute"})
    url = f"/api/notifications/server-mutes/{server['id']}"
    return url, ["/api/notifications/server-mutes"], {}


RESOURCES = {
    "server": (
        ServerUpdate,
        _crud(
            "/api/servers",
            {
                "name": "srv-null",
                "hostname": "192.0.2.20",
                "os_type": "linux",
                "tags": ["a"],
                "notes": "n",
            },
        ),
    ),
    "connection": (ConnectionUpdate, _connection),
    "user": (UserUpdate, _user_with_server),
    "hook": (
        HookUpdate,
        _crud(
            "/api/hooks",
            {
                "name": "h-null",
                "description": "d",
                "hook_type": "webhook",
                "script": "x = 1",
                "event_triggers": ["server.created"],
                "schedule_interval": "5m",
            },
        ),
    ),
    "playbook": (
        PlaybookUpdate,
        _crud(
            "/api/ansible/playbooks",
            {
                "name": "p-null",
                "filename": "p-null.yml",
                "description": "d",
                "tags": ["a"],
                "content": "- hosts: all\n",
            },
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


# The mute of an incident needs one that an event raised, which no route of the API creates.
@pytest.mark.parametrize("field", list(MuteRequest.model_fields))
def test_null_for_one_field_of_an_incident_mute(test_client, db_session, admin_headers, field):
    ingest(db_session, _check("critical"), now=_at(0))
    (incident,) = _incidents(db_session)
    client = TestClient(test_client.app, raise_server_exceptions=False, headers=admin_headers)

    res = client.put(f"{API}/incidents/{incident.id}/mute", json={field: None})

    assert res.status_code < 500, res.text
    assert res.status_code not in (401, 403, 404, 405), res.text
    assert client.get(API).status_code == 200
