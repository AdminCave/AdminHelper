# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bounds of server notes, API key names, playbooks and the servers of a user (R-1991):
past a bound is a 422 at its field; a server note or a playbook stored before its bound stays
savable when it comes back unchanged."""

import pytest

from app.modules.ansible import router as ansible_router
from app.modules.ansible.models import Playbook
from app.modules.servers.models import Server

PLAYBOOK = {"name": "Site", "filename": "site.yml", "content": "- hosts: all\n"}


def _loc(r) -> list:
    assert r.status_code == 422, r.text
    return r.json()["detail"][0]["loc"]


def test_a_new_server_note_past_its_bound_is_refused(test_client, db_session, admin_headers):
    r = test_client.post(
        "/api/servers", json={"name": "srv1", "notes": "n" * 10_001}, headers=admin_headers
    )

    assert _loc(r)[:2] == ["body", "notes"]
    assert db_session.query(Server).count() == 0


def test_a_new_server_note_at_its_bound_is_stored(test_client, db_session, admin_headers):
    r = test_client.post(
        "/api/servers", json={"name": "srv1", "notes": "n" * 10_000}, headers=admin_headers
    )

    assert r.status_code == 201, r.text


@pytest.fixture
def old_server(db_session):
    db_session.add(Server(id="old", name="old", notes="n" * 20_000))
    db_session.commit()


def test_an_old_note_sent_back_unchanged_stays_savable(
    test_client, db_session, admin_headers, old_server
):
    r = test_client.put(
        "/api/servers/old",
        json={"name": "renamed", "notes": "n" * 20_000},
        headers=admin_headers,
    )

    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert db_session.get(Server, "old").name == "renamed"


def test_a_changed_note_past_its_bound_is_refused(
    test_client, db_session, admin_headers, old_server
):
    r = test_client.put("/api/servers/old", json={"notes": "m" * 10_001}, headers=admin_headers)

    assert _loc(r) == ["body", "notes"]
    db_session.expire_all()
    assert db_session.get(Server, "old").notes == "n" * 20_000


@pytest.mark.parametrize("name", ["", "k" * 101])
def test_an_api_key_name_past_its_bounds_is_refused(test_client, admin_headers, name):
    r = test_client.post(
        "/api/api-keys", json={"name": name, "permission": "read"}, headers=admin_headers
    )

    assert _loc(r) == ["body", "name"]


def test_an_api_key_name_at_its_bound_is_accepted(test_client, admin_headers):
    r = test_client.post(
        "/api/api-keys", json={"name": "k" * 100, "permission": "read"}, headers=admin_headers
    )

    assert r.status_code == 201, r.text


PLAYBOOK_PAST = [
    ("name", "p" * 256),
    ("description", "d" * 2001),
    ("content", "c" * 1_000_001),
]


@pytest.mark.parametrize(("field", "value"), PLAYBOOK_PAST)
def test_a_new_playbook_past_a_bound_is_refused(test_client, admin_headers, field, value):
    r = test_client.post(
        "/api/ansible/playbooks", json={**PLAYBOOK, field: value}, headers=admin_headers
    )

    assert _loc(r)[:2] == ["body", field]


@pytest.mark.parametrize(("field", "value"), PLAYBOOK_PAST)
def test_a_playbook_update_past_a_bound_is_refused(test_client, admin_headers, field, value):
    created = test_client.post("/api/ansible/playbooks", json=PLAYBOOK, headers=admin_headers)
    assert created.status_code == 201, created.text

    r = test_client.put(
        f"/api/ansible/playbooks/{created.json()['id']}",
        json={field: value},
        headers=admin_headers,
    )

    assert _loc(r)[:2] == ["body", field]


def test_a_playbook_at_its_bounds_is_stored(test_client, admin_headers):
    head = PLAYBOOK["content"] + "#"
    content = head + "c" * (1_000_000 - len(head))
    body = {**PLAYBOOK, "name": "p" * 255, "description": "d" * 2000, "content": content}

    r = test_client.post("/api/ansible/playbooks", json=body, headers=admin_headers)

    assert r.status_code == 201, r.text


@pytest.fixture
def old_playbook(db_session, tmp_path, monkeypatch) -> dict:
    """A playbook from before the bounds, past each of them."""
    monkeypatch.setattr(ansible_router, "PLAYBOOKS_DIR", tmp_path)
    content = PLAYBOOK["content"] + "#" + "c" * 1_000_000
    db_session.add(Playbook(id="old", name="p" * 300, filename="site.yml", description="d" * 3000))
    db_session.commit()
    path = tmp_path / "old" / "site.yml"
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8")
    return {"name": "p" * 300, "description": "d" * 3000, "content": content}


def test_an_old_playbook_sent_back_unchanged_stays_savable(
    test_client, admin_headers, old_playbook
):
    # R-2545: the editor sends every field; only a changed one meets the bounds.
    r = test_client.put(
        "/api/ansible/playbooks/old",
        json={**old_playbook, "filename": "renamed.yml"},
        headers=admin_headers,
    )

    assert r.status_code == 200, r.text
    assert r.json()["filename"] == "renamed.yml"
    content = test_client.get("/api/ansible/playbooks/old/content", headers=admin_headers)
    assert content.json()["content"] == old_playbook["content"]


@pytest.mark.parametrize(("field", "value"), PLAYBOOK_PAST)
def test_a_changed_value_of_an_old_playbook_past_its_bound_is_refused(
    test_client, db_session, admin_headers, old_playbook, field, value
):
    r = test_client.put(
        "/api/ansible/playbooks/old",
        json={"filename": "renamed.yml", field: value},
        headers=admin_headers,
    )

    assert _loc(r) == ["body", field]
    db_session.expire_all()
    assert db_session.get(Playbook, "old").filename == "site.yml"


@pytest.mark.parametrize("server_ids", [["s"] * 10_001, ["s" * 65]])
def test_the_servers_of_a_new_user_past_their_bounds_are_refused(
    test_client, admin_headers, server_ids
):
    body = {"username": "bob", "password": "secret-pass", "server_ids": server_ids}

    r = test_client.post("/api/users", json=body, headers=admin_headers)

    assert _loc(r)[:2] == ["body", "server_ids"]


@pytest.mark.parametrize("server_ids", [["s"] * 10_001, ["s" * 65]])
def test_the_servers_of_a_user_update_past_their_bounds_are_refused(
    test_client, admin_user, admin_headers, server_ids
):
    r = test_client.put(
        f"/api/users/{admin_user.id}", json={"server_ids": server_ids}, headers=admin_headers
    )

    assert _loc(r)[:2] == ["body", "server_ids"]
