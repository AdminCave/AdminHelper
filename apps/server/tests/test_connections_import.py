# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Connections import/export (6.11). The replace-mode import is destructive — it deletes every
existing connection — so the all-or-nothing validation is load-bearing: an invalid entry must reject
the whole import (422) BEFORE the delete, or a bad payload would wipe the table and import nothing."""

import pytest

from app.modules.audit.models import AuditLog
from app.modules.connections.models import Connection


def _assert_declared_422(body) -> None:
    """The body has the shape the OpenAPI schema declares for 422 (HTTPValidationError),
    read from the live schema rather than restated here."""
    from app.main import app

    schemas = app.openapi()["components"]["schemas"]
    assert schemas["HTTPValidationError"]["properties"]["detail"]["type"] == "array"
    item = schemas["ValidationError"]
    assert isinstance(body, dict) and isinstance(body["detail"], list) and body["detail"]
    for err in body["detail"]:
        assert set(item["required"]) <= set(err), err
        assert all(isinstance(part, (str, int)) for part in err["loc"]), err
        assert isinstance(err["msg"], str) and isinstance(err["type"], str), err
        assert isinstance(err.get("ctx", {}), dict), err


@pytest.mark.parametrize(
    "bad",
    [
        # entry 1 fails validation, entry 3 names an unknown server
        {
            1: {"name": "bad", "kind": "vnc"},
            3: {"name": "orphan", "kind": "ssh", "serverId": "nope"},
        },
        # the other way round: the server miss comes first
        {
            1: {"name": "orphan", "kind": "ssh", "serverId": "nope"},
            3: {"name": "bad", "kind": "vnc"},
        },
    ],
)
def test_import_reports_rejected_entries_in_the_declared_422(
    test_client, db_session, admin_user, bad, admin_headers
):
    """Validation and server errors mixed: each error is located at its entry, in import
    order, in the 422 form the schema declares — and nothing is written."""
    h = admin_headers
    body = {
        "mode": "merge",
        "connections": [bad.get(i, {"name": f"ok{i}", "kind": "ssh"}) for i in range(5)],
    }

    r = test_client.post("/api/connections/import", json=body, headers=h)

    assert r.status_code == 422, r.text
    _assert_declared_422(r.json())
    locs = [e["loc"] for e in r.json()["detail"]]
    assert all(loc[:2] == ["body", "connections"] for loc in locs), locs
    assert [loc[2] for loc in locs] == [1, 3]
    assert db_session.query(Connection).count() == 0


def test_import_rejects_a_snake_case_field_at_its_entry(
    test_client, db_session, admin_user, admin_headers
):
    """Only the camelCase spelling of a mapped field is accepted, in the import too."""
    h = admin_headers
    body = {
        "mode": "merge",
        "connections": [
            {"name": "ok", "kind": "ssh"},
            {"name": "snake", "kind": "ssh", "server_id": "srv"},
        ],
    }

    r = test_client.post("/api/connections/import", json=body, headers=h)

    assert r.status_code == 422, r.text
    _assert_declared_422(r.json())
    assert [e["loc"] for e in r.json()["detail"]] == [["body", "connections", 1, "server_id"]]
    assert db_session.query(Connection).count() == 0


def test_replace_import_with_invalid_entry_wipes_nothing(
    test_client, db_session, admin_user, admin_headers
):
    db_session.add(Connection(id="keep", name="keep", kind="ssh"))
    db_session.commit()
    h = admin_headers

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "replace", "connections": [{"name": "x", "kind": "vnc"}]},  # vnc is invalid
        headers=h,
    )
    assert r.status_code == 422, r.text
    # all-or-nothing: the existing connection must survive a rejected replace import.
    assert db_session.query(Connection).count() == 1
    assert db_session.query(Connection).first().id == "keep"


def test_merge_import_appends_valid_entries(test_client, db_session, admin_user, admin_headers):
    db_session.add(Connection(id="keep", name="keep", kind="ssh"))
    db_session.commit()
    h = admin_headers

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "merge", "connections": [{"name": "new", "kind": "rdp", "host": "h"}]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert {c.name for c in db_session.query(Connection).all()} == {"keep", "new"}


def test_replace_import_replaces_all(test_client, db_session, admin_user, admin_headers):
    db_session.add(Connection(id="old", name="old", kind="ssh"))
    db_session.commit()
    h = admin_headers

    r = test_client.post(
        "/api/connections/import",
        json={
            "mode": "replace",
            "connections": [{"name": "fresh", "kind": "web", "url": "https://x"}],
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert {c.name for c in db_session.query(Connection).all()} == {"fresh"}  # old is gone


def test_export_roundtrips_through_import(test_client, db_session, admin_user, admin_headers):
    db_session.add(Connection(id="c1", name="conn1", kind="ssh", host="host1"))
    db_session.commit()
    h = admin_headers

    exported = test_client.get("/api/connections/export", headers=h)
    assert exported.status_code == 200, exported.text
    data = exported.json()
    assert any(c["name"] == "conn1" for c in data)

    # Re-importing the exported payload as a replace must keep the connection (the export shape is
    # importable — otherwise export/import is a broken pair).
    r = test_client.post(
        "/api/connections/import", json={"mode": "replace", "connections": data}, headers=h
    )
    assert r.status_code == 200, r.text
    assert "conn1" in {c.name for c in db_session.query(Connection).all()}


def test_import_checks_server_ids_with_one_query(
    test_client, db_session, admin_user, admin_headers
):
    """R-0068: the import resolves every serverId with ONE query, not one per entry."""
    from sqlalchemy import event

    from app.modules.servers.models import Server

    n = 20
    db_session.add_all(
        [Server(id=f"srv-{i}", name=f"s{i}", hostname=f"s{i}.example") for i in range(n)]
    )
    db_session.commit()
    h = admin_headers
    body = {
        "mode": "merge",
        "connections": [{"name": f"c{i}", "kind": "ssh", "serverId": f"srv-{i}"} for i in range(n)],
    }

    statements = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", _record)
    try:
        r = test_client.post("/api/connections/import", json=body, headers=h)
    finally:
        event.remove(connection, "before_cursor_execute", _record)

    assert r.status_code == 200, r.text
    assert r.json()["imported"] == n
    on_servers = [s for s in statements if "FROM servers" in s]
    assert len(on_servers) == 1, on_servers


def test_an_export_writes_one_audit_row_with_actor_and_count(
    test_client, db_session, admin_user, admin_headers
):
    """R-2113: the export hands out every connection; it is audited like the import."""
    db_session.add_all(
        [
            Connection(id="c1", name="conn1", kind="ssh", host="host1"),
            Connection(id="c2", name="conn2", kind="ssh", host="host2"),
        ]
    )
    db_session.commit()
    h = admin_headers

    exported = test_client.get("/api/connections/export", headers=h)
    assert exported.status_code == 200, exported.text

    rows = db_session.query(AuditLog).filter(AuditLog.action == "connections.exported").all()
    assert len(rows) == 1
    row = rows[0]
    assert (row.actor_type, row.actor_label) == ("user", "admin")
    assert (row.object_type, row.detail, row.status) == (
        "connection",
        f"{len(exported.json())} connections",
        "success",
    )
    assert len(exported.json()) == db_session.query(Connection).count()


# R-1989: a replace keeps the IDs an export brings, so the session history and the tunnels
# stay with their connections.

KEPT = "6f1c2a4e-3b5d-4c7e-9a1b-2c3d4e5f6a7b"
GONE = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"


def _seed_history(db_session):
    from datetime import datetime

    from app.modules.connections.models import ConnectionSession
    from app.modules.frp.models import FrpServerConfig, FrpTunnel
    from app.modules.servers.models import Server

    db_session.add(Connection(id=KEPT, name="kept", kind="ssh", host="h1"))
    db_session.add(Connection(id=GONE, name="gone", kind="ssh", host="h2"))
    db_session.add(
        FrpServerConfig(
            id="cfg-1",
            name="Default",
            server_addr="frps.example.net",
            bind_port=7000,
            auth_token="secret-frps-auth",
        )
    )
    db_session.add(Server(id="srv-a", name="serverA", hostname="a.example.test"))
    db_session.flush()
    db_session.add(
        ConnectionSession(id="s1", connection_id=KEPT, started_at=datetime(2026, 12, 1, 8))
    )
    db_session.add(
        FrpTunnel(
            id="t1",
            server_id="srv-a",
            frp_config_id="cfg-1",
            name="",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            connection_id=KEPT,
        )
    )
    db_session.commit()


def test_a_replace_keeps_the_ids_sessions_and_tunnels_of_an_export(
    test_client, db_session, admin_user, admin_headers
):
    from app.modules.connections.models import ConnectionSession
    from app.modules.frp.models import FrpTunnel

    _seed_history(db_session)
    data = test_client.get("/api/connections/export", headers=admin_headers).json()
    kept = next(c for c in data if c["id"] == KEPT)
    kept["host"] = "h1-new"

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "replace", "connections": [kept]},
        headers=admin_headers,
    )

    assert r.status_code == 200, r.text
    db_session.expire_all()
    rows = db_session.query(Connection).all()
    assert [(c.id, c.host) for c in rows] == [(KEPT, "h1-new")]  # GONE was not in the import
    assert db_session.get(ConnectionSession, "s1") is not None
    assert db_session.get(FrpTunnel, "t1").connection_id == KEPT


def test_a_replace_with_a_duplicate_id_changes_nothing(
    test_client, db_session, admin_user, admin_headers
):
    _seed_history(db_session)
    entry = {"id": KEPT, "name": "a", "kind": "ssh"}

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "replace", "connections": [entry, {**entry, "name": "b"}]},
        headers=admin_headers,
    )

    assert r.status_code == 422, r.text
    _assert_declared_422(r.json())
    assert r.json()["detail"][0]["loc"] == ["body", "connections", 1, "id"]
    db_session.expire_all()
    assert {c.id for c in db_session.query(Connection).all()} == {KEPT, GONE}


@pytest.mark.parametrize("bad_id", ["c1", KEPT.upper(), 42, None])
def test_a_replace_gives_an_entry_without_a_valid_id_a_new_one(
    test_client, db_session, admin_user, admin_headers, bad_id
):
    r = test_client.post(
        "/api/connections/import",
        json={"mode": "replace", "connections": [{"id": bad_id, "name": "x", "kind": "ssh"}]},
        headers=admin_headers,
    )

    assert r.status_code == 200, r.text
    (row,) = db_session.query(Connection).all()
    assert row.id != bad_id and _is_canonical(row.id)


def test_a_merge_still_gives_every_entry_a_new_id(
    test_client, db_session, admin_user, admin_headers
):
    _seed_history(db_session)

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "merge", "connections": [{"id": KEPT, "name": "copy", "kind": "ssh"}]},
        headers=admin_headers,
    )

    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert len(db_session.query(Connection).all()) == 3
    assert db_session.get(Connection, KEPT).name == "kept"


def _is_canonical(value: str) -> bool:
    import uuid

    return str(uuid.UUID(value)) == value
