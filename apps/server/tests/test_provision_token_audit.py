# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Minting a provision token lands one audit row, without the token or its hash."""

from sqlalchemy import event, text

from app.core.auth import hash_api_key
from app.core.time import utcnow_naive
from app.modules.audit.models import AuditLog
from app.modules.provisioning.models import ProvisionToken
from tests.test_provisioning import _make_server

ACTION = "provision.token.minted"


def _headers(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _rows(db):
    return db.query(AuditLog).filter(AuditLog.action == ACTION).order_by(AuditLog.id).all()


def _cells(row):
    return [str(getattr(row, col.key)) for col in AuditLog.__table__.columns]


def test_mint_is_audited_without_token(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    res = test_client.post(f"/api/servers/{srv.id}/provision/token", headers=_headers(test_client))
    assert res.status_code == 200, res.text
    raw = res.json()["token"]

    rows = _rows(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert (row.actor_type, row.actor_label) == ("user", "admin")
    assert (row.object_type, row.object_id, row.object_label) == ("server", srv.id, srv.name)
    assert row.detail == "ttl=24h"
    assert row.status == "success"
    for cell in _cells(row):
        assert raw not in cell
        assert hash_api_key(raw) not in cell


def test_unknown_server_is_not_audited(test_client, db_session, admin_user):
    res = test_client.post(
        "/api/servers/srv-missing/provision/token", headers=_headers(test_client)
    )
    assert res.status_code == 404, res.text
    assert _rows(db_session) == []


def test_listing_tokens_is_not_audited(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    h = _headers(test_client)
    assert test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h).status_code == 200
    before = db_session.query(AuditLog).count()

    res = test_client.get(f"/api/servers/{srv.id}/provision/tokens", headers=h)
    assert res.status_code == 200, res.text
    assert len(res.json()) == 1
    assert db_session.query(AuditLog).count() == before


def test_a_revoked_token_is_audited_and_no_longer_redeems(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    h = _headers(test_client)
    raw = test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h).json()["token"]
    tid = test_client.get(f"/api/servers/{srv.id}/provision/tokens", headers=h).json()[0]["id"]

    res = test_client.delete(f"/api/servers/{srv.id}/provision/tokens/{tid}", headers=h)
    assert res.status_code == 204, res.text

    rows = db_session.query(AuditLog).filter(AuditLog.action == "provision.token.revoked").all()
    assert [(r.actor_label, r.object_id, r.object_label, r.detail) for r in rows] == [
        ("admin", srv.id, srv.name, f"token={tid}")
    ]
    for cell in _cells(rows[0]):
        assert raw not in cell and hash_api_key(raw) not in cell
    assert test_client.get(f"/api/servers/{srv.id}/provision/tokens", headers=h).json() == []
    res = test_client.post(
        f"/api/servers/{srv.id}/provision/activate", headers={"X-Provision-Token": raw}
    )
    assert res.status_code == 401


def _revoked(db):
    return db.query(AuditLog).filter(AuditLog.action == "provision.token.revoked").count()


def test_a_redeemed_token_is_not_revoked(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    h = _headers(test_client)
    test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h)
    tid = db_session.query(ProvisionToken).one().id
    db_session.query(ProvisionToken).update({ProvisionToken.used_at: utcnow_naive()})
    db_session.commit()

    res = test_client.delete(f"/api/servers/{srv.id}/provision/tokens/{tid}", headers=h)
    assert res.status_code == 409, res.text
    assert db_session.query(ProvisionToken).count() == 1
    assert _revoked(db_session) == 0


def test_a_redemption_during_the_revocation_wins(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    h = _headers(test_client)
    test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h)
    tid = db_session.query(ProvisionToken).one().id

    # Stands in for an activation that commits after the route read the token as open.
    def redeem(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("DELETE FROM provision_tokens"):
            conn.execute(text("UPDATE provision_tokens SET used_at = now()"))

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", redeem)
    try:
        res = test_client.delete(f"/api/servers/{srv.id}/provision/tokens/{tid}", headers=h)
    finally:
        event.remove(connection, "before_cursor_execute", redeem)
    assert res.status_code == 409, res.text
    assert db_session.query(ProvisionToken).count() == 1
    assert _revoked(db_session) == 0


def test_a_new_token_supersedes_the_open_ones_and_says_so(test_client, db_session, admin_user):
    srv = _make_server(db_session)
    h = _headers(test_client)
    first = test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h).json()["token"]
    second = test_client.post(f"/api/servers/{srv.id}/provision/token", headers=h)
    assert second.status_code == 200, second.text

    assert [r.detail for r in _rows(db_session)] == ["ttl=24h", "ttl=24h, superseded=1"]
    listed = test_client.get(f"/api/servers/{srv.id}/provision/tokens", headers=h).json()
    assert len(listed) == 1
    res = test_client.post(
        f"/api/servers/{srv.id}/provision/activate", headers={"X-Provision-Token": first}
    )
    assert res.status_code == 401
