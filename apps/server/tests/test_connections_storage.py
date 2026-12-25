# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""save_connections upsert+delete sync (6.145). It is reachable from hook scripts — admin-written code
that relies on the semantics — and replaced the earlier DELETE-ALL+INSERT-ALL. A regression back to
'wipe everything' (or losing the delete-of-missing) would go unnoticed without this."""

import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.core import database
from app.modules.connections import storage
from app.modules.connections.models import Connection
from app.modules.hooks.script_runner import run_hook_script


def _bind_sessionlocal(db_session, monkeypatch):
    # save_connections opens its own SessionLocal; bind a fresh one to the test connection so its
    # commit lands in the test's transaction (same pattern as test_hooks).
    monkeypatch.setattr(
        database, "SessionLocal", sessionmaker(bind=db_session.connection(), autoflush=False)
    )


def test_save_connections_updates_inserts_and_deletes(db_session, monkeypatch):
    _bind_sessionlocal(db_session, monkeypatch)
    db_session.add(Connection(id="keep", name="old-name", kind="ssh"))
    db_session.add(Connection(id="gone", name="to-delete", kind="ssh"))
    db_session.commit()

    # Sync: update "keep", drop "gone" (absent from the list), insert "new".
    storage.save_connections(
        [
            {"id": "keep", "name": "new-name", "kind": "ssh"},
            {"id": "new", "name": "fresh", "kind": "rdp"},
        ]
    )

    rows = {c.id: c for c in db_session.query(Connection).all()}
    assert set(rows) == {"keep", "new"}, "gone must be deleted, new inserted"
    assert rows["keep"].name == "new-name", "existing id is updated in place, not recreated"
    assert rows["new"].kind == "rdp"


def test_save_connections_empty_list_clears_all(db_session, monkeypatch):
    # The delete-of-missing branch taken to its extreme: an empty list removes every row.
    _bind_sessionlocal(db_session, monkeypatch)
    db_session.add(Connection(id="a", name="a", kind="ssh"))
    db_session.commit()

    storage.save_connections([])

    assert db_session.query(Connection).count() == 0


def test_a_hook_script_saves_connections_to_the_database(pg_engine, monkeypatch):
    # The real worker process (R-0469): it imports only what the hook helpers need, so the
    # in-process tests above, which run with every model conftest loaded, never saw that its
    # flush could not resolve connections.server_id -> servers. The worker commits through its
    # own engine, outside db_session's SAVEPOINT, so the row is removed explicitly.
    monkeypatch.setenv("DATABASE_URL", pg_engine.url.render_as_string(hide_password=False))
    cid = str(uuid.uuid4())
    script = (
        "save_connections(load_connections() + "
        f"[{{'id': {cid!r}, 'name': 'hook-made', 'kind': 'ssh'}}])"
    )
    try:
        res = run_hook_script(script, "webhook", {})
        shown = str(res)
        if pg_engine.url.password:
            shown = shown.replace(pg_engine.url.password, "***")
        assert res["success"] is True, shown
        with pg_engine.connect() as conn:
            row = conn.execute(
                select(Connection.name, Connection.kind).where(Connection.id == cid)
            ).one_or_none()
        assert tuple(row or ()) == ("hook-made", "ssh"), shown
    finally:
        with pg_engine.begin() as conn:
            conn.execute(delete(Connection).where(Connection.id == cid))


# Only the API fields map to columns; any other key — a column name such as extra_data or
# created_at included — is an extra entry, kept in extra_data and nothing else.


def test_from_dict_keeps_column_names_out_of_their_columns():
    import json

    conn = Connection.from_dict(
        {
            "name": "a",
            "kind": "ssh",
            "keyPath": "/k",
            "trustCert": True,
            "extra_data": '{"host": "other.example"}',
            "created_at": "2000-01-01T00:00:00",
        }
    )
    assert conn.key_path == "/k" and conn.trust_cert is True
    assert conn.created_at is None
    assert json.loads(conn.extra_data) == {
        "extra_data": '{"host": "other.example"}',
        "created_at": "2000-01-01T00:00:00",
    }


def test_update_from_dict_keeps_column_names_out_of_their_columns():
    import json

    conn = Connection(id="c", name="old", kind="ssh")
    conn.update_from_dict({"name": "new", "extra_data": "x", "created_at": "2000-01-01T00:00:00"})
    assert conn.name == "new"
    assert conn.created_at is None
    assert json.loads(conn.extra_data) == {"extra_data": "x", "created_at": "2000-01-01T00:00:00"}


def _admin_headers(client) -> dict:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


_COLUMN_NAMES = {"extra_data": '{"host": "other.example"}', "created_at": "2000-01-01T00:00:00"}


def _stored(db, cid: str) -> Connection:
    db.expire_all()
    return db.query(Connection).filter(Connection.id == cid).one()


def test_post_and_put_keep_column_names_out_of_their_columns(test_client, db_session, admin_user):
    import json

    h = _admin_headers(test_client)
    r = test_client.post(
        "/api/connections",
        json={"name": "a", "kind": "ssh", "host": "h", **_COLUMN_NAMES},
        headers=h,
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    row = _stored(db_session, cid)
    assert row.host == "h" and row.created_at.year != 2000
    assert json.loads(row.extra_data) == _COLUMN_NAMES

    r = test_client.put(f"/api/connections/{cid}", json={"notes": "n", **_COLUMN_NAMES}, headers=h)
    assert r.status_code == 200, r.text
    row = _stored(db_session, cid)
    assert row.notes == "n" and row.created_at.year != 2000
    assert json.loads(row.extra_data) == _COLUMN_NAMES


def test_import_keeps_column_names_out_of_their_columns(test_client, db_session, admin_user):
    import json

    h = _admin_headers(test_client)
    body = {
        "mode": "merge",
        "connections": [{"name": "i", "kind": "ssh", "host": "h", **_COLUMN_NAMES}],
    }
    r = test_client.post("/api/connections/import", json=body, headers=h)
    assert r.status_code == 200, r.text
    row = db_session.query(Connection).filter(Connection.name == "i").one()
    assert row.host == "h" and row.created_at.year != 2000
    assert json.loads(row.extra_data) == _COLUMN_NAMES


# Reading: extra entries never override a known field, and extra_data that cannot be read
# as a JSON object (rows written before only API names mapped to columns) is left out.


def test_known_fields_win_over_extra_entries():
    extra = '{"host": "x", "serverId": "y", "id": "z", "custom": 1}'
    bound = Connection(
        id="c1", name="a", kind="ssh", host="real", server_id="srv", extra_data=extra
    )
    d = bound.to_dict()
    assert (d["id"], d["host"], d["serverId"], d["custom"]) == ("c1", "real", "srv", 1)
    unbound = Connection(id="c2", name="a", kind="ssh", host="real", extra_data=extra)
    d = unbound.to_dict()
    assert "serverId" not in d
    assert (d["id"], d["host"], d["custom"]) == ("c2", "real", 1)


def test_unreadable_extra_data_is_left_out_with_a_warning(caplog):
    import logging

    for raw in ("{not json", "[1, 2]"):
        conn = Connection(id="c-bad", name="a", kind="ssh", host="h", extra_data=raw)
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            d = conn.to_dict()
        assert d["host"] == "h" and d["name"] == "a"
        assert any("c-bad" in r.getMessage() for r in caplog.records), raw
        conn.update_from_dict({"custom": 2})
        assert conn.to_dict()["custom"] == 2


def test_tags_that_are_no_list_read_as_empty_with_a_warning(caplog):
    # R-0976: from_dict stores a non-list tags value as it came (old imports, hook scripts).
    import logging

    for raw in ("a,b", "{}", "5", '"x"'):
        conn = Connection(id="c-tags", name="a", kind="ssh", host="h", tags=raw)
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert conn.to_dict()["tags"] == [], raw
        assert any("c-tags" in r.getMessage() for r in caplog.records), raw
    assert Connection(id="c-ok", name="a", kind="ssh", tags='["x"]').to_dict()["tags"] == ["x"]


def test_save_connections_refuses_options_the_api_refuses(db_session, monkeypatch):
    # The options become desktop command-line arguments: a hook gets the same checks as the API.
    _bind_sessionlocal(db_session, monkeypatch)
    db_session.add(Connection(id="keep", name="keep", kind="ssh"))
    db_session.commit()

    with pytest.raises(ValidationError):
        storage.save_connections(
            [{"id": "keep", "name": "keep", "kind": "ssh", "options": {"ssh": {"keepalive": 0}}}]
        )
    db_session.expire_all()
    assert db_session.get(Connection, "keep").options is None

    # Stored in the validated form: "30" and "yes" pass the lax check, the desktop reads only
    # a number and a boolean.
    storage.save_connections(
        [
            {
                "id": "keep",
                "name": "keep",
                "kind": "ssh",
                "options": {"ssh": {"keepalive": "30", "agentForwarding": "yes"}},
            }
        ]
    )
    db_session.expire_all()
    assert db_session.get(Connection, "keep").to_dict()["options"] == {
        "ssh": {"keepalive": 30, "agentForwarding": True}
    }


def test_save_connections_checks_a_new_key_path_like_the_api(db_session, monkeypatch):
    _bind_sessionlocal(db_session, monkeypatch)
    # A row from before the rule, and one with a good path.
    old = {"id": "old", "name": "old", "kind": "ssh", "keyPath": "/k/a\u202eb"}
    good = {"id": "good", "name": "good", "kind": "ssh", "keyPath": "/k/good"}
    db_session.add_all([Connection.from_dict(old), Connection.from_dict(good)])
    db_session.commit()

    new = {"id": "new", "name": "new", "kind": "ssh", "keyPath": "/k/\nb"}
    for refused in (
        [old, good, new],
        [old, {**good, "keyPath": "/k/a\x85b"}],
        [{**old, "keyPath": "/k/\u202e"}, good],
        [old, {**good, "keyPath": 5}],
    ):
        with pytest.raises(ValidationError):
            storage.save_connections([{**row, "name": "changed"} for row in refused])
        db_session.expire_all()
        # Nothing is written, not the rows before the refused one either.
        stored = {c.id: (c.name, c.key_path) for c in db_session.query(Connection)}
        assert stored == {"old": ("old", "/k/a\u202eb"), "good": ("good", "/k/good")}

    # The old value unchanged, a cleared one and one left out pass.
    storage.save_connections(
        [{**old, "name": "renamed"}, {**good, "keyPath": ""}, {**new, "keyPath": None}]
    )
    db_session.expire_all()
    stored = {c.id: (c.name, c.key_path) for c in db_session.query(Connection)}
    assert stored["old"] == ("renamed", "/k/a\u202eb")
    assert not stored["good"][1]
    assert not stored["new"][1]


def test_null_kind_on_update_is_refused_with_422(test_client, db_session, admin_user):
    # kind is NOT NULL: a sent null must be a validation error, not a 500 from the commit (R-1986).
    h = _admin_headers(test_client)
    r = test_client.post("/api/connections", json={"name": "a", "kind": "ssh"}, headers=h)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = test_client.put(f"/api/connections/{cid}", json={"kind": None}, headers=h)
    assert r.status_code == 422, r.text
    assert _stored(db_session, cid).kind == "ssh"
