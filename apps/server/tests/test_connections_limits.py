# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bounds of the connection fields (R-1991): create and import check every value, an
update only the values it changes, so a row stored before the bounds stays savable."""

import pytest

from app.modules.connections.models import Connection

TOO_LONG = [
    ("host", "h" * 254),
    ("username", "u" * 256),
    ("domain", "d" * 256),
    ("url", "https://x/" + "p" * 2039),
    ("notes", "n" * 10_001),
    ("tags", ["t"] * 51),
    ("tags", ["t" * 51]),
]

BAD_FORM = [
    ("host", "-oProxyCommand=x"),
    ("host", "a b"),
    ("host", "a\tb"),
    ("username", "-l"),
    ("username", "a\nb"),
    ("domain", "a\x00b"),
    ("url", "javascript:alert(1)"),
    ("url", "ftp://x"),
    ("url", "mailto:a@example.test"),
    ("url", "https://x/\n"),
]

AT_THE_BOUND = [
    ("host", "h" * 253),
    ("host", ""),
    ("username", "u" * 255),
    ("domain", "d" * 255),
    ("url", "https://x/" + "p" * 2038),
    ("url", "HTTP://x"),
    ("url", "nas.local:5001"),
    ("url", "intranet/page"),
    ("url", ""),
    ("notes", "n" * 10_000),
    ("tags", ["t" * 50] * 50),
]


def _post(client, headers, **fields):
    body = {"name": "c", "kind": "ssh", **fields}
    return client.post("/api/connections", json=body, headers=headers)


@pytest.mark.parametrize(("field", "value"), TOO_LONG + BAD_FORM)
def test_a_new_connection_past_a_bound_is_refused_at_its_field(
    test_client, db_session, admin_user, admin_headers, field, value
):
    r = _post(test_client, admin_headers, **{field: value})

    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"][:2] == ["body", field]
    assert db_session.query(Connection).count() == 0


@pytest.mark.parametrize(("field", "value"), AT_THE_BOUND)
def test_a_new_connection_at_a_bound_is_stored(
    test_client, db_session, admin_user, admin_headers, field, value
):
    r = _post(test_client, admin_headers, **{field: value})

    assert r.status_code == 201, r.text
    assert r.json()[field] == value


def test_an_import_checks_the_bounds_of_every_entry(
    test_client, db_session, admin_user, admin_headers
):
    body = {
        "mode": "merge",
        "connections": [{"name": "ok", "kind": "ssh"}, {"name": "x", "kind": "ssh", "host": "-x"}],
    }

    r = test_client.post("/api/connections/import", json=body, headers=admin_headers)

    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "connections", 1, "host"]
    assert db_session.query(Connection).count() == 0


def test_an_import_of_more_than_5000_entries_is_refused(
    test_client, db_session, admin_user, admin_headers
):
    entry = {"name": "c", "kind": "ssh"}

    r = test_client.post(
        "/api/connections/import",
        json={"mode": "merge", "connections": [entry] * 5001},
        headers=admin_headers,
    )

    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "connections"]
    assert db_session.query(Connection).count() == 0


@pytest.fixture
def old_row(db_session):
    """A row stored before the bounds: every limited field past its bound."""
    import json

    db_session.add(
        Connection(
            id="old",
            name="old",
            kind="web",
            host="-h " * 100,
            username="-u",
            domain="d" * 300,
            url="ftp://intranet/page",
            notes="n" * 20_000,
            tags=json.dumps(["t" * 60] * 60),
        )
    )
    db_session.commit()
    return db_session.get(Connection, "old")


def test_an_old_row_sent_back_unchanged_stays_savable(
    test_client, db_session, admin_user, admin_headers, old_row
):
    listed = test_client.get("/api/connections", headers=admin_headers).json()
    current = next(c for c in listed if c["id"] == "old")
    body = {k: current[k] for k in ("host", "username", "domain", "url", "notes", "tags")}

    r = test_client.put("/api/connections/old", json={**body, "port": 8443}, headers=admin_headers)

    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert db_session.get(Connection, "old").port == 8443


@pytest.mark.parametrize(("field", "value"), TOO_LONG + BAD_FORM)
def test_an_update_that_changes_a_value_past_a_bound_is_refused(
    test_client, db_session, admin_user, admin_headers, old_row, field, value
):
    r = test_client.put("/api/connections/old", json={field: value}, headers=admin_headers)

    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"][:2] == ["body", field]
    db_session.expire_all()
    assert db_session.get(Connection, "old").to_dict()[field] != value
