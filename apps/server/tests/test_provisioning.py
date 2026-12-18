# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the server provisioning flow (FRP-independent).

Depending on the configuration, the activate endpoint returns:
- apiKey (always): server read API key
- monitorApiKey (if the monitor service is reachable)
- frp (if FRP is configured; without an active tunnel the config carries no tunnel
  and no frps token)

Mocks the HTTP call to the monitoring service via pytest-httpx.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import secrets
import uuid

import pytest

from app.core import config
from app.core.auth import hash_api_key
from app.core.config import MONITOR_SERVICE_URL
from app.modules.api_keys.models import ApiKey
from app.modules.audit.models import AuditLog
from app.modules.enrollment.models import EnrollmentToken
from app.modules.frp import docker_manager
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.frp.proxy_key import proxy_key, proxy_key_hash
from app.modules.provisioning.models import ProvisionToken
from app.modules.servers.models import Server

# ---------------------------------------------------------------------------
# Fixtures & Helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def monitor_key_set(monkeypatch):
    """Sets MONITOR_API_KEY in app.core.config so the HTTP call is actually
    attempted. Without this fixture the helper bails out early with None, and a
    registered pytest-httpx mock would stay unconsumed (which pytest-httpx
    flags as a teardown error).
    """
    monkeypatch.setattr(config, "MONITOR_API_KEY", "test-internal-key")


def _make_server(db, *, sid: str = "srv-prov", name: str = "test-srv"):
    srv = Server(id=sid, name=name, hostname=f"{name}.example.test")
    db.add(srv)
    db.commit()
    db.refresh(srv)
    return srv


def _make_token(
    db, *, server_id: str, lifetime: datetime.timedelta = datetime.timedelta(hours=24)
) -> str:
    """Creates a provision token in the DB and returns the raw value."""
    raw = f"adminhelper_prov_{secrets.token_urlsafe(16)}"
    token = ProvisionToken(
        id=str(uuid.uuid4()),
        server_id=server_id,
        hashed_token=hash_api_key(raw),
        expires_at=datetime.datetime.now(datetime.UTC) + lifetime,
    )
    db.add(token)
    db.commit()
    return raw


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestProvisionTokenLifecycle:
    def test_create_token_returns_raw(self, test_client, admin_user, db_session):
        srv = _make_server(db_session)
        login = test_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "adminpass"},
        )
        assert login.status_code == 200, login.text
        access = login.json()["access_token"]

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/token",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["token"].startswith("adminhelper_prov_")
        assert body["serverId"] == srv.id
        assert body["serverName"] == srv.name

    def test_token_timestamps_are_rfc3339_utc(self, test_client, admin_user, db_session):
        # format: date-time promises an offset (R-0064): the API writes UTC with Z.
        srv = _make_server(db_session)
        login = test_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "adminpass"},
        )
        assert login.status_code == 200, login.text
        h = {"Authorization": f"Bearer {login.json()['access_token']}"}

        res = test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h)
        assert res.status_code == 200, res.text
        assert res.json()["expiresAt"].endswith("Z"), res.text

        listed = test_client.get(f"/api/servers/{srv.id}/provision/tokens", headers=h)
        assert listed.status_code == 200, listed.text
        assert len(listed.json()) == 1, listed.text
        row = listed.json()[0]
        assert row["expiresAt"].endswith("Z") and row["createdAt"].endswith("Z"), row
        assert row["usedAt"] is None


class TestProvisionTokenRevocation:
    @staticmethod
    def _login(client, username="admin", password="adminpass"):
        r = client.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_a_new_token_leaves_the_tokens_of_other_servers(
        self, test_client, admin_user, db_session
    ):
        srv_a = _make_server(db_session, sid="srv-a", name="server-a")
        srv_b = _make_server(db_session, sid="srv-b", name="server-b")
        _make_token(db_session, server_id=srv_b.id)
        _make_token(db_session, server_id=srv_a.id)

        res = test_client.post(
            f"/api/servers/{srv_a.id}/provision/token", headers=self._login(test_client)
        )
        assert res.status_code == 200, res.text

        by_server = {
            sid: db_session.query(ProvisionToken).filter(ProvisionToken.server_id == sid).count()
            for sid in (srv_a.id, srv_b.id)
        }
        assert by_server == {srv_a.id: 1, srv_b.id: 1}

    def test_a_used_token_stays_when_a_new_one_is_minted(self, test_client, admin_user, db_session):
        srv = _make_server(db_session)
        _make_token(db_session, server_id=srv.id)
        db_session.query(ProvisionToken).update(
            {ProvisionToken.used_at: datetime.datetime.now(datetime.UTC).replace(tzinfo=None)}
        )
        db_session.commit()

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/token", headers=self._login(test_client)
        )
        assert res.status_code == 200, res.text
        assert db_session.query(ProvisionToken).count() == 2

    def test_a_token_of_another_server_or_an_unknown_one_is_not_found(
        self, test_client, admin_user, db_session
    ):
        srv_a = _make_server(db_session, sid="srv-a", name="server-a")
        srv_b = _make_server(db_session, sid="srv-b", name="server-b")
        _make_token(db_session, server_id=srv_b.id)
        tid = db_session.query(ProvisionToken).one().id
        h = self._login(test_client)

        for path in (f"{srv_a.id}/provision/tokens/{tid}", f"{srv_b.id}/provision/tokens/nope"):
            assert test_client.delete(f"/api/servers/{path}", headers=h).status_code == 404
        assert db_session.query(ProvisionToken).count() == 1

    def test_only_an_admin_revokes_a_token(self, test_client, admin_user, normal_user, db_session):
        srv = _make_server(db_session)
        _make_token(db_session, server_id=srv.id)
        tid = db_session.query(ProvisionToken).one().id

        res = test_client.delete(
            f"/api/servers/{srv.id}/provision/tokens/{tid}",
            headers=self._login(test_client, "viewer", "viewerpass"),
        )
        assert res.status_code == 403, res.text
        assert db_session.query(ProvisionToken).count() == 1


class TestProvisionActivate:
    def test_activate_minimal_monitor_down(
        self, test_client, db_session, monitor_key_set, httpx_mock
    ):
        """Server without FRP tunnels + monitor service responds 503:
        the endpoint still returns 200 with the server API key, without monitor/FRP."""
        srv = _make_server(db_session)
        raw = _make_token(db_session, server_id=srv.id)

        httpx_mock.add_response(
            url=f"{MONITOR_SERVICE_URL.rstrip('/')}/agent-keys/{srv.id}",
            method="POST",
            status_code=503,
        )

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["serverName"] == srv.name
        assert body["apiKey"]
        assert body["monitorApiKey"] is None
        assert body["monitorUrl"] is None
        assert body["frp"] is None

        keys = db_session.query(ApiKey).all()
        assert len(keys) == 1
        assert keys[0].permission == "read"

    def test_activate_no_monitor_key_configured(self, test_client, db_session):
        """MONITOR_API_KEY empty (default): the helper bails out before the HTTP
        call, no mock needed, monitorApiKey stays None."""
        srv = _make_server(db_session, sid="srv-no-key", name="no-key")
        raw = _make_token(db_session, server_id=srv.id)

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["apiKey"]
        assert body["monitorApiKey"] is None
        assert body["frp"] is None

    def test_activate_with_monitor(self, test_client, db_session, monitor_key_set, httpx_mock):
        srv = _make_server(db_session, sid="srv-with-mon", name="with-mon")
        raw = _make_token(db_session, server_id=srv.id)

        httpx_mock.add_response(
            url=f"{MONITOR_SERVICE_URL.rstrip('/')}/agent-keys/{srv.id}",
            method="POST",
            json={"apiKey": "mocked-monitor-key-xyz", "id": "key-1", "serverId": srv.id},
        )

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["monitorApiKey"] == "mocked-monitor-key-xyz"
        # Server-relative path; the agent joins it to its own trusted server URL.
        assert body["monitorUrl"] == "/api/monitoring"

    def test_activate_mints_enrollment_token(self, test_client, db_session):
        """Activate also mints a one-time tunnel-scoped enrollment token (A4) so
        the agent can fetch its mTLS client cert from the ca-issuer next."""
        srv = _make_server(db_session, sid="srv-enroll", name="enroll-srv")
        raw = _make_token(db_session, server_id=srv.id)

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 200, res.text
        enroll = res.json()["enrollment"]
        assert enroll["subjectId"] == srv.id
        assert enroll["scope"] == "tunnel"
        assert enroll["enrollPort"] == 8444
        assert enroll["token"]

        # The minted row is consumable: hashed with the same SHA-256 the ca-issuer
        # consumes by, tunnel scope, stable server_id as identity, still valid.
        row = (
            db_session.query(EnrollmentToken)
            .filter(EnrollmentToken.hashed_token == hash_api_key(enroll["token"]))
            .one()
        )
        assert row.subject_id == srv.id
        assert row.scope == "tunnel"
        assert row.used_at is None
        assert row.is_valid()

    def test_activate_wrong_token_fails(self, test_client, db_session):
        srv = _make_server(db_session)
        _make_token(db_session, server_id=srv.id)

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": "definitely-wrong"},
        )
        assert res.status_code == 401

    @pytest.mark.parametrize(
        "lifetime", [datetime.timedelta(seconds=-1), datetime.timedelta(days=-3)], ids=["1s", "3d"]
    )
    def test_activate_expired_token_fails_and_issues_no_key(
        self, test_client, db_session, lifetime
    ):
        srv = _make_server(db_session)
        raw = _make_token(db_session, server_id=srv.id, lifetime=lifetime)

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )

        assert res.status_code == 401, res.text
        assert db_session.query(ApiKey).filter(ApiKey.server_id == srv.id).count() == 0
        token = db_session.query(ProvisionToken).filter_by(server_id=srv.id).one()
        assert token.used_at is None

    def test_activate_without_token_header_fails(self, test_client, db_session):
        srv = _make_server(db_session)
        res = test_client.post(f"/api/servers/{srv.id}/provision/activate")
        assert res.status_code == 401

    def test_activate_token_used_twice_fails(
        self, test_client, db_session, monitor_key_set, httpx_mock
    ):
        srv = _make_server(db_session)
        raw = _make_token(db_session, server_id=srv.id)

        httpx_mock.add_response(
            url=f"{MONITOR_SERVICE_URL.rstrip('/')}/agent-keys/{srv.id}",
            method="POST",
            status_code=503,
        )

        res1 = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res1.status_code == 200, res1.text

        # Second attempt fails before the helper call — no mock needed.
        res2 = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res2.status_code == 401

    def test_activate_token_for_wrong_server_fails(self, test_client, db_session):
        srv_a = _make_server(db_session, sid="srv-a", name="server-a")
        srv_b = _make_server(db_session, sid="srv-b", name="server-b")
        raw = _make_token(db_session, server_id=srv_a.id)

        res = test_client.post(
            f"/api/servers/{srv_b.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 403

    def test_a_new_provisioning_replaces_the_agent_key(self, test_client, db_session):
        # R-0279: the agent installed by the new provisioning holds the server's key; the
        # key of the earlier one stops working.
        srv = _make_server(db_session, sid="srv-again", name="again")
        first = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": _make_token(db_session, server_id=srv.id)},
        )
        assert first.status_code == 200, first.text
        old_key = first.json()["apiKey"]
        old_id = db_session.query(ApiKey).filter(ApiKey.server_id == srv.id).one().id

        second = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": _make_token(db_session, server_id=srv.id)},
        )
        assert second.status_code == 200, second.text
        new_key = second.json()["apiKey"]

        hash_url = f"/api/frp/provision/{srv.id}/config-hash"
        assert test_client.get(hash_url, headers={"X-API-Key": old_key}).status_code == 401
        # Accepted: without an FRP config the route answers a null hash, past the key check.
        accepted = test_client.get(hash_url, headers={"X-API-Key": new_key})
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["hash"] is None
        assert db_session.query(ApiKey).filter(ApiKey.server_id == srv.id).count() == 1
        rows = db_session.query(AuditLog).filter(AuditLog.action == "apikey.deleted").all()
        assert [row.object_id for row in rows] == [str(old_id)]

    def test_a_provisioning_leaves_the_keys_of_other_servers_and_global_keys(
        self, test_client, db_session
    ):
        srv = _make_server(db_session, sid="srv-mine", name="mine")
        other = _make_server(db_session, sid="srv-other", name="other")
        db_session.add(ApiKey(name="global", hashed_key=hash_api_key("g"), permission="read"))
        db_session.add(
            ApiKey(
                name="agent-other",
                hashed_key=hash_api_key("o"),
                permission="read",
                server_id=other.id,
            )
        )
        db_session.commit()

        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": _make_token(db_session, server_id=srv.id)},
        )
        assert res.status_code == 200, res.text
        names = sorted(k.name for k in db_session.query(ApiKey).all())
        assert names == ["agent-mine", "agent-other", "global"]

    @pytest.mark.parametrize(
        "inactive,active",
        [
            pytest.param(None, {}, id="no-tunnel"),
            pytest.param({"enabled": False}, {"enabled": True}, id="disabled"),
            pytest.param(
                {"secret_key": None}, {"secret_key": "prov-stcp-secret"}, id="stcp-without-secret"
            ),
        ],
    )
    def test_without_an_active_tunnel_the_frp_bundle_is_the_sync_text_without_credentials(
        self, test_client, db_session, inactive, active
    ):
        # R-0398: with an FRP config the bundle carries the text the frpc sync serves,
        # also without an active tunnel: then no tunnel and no frps token, an agent of any
        # version writes its sync config with the new API key along with it, and its hash
        # is the sync's, so the next sync has nothing to do. Without an FRP config there
        # is no bundle.
        srv = _make_server(db_session, sid="srv-frp", name="frp-host")

        def activate() -> tuple[dict | None, dict[str, str]]:
            res = test_client.post(
                f"/api/servers/{srv.id}/provision/activate",
                headers={"X-Provision-Token": _make_token(db_session, server_id=srv.id)},
            )
            assert res.status_code == 200, res.text
            return res.json()["frp"], {"X-API-Key": res.json()["apiKey"]}

        def bundle_text_is_the_sync_text(frp: dict | None, key: dict[str, str]) -> bytes:
            assert frp is not None
            assert frp["pkiBundle"] == ""
            text = base64.b64decode(frp["config"])
            served = test_client.get(f"/api/frp/provision/{srv.id}/config", headers=key)
            assert served.status_code == 200, served.text
            assert text == served.content
            hashed = test_client.get(f"/api/frp/provision/{srv.id}/config-hash", headers=key)
            assert hashed.status_code == 200, hashed.text
            assert hashed.json()["hash"] == hashlib.sha256(text).hexdigest()
            return text

        frp, _ = activate()
        assert frp is None

        db_session.add(
            FrpServerConfig(
                id="cfg-prov",
                name="Default",
                server_addr="frps.example.test",
                bind_port=7000,
                auth_token="prov-frps-auth-token",
            )
        )
        tunnel_fields = {
            "id": "t-prov",
            "server_id": srv.id,
            "frp_config_id": "cfg-prov",
            "name": "prov-ssh",
            "tunnel_type": "stcp",
            "protocol": "ssh",
            "local_port": 22,
            "secret_key": "prov-stcp-secret",
            "enabled": True,
        }
        tunnel = None
        if inactive is not None:
            tunnel = FrpTunnel(**{**tunnel_fields, **inactive})
            db_session.add(tunnel)
        db_session.commit()

        off = bundle_text_is_the_sync_text(*activate())
        assert b"[[proxies]]" not in off
        assert b"auth.token" not in off
        assert b"prov-frps-auth-token" not in off

        if tunnel is None:
            db_session.add(FrpTunnel(**tunnel_fields))
        for attr, value in active.items():
            setattr(tunnel, attr, value)
        db_session.commit()
        on = bundle_text_is_the_sync_text(*activate())
        assert b"[[proxies]]" in on
        assert b'auth.token = "prov-frps-auth-token"' in on

    def test_each_provisioning_hands_out_a_new_proxy_key(
        self, test_client, db_session, tmp_path, monkeypatch
    ):
        # R-1316: a new provisioning raises the server's key generation before the bundle,
        # so the bundle, the sync and the frps policy all carry the new key, and the key
        # of the earlier installation stops at frps.
        monkeypatch.setattr(docker_manager, "FRP_CONFIG_DIR", tmp_path)
        srv = _make_server(db_session, sid="srv-gen", name="gen-host")
        db_session.add(
            FrpServerConfig(
                id="cfg-gen",
                name="Default",
                server_addr="frps.example.test",
                bind_port=7000,
                auth_token="gen-frps-auth-token",
            )
        )
        db_session.add(
            FrpTunnel(
                id="t-gen",
                server_id=srv.id,
                frp_config_id="cfg-gen",
                name="gen-ssh",
                tunnel_type="stcp",
                protocol="ssh",
                local_port=22,
                secret_key="gen-stcp-secret",
                enabled=True,
            )
        )
        db_session.commit()

        for generation in (1, 2):
            res = test_client.post(
                f"/api/servers/{srv.id}/provision/activate",
                headers={"X-Provision-Token": _make_token(db_session, server_id=srv.id)},
            )
            assert res.status_code == 200, res.text
            bundle = base64.b64decode(res.json()["frp"]["config"]).decode()
            assert proxy_key(srv.id, generation) in bundle
            assert proxy_key(srv.id, generation - 1) not in bundle
            policy = json.loads((tmp_path / docker_manager.POLICY_FILE).read_text())
            assert policy["servers"][srv.id]["keyHash"] == proxy_key_hash(srv.id, generation)
            db_session.expire_all()
            assert db_session.get(Server, srv.id).frp_key_generation == generation


class TestProvisionActivateConcurrency:
    """TOCTOU protection: a one-time token must never create a key more than once."""

    def test_conditional_consume_is_atomic(self, test_client, db_session):
        srv = _make_server(db_session, sid="srv-toctou", name="toctou")
        _make_token(db_session, server_id=srv.id)
        token = db_session.query(ProvisionToken).filter(ProvisionToken.server_id == srv.id).first()

        def consume() -> int:
            return (
                db_session.query(ProvisionToken)
                .filter(ProvisionToken.id == token.id, ProvisionToken.used_at.is_(None))
                .update(
                    {ProvisionToken.used_at: datetime.datetime.now(datetime.UTC)},
                    synchronize_session=False,
                )
            )

        # Exactly one consume wins; every other race participant gets rowcount 0.
        assert consume() == 1
        assert consume() == 0

    def test_activate_loses_race_returns_409_and_no_key(self, test_client, db_session, monkeypatch):
        srv = _make_server(db_session, sid="srv-race", name="race")
        raw = _make_token(db_session, server_id=srv.id)

        # Simulate: a concurrent request has already consumed the token while
        # this request still saw used_at=None in is_valid().
        token = db_session.query(ProvisionToken).filter(ProvisionToken.server_id == srv.id).first()
        token.used_at = datetime.datetime.now(datetime.UTC)
        db_session.commit()
        monkeypatch.setattr(ProvisionToken, "is_valid", lambda self: True)

        before = db_session.query(ApiKey).count()
        res = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert res.status_code == 409, res.text
        # Fail-closed: on a lost race NO read API key is created.
        assert db_session.query(ApiKey).count() == before

    def test_activate_twice_issues_only_one_key(
        self, test_client, db_session, monitor_key_set, httpx_mock
    ):
        srv = _make_server(db_session, sid="srv-once", name="once")
        raw = _make_token(db_session, server_id=srv.id)
        httpx_mock.add_response(
            url=f"{MONITOR_SERVICE_URL.rstrip('/')}/agent-keys/{srv.id}",
            method="POST",
            status_code=503,
        )
        before = db_session.query(ApiKey).count()
        r1 = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert r1.status_code == 200, r1.text
        assert db_session.query(ApiKey).count() == before + 1
        # Second attempt creates no further key (401 from is_valid or 409 from the guard).
        r2 = test_client.post(
            f"/api/servers/{srv.id}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert r2.status_code in (401, 409)
        assert db_session.query(ApiKey).count() == before + 1


# ---------------------------------------------------------------------------
# R-0291: two activations of one server go one after the other
# ---------------------------------------------------------------------------


def _waits_for(engine, blocker_pid: int, timeout: float = 30.0) -> bool:
    """Whether some session waits for a lock that ``blocker_pid`` holds."""
    import time

    from sqlalchemy import text

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # A fresh connection per look: pg_stat_activity keeps its snapshot for a transaction.
        with engine.connect() as probe:
            waiting = probe.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity WHERE :pid = ANY(pg_blocking_pids(pid))"
                ),
                {"pid": blocker_pid},
            ).scalar()
        if waiting:
            return True
        time.sleep(0.05)
    return False


def test_a_second_activation_waits_for_the_first_and_one_key_stays(pg_engine):
    # Two real connections: the first activation holds the server row as the route does
    # and has written its key; the second goes through the route, waits, and then
    # replaces that key. Rows written here are removed at the end.
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from sqlalchemy import delete, func, select, text
    from sqlalchemy.orm import sessionmaker

    from app.core.database import get_db
    from app.main import app

    sid = f"srv-twice-{uuid.uuid4().hex[:6]}"
    new_session = sessionmaker(bind=pg_engine)
    with new_session() as setup:
        audit_before = setup.execute(select(func.coalesce(func.max(AuditLog.id), 0))).scalar()
        setup.add(Server(id=sid, name=sid, hostname=f"{sid}.example.test"))
        setup.commit()
        raw = _make_token(setup, server_id=sid)

    def _db():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    first = new_session()
    ex = ThreadPoolExecutor(max_workers=1)
    app.dependency_overrides[get_db] = _db
    try:
        first.query(Server).filter(Server.id == sid).with_for_update(key_share=True).one()
        first.add(
            ApiKey(
                name=f"agent-{sid}",
                hashed_key=hash_api_key("first" + sid),
                permission="read",
                server_id=sid,
            )
        )
        first.flush()
        first_pid = first.execute(text("SELECT pg_backend_pid()")).scalar()

        second = ex.submit(
            TestClient(app).post,
            f"/api/servers/{sid}/provision/activate",
            headers={"X-Provision-Token": raw},
        )
        assert _waits_for(pg_engine, first_pid), "the second activation must wait for the first"
        assert not second.done()
        first.commit()
        resp = second.result(30)
        assert resp.status_code == 200, resp.text

        with new_session() as check:
            keys = check.query(ApiKey).filter(ApiKey.server_id == sid).all()
            assert [k.hashed_key for k in keys] == [hash_api_key(resp.json()["apiKey"])]
    finally:
        # Release the server row first: a waiting activation would hold the shutdown.
        first.close()
        ex.shutdown(wait=True)
        app.dependency_overrides.clear()
        with pg_engine.begin() as conn:
            conn.execute(delete(AuditLog).where(AuditLog.id > audit_before))
            conn.execute(delete(ApiKey).where(ApiKey.server_id == sid))
            conn.execute(delete(ProvisionToken).where(ProvisionToken.server_id == sid))
            conn.execute(delete(EnrollmentToken).where(EnrollmentToken.subject_id == sid))
            conn.execute(delete(Server).where(Server.id == sid))


# ---------------------------------------------------------------------------
# R-0311: what the agent gets comes from one activation
# ---------------------------------------------------------------------------


def _a_session_waits_for_a_lock(engine, timeout: float = 30.0) -> bool:
    import time

    from sqlalchemy import text

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with engine.connect() as probe:
            waiting = probe.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            ).scalar()
        if waiting:
            return True
        time.sleep(0.05)
    return False


def test_two_activations_hand_out_the_keys_of_one_of_them(pg_engine, monkeypatch):
    # Pins today's behaviour; it changes with R-1999.
    # The monitoring service as a stand-in with its rule: one key per server, a new one
    # replaces the old. The first activation stops at its monitor key; the second has to
    # wait for it, and in the end the valid API key and the valid monitor key both come
    # from the second. Rows written here are removed at the end.
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from sqlalchemy import delete, func, select
    from sqlalchemy.orm import sessionmaker

    import app.modules.provisioning.router as prov
    from app.core.database import get_db
    from app.main import app

    sid = f"srv-keys-{uuid.uuid4().hex[:6]}"
    new_session = sessionmaker(bind=pg_engine)
    with new_session() as setup:
        audit_before = setup.execute(select(func.coalesce(func.max(AuditLog.id), 0))).scalar()
        setup.add(Server(id=sid, name=sid, hostname=f"{sid}.example.test"))
        setup.commit()
        token_a, token_b = _make_token(setup, server_id=sid), _make_token(setup, server_id=sid)

    monitoring: dict[str, str] = {}
    calls = {"n": 0}
    paused, release = threading.Event(), threading.Event()

    def monitor_key(server_id, timeout=5.0):
        calls["n"] += 1
        if calls["n"] == 1:
            paused.set()
            release.wait(30)
        monitoring[server_id] = f"mk-{uuid.uuid4().hex[:8]}"
        return monitoring[server_id]

    monkeypatch.setattr(prov, "fetch_or_skip_monitor_key", monitor_key)

    def _db():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    url = f"/api/servers/{sid}/provision/activate"
    app.dependency_overrides[get_db] = _db
    ex = ThreadPoolExecutor(max_workers=2)
    try:
        first = ex.submit(TestClient(app).post, url, headers={"X-Provision-Token": token_a})
        assert paused.wait(30)
        second = ex.submit(TestClient(app).post, url, headers={"X-Provision-Token": token_b})
        assert _a_session_waits_for_a_lock(pg_engine), "the second activation must wait"
        assert not second.done()
        release.set()
        assert first.result(30).status_code == 200
        b = second.result(30)
        assert b.status_code == 200, b.text
        with new_session() as check:
            current = check.query(ApiKey).filter(ApiKey.server_id == sid).one().hashed_key
        assert current == hash_api_key(b.json()["apiKey"])
        assert monitoring[sid] == b.json()["monitorApiKey"]
    finally:
        release.set()
        ex.shutdown(wait=True)
        app.dependency_overrides.clear()
        with pg_engine.begin() as conn:
            conn.execute(delete(AuditLog).where(AuditLog.id > audit_before))
            conn.execute(delete(ApiKey).where(ApiKey.server_id == sid))
            conn.execute(delete(ProvisionToken).where(ProvisionToken.server_id == sid))
            conn.execute(delete(EnrollmentToken).where(EnrollmentToken.subject_id == sid))
            conn.execute(delete(Server).where(Server.id == sid))


# ---------------------------------------------------------------------------
# R-0322: deleting a server waits for an activation without holding the identity


def test_a_server_delete_waits_for_an_activation_without_holding_the_identity(
    pg_engine, monkeypatch
):
    # Three real connections: an activation holds the server row as the route does (over
    # its monitor call), the delete goes through the route and waits for it, and the
    # identity lock of the server's agent stays free meanwhile, so an enrollment or a
    # renewal at the ca-issuer does not wait behind the delete. Rows written here are
    # removed at the end.
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from sqlalchemy import delete, func, select, text
    from sqlalchemy.orm import sessionmaker

    from app.core.auth import get_current_admin
    from app.core.database import get_db
    from app.core.identity import SCOPE_AGENT
    from app.main import app
    from app.modules.enrollment.models import RevokedIdentity, is_identity_revoked
    from app.modules.servers import router as servers_router

    # The delete handler best-effort calls the monitoring cleanup; stub it out.
    monkeypatch.setattr(servers_router, "monitoring_request", lambda *a, **k: None)
    sid = f"srv-delete-{uuid.uuid4().hex[:6]}"
    new_session = sessionmaker(bind=pg_engine)
    with new_session() as setup:
        audit_before = setup.execute(select(func.coalesce(func.max(AuditLog.id), 0))).scalar()
        setup.add(Server(id=sid, name=sid, hostname=f"{sid}.example.test"))
        setup.commit()

    def _db():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    activation = new_session()
    ex = ThreadPoolExecutor(max_workers=1)
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_admin] = lambda: SimpleNamespace(
        username="admin", is_admin=True
    )
    try:
        activation.query(Server).filter(Server.id == sid).with_for_update(key_share=True).one()
        activation.add(
            ApiKey(
                name=f"agent-{sid}",
                hashed_key=hash_api_key("activation" + sid),
                permission="read",
                server_id=sid,
            )
        )
        activation.flush()
        activation_pid = activation.execute(text("SELECT pg_backend_pid()")).scalar()

        deleting = ex.submit(TestClient(app).delete, f"/api/servers/{sid}")
        assert _waits_for(pg_engine, activation_pid), "the delete must wait for the activation"
        with pg_engine.connect() as renewal:
            free = renewal.execute(
                text("SELECT pg_try_advisory_xact_lock(hashtext(:s), hashtext(:c))"),
                {"s": sid, "c": SCOPE_AGENT},
            ).scalar()
            renewal.rollback()
        assert free, "the identity lock must stay free while the delete waits"
        assert not deleting.done()

        activation.commit()
        resp = deleting.result(30)
        assert resp.status_code == 204, resp.text
        with new_session() as check:
            assert is_identity_revoked(check, sid, SCOPE_AGENT)
            assert check.get(Server, sid) is None
    finally:
        # Release the server row first: the waiting delete would hold the shutdown.
        activation.close()
        ex.shutdown(wait=True)
        app.dependency_overrides.clear()
        with pg_engine.begin() as conn:
            conn.execute(delete(AuditLog).where(AuditLog.id > audit_before))
            conn.execute(delete(ApiKey).where(ApiKey.server_id == sid))
            conn.execute(delete(RevokedIdentity).where(RevokedIdentity.subject_id == sid))
            conn.execute(delete(Server).where(Server.id == sid))


def test_a_failing_db_step_replaces_no_monitor_key(test_client, db_session, monkeypatch):
    # R-2126: the monitoring service replaces the running agent's key on each request, so the
    # request comes after every DB step that may still fail.
    from fastapi.testclient import TestClient

    import app.modules.provisioning.router as prov

    srv = _make_server(db_session, sid="srv-late-mon", name="late-mon")
    raw = _make_token(db_session, server_id=srv.id)
    asked = []
    monkeypatch.setattr(prov, "fetch_or_skip_monitor_key", lambda sid: asked.append(sid))

    def _bundle(*_a):
        raise RuntimeError("bundle failed")

    monkeypatch.setattr(prov, "build_frp_bundle", _bundle)
    # Without `with`: the lifespan would reach for the app engine (conftest._no_app_engine).
    client = TestClient(test_client.app, raise_server_exceptions=False)
    res = client.post(
        f"/api/servers/{srv.id}/provision/activate", headers={"X-Provision-Token": raw}
    )

    assert res.status_code == 500
    assert asked == []


def test_a_failing_monitor_call_commits_nothing(test_client, db_session, monkeypatch):
    # The monitor call is the last step before the one commit: an error it raises (no answer
    # of the service, which gives None) leaves the activation uncommitted. The route shares
    # db_session here, so the test counts commits instead of looking for a rollback.
    from fastapi.testclient import TestClient

    import app.modules.provisioning.router as prov

    srv = _make_server(db_session, sid="srv-mon-err", name="mon-err")
    raw = _make_token(db_session, server_id=srv.id)
    commits = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(None))

    def _monitor(_sid):
        raise RuntimeError("monitor failed")

    monkeypatch.setattr(prov, "fetch_or_skip_monitor_key", _monitor)
    # Without `with`: the lifespan would reach for the app engine (conftest._no_app_engine).
    client = TestClient(test_client.app, raise_server_exceptions=False)
    res = client.post(
        f"/api/servers/{srv.id}/provision/activate", headers={"X-Provision-Token": raw}
    )

    assert res.status_code == 500
    assert commits == []


@pytest.mark.parametrize(
    "answer",
    [{"text": "<html>bad gateway</html>"}, {"json": ["apiKey", "k"]}, {"json": {"apiKey": 7}}],
    ids=["html", "list", "number"],
)
def test_a_foreign_monitor_answer_gives_no_monitor_key(
    test_client, db_session, monitor_key_set, httpx_mock, answer
):
    srv = _make_server(db_session, sid="srv-odd-mon", name="odd-mon")
    raw = _make_token(db_session, server_id=srv.id)
    httpx_mock.add_response(
        url=f"{MONITOR_SERVICE_URL.rstrip('/')}/agent-keys/{srv.id}", method="POST", **answer
    )

    res = test_client.post(
        f"/api/servers/{srv.id}/provision/activate", headers={"X-Provision-Token": raw}
    )

    assert res.status_code == 200, res.text
    assert res.json()["monitorApiKey"] is None
