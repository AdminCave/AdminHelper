# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""FRP tunnel CRUD (/api/frp/tunnels): the visitor-port conflict (409), automatic port assignment +
STCP secret autogeneration — none of which had a test, so a regression removing the conflict check
would only surface as frps misbehaviour in production (6.74). Names may repeat since frpc knows a
tunnel by its ID (R-1210)."""

import contextlib
import tomllib
import uuid

import pytest
from sqlalchemy import event

from app.modules.connections.models import Connection
from app.modules.frp import tunnel_router
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.servers.models import Server


def _login(client, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _seed(db) -> None:
    db.add(
        FrpServerConfig(
            id="cfg-1",
            name="Default",
            server_addr="frps.example.net",
            bind_port=7000,
            auth_token="secret-frps-auth",
        )
    )
    db.add(Server(id="srv-a", name="serverA", hostname="a.example.test"))
    db.add(
        FrpTunnel(
            id="t-a",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="a-ssh",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            secret_key="existing-secret",
            visitor_port=6000,
            enabled=True,
        )
    )
    db.commit()


def _body(**over) -> dict:
    body = {
        "server_id": "srv-a",
        "frp_config_id": "cfg-1",
        "name": "neu",
        "tunnel_type": "stcp",
        "protocol": "ssh",
        "local_port": 22,
    }
    body.update(over)
    return body


def test_visitor_port_conflict_is_409(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(visitor_port=6000), headers=h)
    assert r.status_code == 409, r.text  # 6000 is already bound by t-a


def test_a_repeated_name_is_no_conflict(test_client, db_session, admin_user):
    # The proxy name is the tunnel's ID (R-1210): a second tunnel with the same own text is
    # a tunnel of its own, not a clash in frps.
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(name="a-ssh", visitor_port=6002), headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["id"] != "t-a"
    assert db_session.query(FrpTunnel).filter_by(name="a-ssh").count() == 2


def _stored_secret(db, tunnel_id: str) -> str | None:
    db.expire_all()
    return db.query(FrpTunnel).filter(FrpTunnel.id == tunnel_id).one().secret_key


def test_put_null_secret_keeps_the_stored_one(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={"secret_key": None}, headers=h)
    assert r.status_code == 200, r.text
    assert _stored_secret(db_session, "t-a") == "existing-secret"


def test_put_empty_secret_keeps_the_stored_one(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={"secret_key": ""}, headers=h)
    assert r.status_code == 200, r.text
    assert _stored_secret(db_session, "t-a") == "existing-secret"


def test_put_switch_to_stcp_without_secret_generates_one(test_client, db_session, admin_user):
    _seed(db_session)
    db_session.add(
        FrpTunnel(
            id="t-web",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="a-web",
            tunnel_type="https",
            protocol="web",
            local_port=443,
            custom_domains="a.example.test",
            enabled=True,
        )
    )
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-web", json={"tunnel_type": "stcp"}, headers=h)
    assert r.status_code == 200, r.text
    secret = _stored_secret(db_session, "t-web")
    assert secret is not None and len(secret) >= 32


def test_put_new_secret_replaces_the_stored_one(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    new = "a-new-rotated-secret-0123456789"
    r = test_client.put("/api/frp/tunnels/t-a", json={"secret_key": new}, headers=h)
    assert r.status_code == 200, r.text
    assert _stored_secret(db_session, "t-a") == new


def test_put_without_secret_keeps_the_stored_one(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={"local_port": 2222}, headers=h)
    assert r.status_code == 200, r.text
    assert _stored_secret(db_session, "t-a") == "existing-secret"


def test_get_list_get_and_put_answer_without_the_secret(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    listed = test_client.get("/api/frp/tunnels", headers=h)
    assert listed.status_code == 200, listed.text
    assert [t["secretKey"] for t in listed.json()] == [None]
    one = test_client.get("/api/frp/tunnels/t-a", headers=h)
    assert one.status_code == 200, one.text
    assert one.json()["secretKey"] is None
    put = test_client.put("/api/frp/tunnels/t-a", json={"local_port": 2222}, headers=h)
    assert put.status_code == 200, put.text
    assert put.json()["secretKey"] is None
    assert _stored_secret(db_session, "t-a") == "existing-secret"


def test_provision_config_and_visitor_bundle_still_carry_the_secret(
    test_client, db_session, admin_user
):
    # The secret is needed on both tunnel ends: frpc gets it through the provision config,
    # the desktop visitor through the visitor bundle. Only the JSON answers mask it.
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    frpc = test_client.get("/api/frp/provision/srv-a/config", headers=h)
    assert frpc.status_code == 200, frpc.text
    assert 'secretKey = "existing-secret"' in frpc.text
    bundle = test_client.get("/api/frp/generate/visitor-bundle", headers=h)
    assert bundle.status_code == 200, bundle.text
    assert 'secretKey = "existing-secret"' in bundle.json()["toml"]


def test_visitor_bundle_names_the_frps_leaf_beside_the_toml(test_client, db_session, admin_user):
    # The desktop sets the name as transport.tls.serverName itself (R-1121); the text keeps
    # leaving serverName out of [transport.tls], which the desktop's allow-list refuses.
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    bundle = test_client.get("/api/frp/generate/visitor-bundle", headers=h)
    assert bundle.status_code == 200, bundle.text
    assert bundle.json()["frps_tls_name"] == "frps.adminhelper.invalid"
    tls = tomllib.loads(bundle.json()["toml"])["transport"]["tls"]
    assert "serverName" not in tls


def test_stcp_create_generates_secret_and_port_and_masks_the_secret(
    test_client, db_session, admin_user
):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    # No visitor_port, no secret_key -> both auto-assigned; the answer carries no secret.
    r = test_client.post("/api/frp/tunnels", json=_body(name="auto"), headers=h)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["secretKey"] is None
    db_session.expire_all()
    stored = db_session.query(FrpTunnel).filter(FrpTunnel.name == "auto").one()
    assert stored.secret_key and len(stored.secret_key) >= 32
    assert stored.visitor_port and stored.visitor_port != 6000
    assert data["visitorPort"] == stored.visitor_port


# secret_key and visitor_port belong to stcp tunnels only: an https tunnel keeps neither, a switch
# back to stcp gets a fresh secret, and a stored port that another stcp tunnel took meanwhile is
# replaced by a free one. A port the client sends explicitly is still checked (409).

_HTTPS = {"tunnel_type": "https", "protocol": "web", "custom_domains": "a.example.test"}


def _stored(db, tunnel_id: str) -> FrpTunnel:
    db.expire_all()
    return db.query(FrpTunnel).filter(FrpTunnel.id == tunnel_id).one()


def test_put_to_https_clears_secret_and_visitor_port(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json=_HTTPS, headers=h)
    assert r.status_code == 200, r.text
    row = _stored(db_session, "t-a")
    assert (row.secret_key, row.visitor_port) == (None, None)


def test_https_post_stores_no_stcp_fields(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    body = _body(name="web", local_port=443, secret_key="s" * 32, visitor_port=6010, **_HTTPS)
    r = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert r.status_code == 201, r.text
    row = _stored(db_session, r.json()["id"])
    assert (row.secret_key, row.visitor_port) == (None, None)


def test_switch_back_to_stcp_gets_a_new_secret_and_a_free_port(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    assert test_client.put("/api/frp/tunnels/t-a", json=_HTTPS, headers=h).status_code == 200
    taken = test_client.post("/api/frp/tunnels", json=_body(name="other"), headers=h)
    assert taken.status_code == 201, taken.text
    assert _stored(db_session, taken.json()["id"]).visitor_port == 6000  # the freed port
    r = test_client.put("/api/frp/tunnels/t-a", json={"tunnel_type": "stcp"}, headers=h)
    assert r.status_code == 200, r.text
    row = _stored(db_session, "t-a")
    assert row.visitor_port not in (None, 6000)
    assert row.secret_key and row.secret_key != "existing-secret"


def test_old_https_row_with_stcp_fields_heals_on_switch(test_client, db_session, admin_user):
    _seed(db_session)  # t-a: stcp on 6000
    db_session.add(
        FrpTunnel(
            id="t-old",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="old-web",
            tunnel_type="https",
            protocol="web",
            local_port=443,
            secret_key="an-old-secret-from-before-0123",
            visitor_port=6000,
            enabled=True,
        )
    )
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-old", json={"tunnel_type": "stcp"}, headers=h)
    assert r.status_code == 200, r.text
    row = _stored(db_session, "t-old")
    assert row.visitor_port not in (None, 6000)
    assert row.secret_key and row.secret_key != "an-old-secret-from-before-0123"


def test_an_explicitly_sent_taken_port_stays_409(test_client, db_session, admin_user):
    _seed(db_session)
    db_session.add(
        FrpTunnel(
            id="t-old",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="old-web",
            tunnel_type="https",
            protocol="web",
            local_port=443,
            enabled=True,
        )
    )
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put(
        "/api/frp/tunnels/t-old", json={"tunnel_type": "stcp", "visitor_port": 6000}, headers=h
    )
    assert r.status_code == 409, r.text


def test_put_to_https_with_a_taken_port_is_not_a_409(test_client, db_session, admin_user):
    # The port check applies only to a tunnel that ends up stcp: for https the field is
    # dropped anyway, so a port another stcp tunnel holds is no conflict.
    _seed(db_session)
    db_session.add(
        FrpTunnel(
            id="t-b",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="b-ssh",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            secret_key="s" * 32,
            visitor_port=6001,
            enabled=True,
        )
    )
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={**_HTTPS, "visitor_port": 6001}, headers=h)
    assert r.status_code == 200, r.text
    assert _stored(db_session, "t-a").visitor_port is None


# --- R-0656: an unknown connection_id is a 422, a lost race a 409 --------------


def test_create_with_an_unknown_connection_is_422(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(connection_id="missing"), headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "connection_id"]
    assert db_session.query(FrpTunnel).filter_by(name="neu").first() is None


def test_update_to_an_unknown_connection_is_422(test_client, db_session, admin_user):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={"connection_id": "missing"}, headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "connection_id"]
    db_session.expire_all()
    assert db_session.get(FrpTunnel, "t-a").connection_id is None


def test_create_with_an_existing_connection_is_stored(test_client, db_session, admin_user):
    _seed(db_session)
    db_session.add(
        Connection(
            id="c-1", name="conn", kind="ssh", host="a.example.test", port=22, server_id="srv-a"
        )
    )
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(connection_id="c-1"), headers=h)
    assert r.status_code == 201, r.text
    assert db_session.query(FrpTunnel).filter_by(name="neu").one().connection_id == "c-1"


def test_a_lost_race_on_create_is_409(test_client, db_session, admin_user, monkeypatch):
    # The read-then-check misses a concurrent insert; the flush hits the unique constraint.
    _seed(db_session)
    monkeypatch.setattr(tunnel_router, "next_visitor_port", lambda db, **kw: 6000)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(), headers=h)
    assert r.status_code == 409, r.text
    assert db_session.query(FrpTunnel).filter_by(name="neu").first() is None


def test_a_lost_race_on_update_with_an_auto_connection_is_409(
    test_client, db_session, admin_user, monkeypatch
):
    _seed(db_session)
    db_session.add(
        FrpTunnel(
            id="t-b",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="b-ssh",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            secret_key="other-secret",
            visitor_port=6001,
            enabled=True,
        )
    )
    db_session.commit()
    monkeypatch.setattr(tunnel_router, "_port_taken", lambda *a: False)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put(
        "/api/frp/tunnels/t-b",
        json={"visitor_port": 6000, "auto_create_connection": True},
        headers=h,
    )
    assert r.status_code == 409, r.text
    db_session.expire_all()
    assert db_session.get(FrpTunnel, "t-b").visitor_port == 6001
    # The auto-connection stores no name (R-1210): none at all may be left over.
    assert db_session.query(Connection).count() == 0


# R-0570: a visitor port outside 1-65535 stored before R-0533 stayed on a PUT without
# visitor_port, and the auto-connection was created for it (127.0.0.1:70000), a port no
# visitor ever binds. It is replaced like a stored port another tunnel took meanwhile.
def _seed_legacy_port(db, port: int) -> None:
    _seed(db)
    db.add(
        FrpTunnel(
            id="t-old",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="old-ssh",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            secret_key="old-secret",
            visitor_port=port,
            enabled=True,
        )
    )
    db.commit()


def _assigned_port(r) -> int:
    from app.core.config import VISITOR_PORT_END, VISITOR_PORT_START

    port = r.json()["visitorPort"]
    assert VISITOR_PORT_START <= port <= VISITOR_PORT_END and port != 6000, r.text
    return port


def _auto_connection(db, tunnel_id: str) -> Connection:
    db.expire_all()
    tunnel = db.get(FrpTunnel, tunnel_id)
    assert tunnel.connection_id is not None
    return db.get(Connection, tunnel.connection_id)


@pytest.mark.parametrize("legacy", [70000, -1])
def test_a_stored_port_outside_the_range_is_replaced_for_the_auto_connection(
    test_client, db_session, admin_user, legacy
):
    _seed_legacy_port(db_session, legacy)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-old", json={"auto_create_connection": True}, headers=h)
    assert r.status_code == 200, r.text
    port = _assigned_port(r)
    conn = _auto_connection(db_session, "t-old")
    assert (conn.host, conn.port) == ("127.0.0.1", port)


def test_a_stored_port_outside_the_range_is_replaced_on_any_update(
    test_client, db_session, admin_user
):
    _seed_legacy_port(db_session, 70000)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-old", json={"name": "old-renamed"}, headers=h)
    assert r.status_code == 200, r.text
    port = _assigned_port(r)
    db_session.expire_all()
    assert db_session.get(FrpTunnel, "t-old").visitor_port == port


def test_a_stored_port_in_the_range_stays_for_the_auto_connection(
    test_client, db_session, admin_user
):
    _seed(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put("/api/frp/tunnels/t-a", json={"auto_create_connection": True}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["visitorPort"] == 6000
    conn = _auto_connection(db_session, "t-a")
    assert (conn.host, conn.port) == ("127.0.0.1", 6000)


# A custom domain on tunnels of several servers needs one non-empty loadBalancer.group they all
# share; otherwise frps hands it to whichever proxy registers first (R-1311).


def _second_server(db) -> None:
    db.add(Server(id="srv-b", name="serverB", hostname="b.example.test"))
    db.add(
        FrpTunnel(
            id="t-b",
            server_id="srv-b",
            frp_config_id="cfg-1",
            name="b-web",
            tunnel_type="https",
            protocol="web",
            local_port=443,
            custom_domains="shop.example.test",
            enabled=True,
        )
    )
    db.commit()


def test_a_domain_of_another_server_is_409_and_nothing_is_stored(
    test_client, db_session, admin_user
):
    _seed(db_session)
    _second_server(db_session)
    h = _login(test_client, "admin", "adminpass")
    body = _body(
        name="web", local_port=443, **{**_HTTPS, "custom_domains": "x.test, Shop.Example.Test"}
    )
    r = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert r.status_code == 409, r.text
    assert "shop.example.test" in r.json()["detail"]
    db_session.expire_all()
    assert db_session.query(FrpTunnel).count() == 2


def test_a_domain_of_another_server_is_409_on_update(test_client, db_session, admin_user):
    _seed(db_session)
    _second_server(db_session)
    h = _login(test_client, "admin", "adminpass")
    r = test_client.put(
        "/api/frp/tunnels/t-a", json={**_HTTPS, "custom_domains": "shop.example.test"}, headers=h
    )
    assert r.status_code == 409, r.text
    row = _stored(db_session, "t-a")
    assert (row.tunnel_type, row.custom_domains) == ("stcp", None)


def test_a_shared_group_or_the_same_server_may_carry_a_domain(test_client, db_session, admin_user):
    _seed(db_session)
    _second_server(db_session)
    h = _login(test_client, "admin", "adminpass")
    same_server = _body(
        server_id="srv-b",
        name="web2",
        local_port=443,
        **{**_HTTPS, "custom_domains": "shop.example.test"},
    )
    r = test_client.post("/api/frp/tunnels", json=same_server, headers=h)
    assert r.status_code == 201, r.text
    # Once the other server's tunnels are in a group, the same group admits the domain.
    group = {"loadBalancer.group": "shop", "loadBalancer.groupKey": "group-key-placeholder"}
    for tunnel_id in ("t-b", r.json()["id"]):
        r = test_client.put(
            f"/api/frp/tunnels/{tunnel_id}", json={"extra_config": group}, headers=h
        )
        assert r.status_code == 200, r.text
    body = _body(
        name="web",
        local_port=443,
        extra_config=group,
        **{**_HTTPS, "custom_domains": "shop.example.test"},
    )
    r = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert r.status_code == 201, r.text


def test_a_wildcard_or_subdomain_over_a_name_of_another_server_is_409(
    test_client, db_session, admin_user
):
    _seed(db_session)
    _second_server(db_session)
    db_session.get(FrpServerConfig, "cfg-1").subdomain_host = "example.test"
    db_session.commit()
    h = _login(test_client, "admin", "adminpass")
    wildcard = _body(name="web", local_port=443, **{**_HTTPS, "custom_domains": "*.example.test"})
    r = test_client.post("/api/frp/tunnels", json=wildcard, headers=h)
    assert r.status_code == 409, r.text
    assert "of another server" in r.json()["detail"]
    subdomain = _body(name="web", local_port=443, extra_config={"subdomain": "shop"}, **_HTTPS)
    subdomain.pop("custom_domains")
    r = test_client.post("/api/frp/tunnels", json=subdomain, headers=h)
    assert r.status_code == 409, r.text
    assert "shop.example.test" in r.json()["detail"]
    db_session.expire_all()
    assert db_session.query(FrpTunnel).count() == 2


def test_a_disabled_tunnel_carries_no_domain(test_client, db_session, admin_user):
    _seed(db_session)
    _second_server(db_session)
    h = _login(test_client, "admin", "adminpass")
    assert (
        test_client.put("/api/frp/tunnels/t-b", json={"enabled": False}, headers=h).status_code
        == 200
    )
    body = _body(name="web", local_port=443, **{**_HTTPS, "custom_domains": "shop.example.test"})
    r = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert r.status_code == 201, r.text
    r = test_client.put("/api/frp/tunnels/t-b", json={"enabled": True}, headers=h)
    assert r.status_code == 409, r.text


def test_the_config_detail_loads_the_servers_of_its_tunnels_in_one_query(
    test_client, db_session, admin_user
):
    # display_name() reads target_server; without a preload that is one query per tunnel.
    _seed(db_session)
    for i in range(3):
        db_session.add(Server(id=f"srv-{i}", name=f"s{i}", hostname=f"s{i}.example.test"))
        db_session.add(
            FrpTunnel(
                id=f"t-{i}",
                server_id=f"srv-{i}",
                frp_config_id="cfg-1",
                name=f"own-{i}",
                tunnel_type="https",
                protocol="web",
                local_port=80 + i,
                enabled=True,
            )
        )
    db_session.commit()
    db_session.expire_all()
    h = _login(test_client, "admin", "adminpass")

    statements = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", _record)
    try:
        r = test_client.get("/api/frp/server-config/cfg-1", headers=h)
    finally:
        event.remove(connection, "before_cursor_execute", _record)

    assert r.status_code == 200, r.text
    assert len(r.json()["tunnels"]) == 4
    on_servers = [s for s in statements if "FROM servers" in s]
    assert len(on_servers) == 1, on_servers


# --- R-2132: FRP writes that check before they write wait for each other -----


def _waits_for_the_frp_lock(engine, timeout: float = 30.0) -> bool:
    """Whether some session waits for an advisory lock (not for a row or a unique index)."""
    import time

    from sqlalchemy import text

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # A fresh connection per look: pg_stat_activity keeps its snapshot for a transaction.
        with engine.connect() as probe:
            waiting = probe.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                    " AND wait_event_type = 'Lock' AND wait_event = 'advisory'"
                )
            ).scalar()
        if waiting:
            return True
        time.sleep(0.05)
    return False


@contextlib.contextmanager
def _a_writer_holds_the_frp_lock(pg_engine, monkeypatch, tmp_path):
    """A first session holds the FRP lock; requests go through the tunnel route on connections
    of their own. Rows written here are removed at the end."""
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from sqlalchemy import delete, func, select
    from sqlalchemy.orm import sessionmaker

    from app.core.auth import get_current_admin
    from app.core.database import get_db
    from app.main import app
    from app.modules.audit.models import AuditLog
    from app.modules.frp import docker_manager
    from app.modules.frp._helpers import lock_frp_writes

    monkeypatch.setattr(docker_manager, "FRP_CONFIG_DIR", tmp_path)
    tag = uuid.uuid4().hex[:6]
    cfg, a, b = f"cfg-{tag}", f"srv-a-{tag}", f"srv-b-{tag}"
    new_session = sessionmaker(bind=pg_engine)
    with new_session() as setup:
        audit_before = setup.execute(select(func.coalesce(func.max(AuditLog.id), 0))).scalar()
        setup.add(
            FrpServerConfig(
                id=cfg,
                name=cfg,
                server_addr="frps.example.net",
                bind_port=7000,
                auth_token="t" * 32,
            )
        )
        setup.add_all([Server(id=s, name=s, hostname=f"{s}.example.test") for s in (a, b)])
        setup.commit()

    def _db():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    def tunnels() -> list[tuple[str, int | None]]:
        with new_session() as check:
            rows = check.query(FrpTunnel).filter_by(frp_config_id=cfg).order_by(FrpTunnel.name)
            return [(t.name, t.visitor_port) for t in rows]

    first = new_session()
    ex = ThreadPoolExecutor(max_workers=1)
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_admin] = lambda: SimpleNamespace(
        username="admin", is_admin=True
    )
    try:
        lock_frp_writes(first)
        yield SimpleNamespace(
            first=first,
            cfg=cfg,
            a=a,
            b=b,
            post=lambda body: ex.submit(TestClient(app).post, "/api/frp/tunnels", json=body),
            tunnels=tunnels,
        )
    finally:
        # Release the lock first: a waiting request would hold the shutdown.
        first.close()
        ex.shutdown(wait=True)
        app.dependency_overrides.clear()
        with pg_engine.begin() as conn:
            conn.execute(delete(AuditLog).where(AuditLog.id > audit_before))
            conn.execute(delete(FrpTunnel).where(FrpTunnel.frp_config_id == cfg))
            conn.execute(delete(FrpServerConfig).where(FrpServerConfig.id == cfg))
            conn.execute(delete(Server).where(Server.id.in_([a, b])))


def test_a_tunnel_create_waits_for_the_frp_lock_and_takes_the_next_free_port(
    pg_engine, monkeypatch, tmp_path
):
    with _a_writer_holds_the_frp_lock(pg_engine, monkeypatch, tmp_path) as w:
        port = tunnel_router.next_visitor_port(w.first)
        w.first.add(
            FrpTunnel(
                id=f"t-{w.cfg}",
                server_id=w.a,
                frp_config_id=w.cfg,
                name="first",
                tunnel_type="stcp",
                protocol="ssh",
                local_port=22,
                secret_key="first-secret-key-0123",
                visitor_port=port,
                enabled=True,
            )
        )
        w.first.flush()

        second = w.post(_body(server_id=w.b, frp_config_id=w.cfg, name="second"))
        assert _waits_for_the_frp_lock(pg_engine), "the second create must wait for the first"
        assert not second.done()
        w.first.commit()
        resp = second.result(30)

        assert resp.status_code == 201, resp.text
        ports = sorted(port for _, port in w.tunnels())
        assert len(ports) == 2 and len(set(ports)) == 2 and port in ports


def test_a_hostname_on_a_tunnel_created_meanwhile_is_a_conflict(pg_engine, monkeypatch, tmp_path):
    https = {"tunnel_type": "https", "protocol": "web", "local_port": 443}
    with _a_writer_holds_the_frp_lock(pg_engine, monkeypatch, tmp_path) as w:
        w.first.add(
            FrpTunnel(
                id=f"t-{w.cfg}",
                server_id=w.a,
                frp_config_id=w.cfg,
                name="first",
                custom_domains="race.example.net",
                enabled=True,
                **https,
            )
        )
        w.first.flush()

        second = w.post(
            _body(
                server_id=w.b,
                frp_config_id=w.cfg,
                name="second",
                custom_domains="race.example.net",
                **https,
            )
        )
        assert _waits_for_the_frp_lock(pg_engine), "the second create must wait for the first"
        assert not second.done()
        w.first.commit()
        resp = second.result(30)

        assert resp.status_code == 409, resp.text
        assert [name for name, _ in w.tunnels()] == ["first"]


def test_a_chosen_port_taken_meanwhile_is_chosen_anew_once(
    test_client, db_session, admin_user, monkeypatch
):
    # A writer outside the lock took the port between the choice and the flush.
    _seed(db_session)
    choices = iter([6000, 6001])
    monkeypatch.setattr(tunnel_router, "next_visitor_port", lambda db, **kw: next(choices))
    h = _login(test_client, "admin", "adminpass")
    r = test_client.post("/api/frp/tunnels", json=_body(), headers=h)
    assert r.status_code == 201, r.text
    assert db_session.query(FrpTunnel).filter_by(name="neu").one().visitor_port == 6001
