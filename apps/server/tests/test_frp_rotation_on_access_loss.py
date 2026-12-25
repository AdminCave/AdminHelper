# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""R-1953: when a user loses access, the STCP tunnels they could open get new keys.

Losing an assigned server, the admin role, the account or a device each rotates the
secret_key of the tunnels the user saw before (an admin: all of them), and only those;
a change that takes nothing away rotates nothing."""

from __future__ import annotations

import pytest

from app.core import config
from app.core.auth import hash_password
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.servers.models import Server
from app.modules.users.models import User
from tests.test_certificate_check import _bearer, _leaf, _record

KEYS = {"t1": "key-of-tunnel-one-0123456789", "t2": "key-of-tunnel-two-0123456789"}
KEYS["t3"] = "key-of-tunnel-three-01234567"


@pytest.fixture(autouse=True)
def _enforced(monkeypatch):
    monkeypatch.setattr(config, "MTLS_ENFORCE", True)


@pytest.fixture()
def tunnels(db_session, normal_user):
    """s1 and s2 belong to the viewer, s3 does not; t4 is an https tunnel without a key, t5 an
    old STCP row without one, which the generator leaves out and a rotation must not arm."""
    db_session.add(
        FrpServerConfig(id="c1", name="C", server_addr="frps.example.net", auth_token="t" * 32)
    )
    servers = [Server(id=f"s{n}", name=f"host{n}") for n in (1, 2, 3)]
    db_session.add_all(servers)
    db_session.flush()
    for n in (1, 2, 3):
        db_session.add(
            FrpTunnel(
                id=f"t{n}",
                server_id=f"s{n}",
                frp_config_id="c1",
                name="",
                tunnel_type="stcp",
                protocol="ssh",
                local_port=22,
                secret_key=KEYS[f"t{n}"],
                visitor_port=6000 + n,
            )
        )
    db_session.add(
        FrpTunnel(
            id="t4",
            server_id="s1",
            frp_config_id="c1",
            name="",
            tunnel_type="https",
            protocol="web",
            local_port=80,
            custom_domains="t4.example.net",
        )
    )
    db_session.add(
        FrpTunnel(
            id="t5",
            server_id="s1",
            frp_config_id="c1",
            name="",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=2222,
        )
    )
    normal_user.servers = servers[:2]
    db_session.commit()


def _rotated(db) -> set[str]:
    db.expire_all()
    keys = {t.id: t.secret_key for t in db.query(FrpTunnel).all()}
    assert keys["t4"] is None
    assert keys["t5"] is None
    return {tid for tid, key in KEYS.items() if keys[tid] != key}


def _admin():
    headers, _ = _leaf("admin")
    return {**_bearer("admin"), **headers}


def test_losing_an_assigned_server_rotates_its_tunnels(
    test_client, db_session, admin_user, normal_user, tunnels
):
    resp = test_client.put(
        f"/api/users/{normal_user.id}", json={"server_ids": ["s2"]}, headers=_admin()
    )
    assert resp.status_code == 200, resp.text
    assert _rotated(db_session) == {"t1"}


def test_a_change_that_takes_nothing_away_rotates_nothing(
    test_client, db_session, admin_user, normal_user, tunnels
):
    for change in (
        {"server_ids": ["s1", "s2", "s3"]},
        {"password": "a-new-password-0123"},
        {"is_admin": True},
    ):
        resp = test_client.put(f"/api/users/{normal_user.id}", json=change, headers=_admin())
        assert resp.status_code == 200, resp.text
    assert _rotated(db_session) == set()


def test_losing_the_admin_role_rotates_every_tunnel(test_client, db_session, admin_user, tunnels):
    other = User(username="boss", hashed_password=hash_password("bosspass"), is_admin=True)
    db_session.add(other)
    db_session.commit()

    resp = test_client.put(f"/api/users/{other.id}", json={"is_admin": False}, headers=_admin())
    assert resp.status_code == 200, resp.text
    assert _rotated(db_session) == {"t1", "t2", "t3"}


def test_deleting_a_user_rotates_the_tunnels_they_saw(
    test_client, db_session, admin_user, normal_user, tunnels
):
    resp = test_client.delete(f"/api/users/{normal_user.id}", headers=_admin())
    assert resp.status_code == 204, resp.text
    assert _rotated(db_session) == {"t1", "t2"}


def test_an_admin_revoking_a_device_rotates_the_tunnels_of_its_user(
    test_client, db_session, admin_user, normal_user, tunnels
):
    _, cert = _leaf("viewer")
    line = _record(db_session, cert, "viewer")

    resp = test_client.delete(f"/api/users/{normal_user.id}/devices/{line.id}", headers=_admin())
    assert resp.status_code == 204, resp.text
    assert _rotated(db_session) == {"t1", "t2"}


def test_a_device_revoking_itself_rotates_the_tunnels_of_its_user(
    test_client, db_session, admin_user, normal_user, tunnels
):
    headers, cert = _leaf("viewer")
    _record(db_session, cert, "viewer")

    resp = test_client.post("/api/enrollment/self/revoke", headers=headers)
    assert resp.status_code == 204, resp.text
    assert _rotated(db_session) == {"t1", "t2"}


def test_revoking_a_device_already_revoked_rotates_nothing(
    test_client, db_session, admin_user, normal_user, tunnels
):
    _, cert = _leaf("viewer")
    line = _record(db_session, cert, "viewer", revoked=True)

    resp = test_client.delete(f"/api/users/{normal_user.id}/devices/{line.id}", headers=_admin())
    assert resp.status_code == 204, resp.text
    assert _rotated(db_session) == set()
