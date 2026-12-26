# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The audit entry of a change names what this request did (R-2586): another admin's change or
deletion of the same row after the commit must neither alter the entry nor lose it."""

import pytest
from sqlalchemy import event, text

from app.core import config
from app.core.auth import hash_api_key
from app.modules.audit.models import AuditLog
from app.modules.enrollment.models import DeviceLine
from app.modules.frp import policy
from app.modules.servers.models import Server
from app.modules.users import auth_router
from app.modules.users.models import User
from tests.test_certificate_check import _bearer, _leaf, _record
from tests.test_frp_tunnels import _body, _seed


@pytest.fixture(params=["right after the commit", "inside sync_policy"])
def meanwhile(request, db_session, monkeypatch):
    """Runs the given statements at one of the two moments another admin's commit can fall:
    right after the route's own commit, or inside sync_policy. The end of the test checks that
    they ran: sync_policy swallows an error of theirs."""
    armed, ran = [], []

    def run(execute):
        statements = armed.copy()
        armed.clear()
        for statement in statements:
            execute(text(statement))
        ran.extend(statements)

    if request.param == "inside sync_policy":

        def policy_text(db):
            run(db.execute)
            db.commit()
            return "{}\n"

        monkeypatch.setattr(policy, "policy_text", policy_text)
    else:
        committed = []
        connection = db_session.get_bind()
        event.listen(db_session, "after_commit", lambda session: committed.append(True))

        def after_end(session, transaction):
            if armed and committed:
                run(connection.execute)

        event.listen(db_session, "after_transaction_end", after_end)

    def arm(*statements):
        if request.param != "inside sync_policy":
            committed.clear()
        armed.extend(statements)

    monkeypatch.setattr(policy, "write_frps_policy", lambda text: True)
    yield arm
    assert ran


def _entry(db, action):
    row = db.query(AuditLog).filter(AuditLog.action == action).one()
    return row.object_id, row.object_label, row.detail


def _drop_user(name):
    return (
        f"DELETE FROM user_servers WHERE user_id IN (SELECT id FROM users WHERE username='{name}')",
        f"DELETE FROM users WHERE username='{name}'",
    )


def test_a_demotion_undone_meanwhile_is_still_named(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    other = User(username="other", hashed_password="x", is_admin=True)
    db_session.add(other)
    db_session.commit()
    other_id = other.id
    meanwhile("UPDATE users SET is_admin = true WHERE username = 'other'")

    res = test_client.put(f"/api/users/{other_id}", json={"is_admin": False}, headers=admin_headers)

    assert res.status_code == 200, res.text
    assert res.json()["is_admin"] is False
    assert _entry(db_session, "user.updated") == (str(other_id), "other", "is_admin=false")


def test_an_update_of_a_user_deleted_meanwhile_is_audited(
    test_client, db_session, admin_user, normal_user, admin_headers, meanwhile
):
    db_session.add(Server(id="srv-a", name="serverA", hostname="a.example.test"))
    db_session.commit()
    user_id = normal_user.id
    meanwhile(*_drop_user("viewer"))

    res = test_client.put(
        f"/api/users/{user_id}", json={"server_ids": ["srv-a"]}, headers=admin_headers
    )

    assert res.status_code == 200, res.text
    assert _entry(db_session, "user.updated") == (str(user_id), "viewer", "server_ids")


def test_a_created_user_renamed_meanwhile_keeps_its_first_name(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    meanwhile("UPDATE users SET username = 'renamed' WHERE username = 'fresh'")

    res = test_client.post(
        "/api/users", json={"username": "fresh", "password": "fresh-pw-7b2e"}, headers=admin_headers
    )

    assert res.status_code == 201, res.text
    assert _entry(db_session, "user.created")[1] == "fresh"


def test_a_created_user_deleted_meanwhile_with_its_server_is_answered(
    test_client, db_session, admin_headers, meanwhile
):
    db_session.add(Server(id="srv-1", name="srv-1"))
    db_session.commit()
    meanwhile(*_drop_user("fresh"), "DELETE FROM servers WHERE id = 'srv-1'")

    res = test_client.post(
        "/api/users",
        json={"username": "fresh", "password": "fresh-pw-7b2e", "server_ids": ["srv-1"]},
        headers=admin_headers,
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert (body["username"], body["is_admin"]) == ("fresh", False)
    assert body["server_ids"] == ["srv-1"]
    assert body["created_at"]
    assert _entry(db_session, "user.created")[:2] == (str(body["id"]), "fresh")


def test_a_bootstrap_admin_deleted_meanwhile_is_answered(
    test_client, db_session, meanwhile, tmp_path, monkeypatch
):
    token_file = tmp_path / ".bootstrap_token"
    token_file.write_text(hash_api_key("setup-token"))
    monkeypatch.setattr(auth_router, "BOOTSTRAP_TOKEN_FILE", token_file)
    monkeypatch.setattr(auth_router, "BOOTSTRAP_SETUP_FILE", tmp_path / "setup")
    meanwhile(*_drop_user("first"))

    res = test_client.post(
        "/api/auth/bootstrap",
        json={"token": "setup-token", "username": "first", "password": "first-pw-7b2e"},
    )

    assert res.status_code == 201, res.text
    assert _entry(db_session, "auth.bootstrap")[1] == "first"


def test_a_revoked_device_of_a_user_deleted_meanwhile_is_audited(
    test_client, db_session, admin_user, normal_user, monkeypatch, meanwhile
):
    monkeypatch.setattr(config, "MTLS_ENFORCE", True)
    _, cert = _leaf("viewer")
    line_id = _record(db_session, cert, "viewer").id
    own, own_cert = _leaf("admin")
    # Known already: taking it over would commit before the route does.
    _record(db_session, own_cert, "admin")
    headers = {**_bearer("admin"), **own}
    url = f"/api/users/{normal_user.id}/devices/{line_id}"
    meanwhile(*_drop_user("viewer"))

    res = test_client.delete(url, headers=headers)

    assert res.status_code == 204, res.text
    assert _entry(db_session, "device.revoked") == (line_id, "viewer", "reason=admin")


def test_a_self_revocation_is_audited_although_the_line_is_gone(
    test_client, db_session, admin_user, monkeypatch, meanwhile
):
    monkeypatch.setattr(config, "MTLS_ENFORCE", True)
    headers, cert = _leaf("admin")
    line_id = _record(db_session, cert, "admin").id
    meanwhile(
        f"DELETE FROM issued_certificates WHERE line_id = '{line_id}'",
        f"DELETE FROM {DeviceLine.__tablename__} WHERE id = '{line_id}'",
    )

    res = test_client.post("/api/enrollment/self/revoke", headers=headers)

    assert res.status_code == 204, res.text
    assert _entry(db_session, "device.revoked") == (line_id, "admin", "reason=self")


def test_a_tunnel_deleted_right_after_its_creation_is_audited(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    _seed(db_session)
    meanwhile("DELETE FROM frp_tunnels WHERE name = 'neu'")

    res = test_client.post("/api/frp/tunnels", json=_body(), headers=admin_headers)

    assert res.status_code == 201, res.text
    created = res.json()
    entry = _entry(db_session, "frp.tunnel.created")
    assert entry == (created["id"], created["name"], None)


def test_a_tunnel_deleted_during_its_update_is_audited(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    _seed(db_session)
    meanwhile("DELETE FROM frp_tunnels WHERE id = 't-a'")

    res = test_client.put("/api/frp/tunnels/t-a", json={"enabled": False}, headers=admin_headers)

    assert res.status_code == 200, res.text
    assert _entry(db_session, "frp.tunnel.updated") == ("t-a", res.json()["name"], None)


# The route calls no sync_policy.
@pytest.mark.parametrize("meanwhile", ["right after the commit"], indirect=True)
def test_an_frp_config_deleted_right_after_its_creation_is_audited(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    meanwhile("DELETE FROM frp_server_config")

    res = test_client.post(
        "/api/frp/server-config",
        json={"name": "Edge", "server_addr": "frps.example.net"},
        headers=admin_headers,
    )

    assert res.status_code == 201, res.text
    assert _entry(db_session, "frp.config.created") == (res.json()["id"], "Edge", None)


def test_an_frp_config_deleted_during_its_update_is_audited(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    _seed(db_session)
    meanwhile("DELETE FROM frp_tunnels", "DELETE FROM frp_server_config WHERE id = 'cfg-1'")

    res = test_client.put(
        "/api/frp/server-config/cfg-1", json={"name": "Edge"}, headers=admin_headers
    )

    assert res.status_code == 200, res.text
    assert _entry(db_session, "frp.config.updated") == ("cfg-1", "Edge", None)


def test_a_key_rotation_of_a_server_deleted_meanwhile_is_audited(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    db_session.add(Server(id="srv-a", name="serverA", hostname="a.example.test"))
    db_session.commit()
    meanwhile("DELETE FROM servers WHERE id = 'srv-a'")

    res = test_client.post("/api/servers/srv-a/frp-key/rotate", headers=admin_headers)

    assert res.status_code == 200, res.text
    entry = _entry(db_session, "server.frp_key.rotated")
    assert entry == ("srv-a", "serverA", f"generation={res.json()['generation']}")


def test_an_activation_of_a_server_deleted_meanwhile_still_names_it(
    test_client, db_session, admin_user, admin_headers, meanwhile
):
    db_session.add(Server(id="srv-a", name="serverA", hostname="a.example.test"))
    db_session.commit()
    minted = test_client.post("/api/servers/srv-a/provision/token", headers=admin_headers)
    assert minted.status_code == 200, minted.text
    meanwhile("DELETE FROM servers WHERE id = 'srv-a'")

    res = test_client.post(
        "/api/servers/srv-a/provision/activate",
        headers={"X-Provision-Token": minted.json()["token"]},
    )

    assert res.status_code == 200, res.text
    assert res.json()["serverName"] == "serverA"
