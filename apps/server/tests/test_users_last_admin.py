# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The last admin must not be demote-able or delete-able (self-lockout guard, audit #11)."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, text
from sqlalchemy.orm import sessionmaker

from app.core.auth import hash_password
from app.modules.servers.models import Server
from app.modules.users.models import User
from tests.test_identity_revocation import _a_session_waits_for


def _login(client, username: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_cannot_demote_last_admin(test_client, db_session, admin_user, admin_headers):
    r = test_client.put(
        f"/api/users/{admin_user.id}",
        json={"is_admin": False},
        headers=admin_headers,
    )
    assert r.status_code == 400, r.text
    db_session.refresh(admin_user)
    assert admin_user.is_admin is True


def test_can_demote_admin_when_another_exists(test_client, db_session, admin_user, admin_headers):
    db_session.add(
        User(username="admin2", hashed_password=hash_password("x2pass99"), is_admin=True)
    )
    db_session.commit()
    r = test_client.put(
        f"/api/users/{admin_user.id}",
        json={"is_admin": False},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text


def test_a_name_taken_after_the_route_check_answers_409(
    test_client, db_session, admin_user, monkeypatch, admin_headers
):
    """R-1734: a user of the same name created between the route's check and its insert
    makes the insert fail on the unique name; the route answers 409, not 500."""
    from app.modules.users import service as users_service

    create_user = users_service.create_user

    def _competitor_first(db, **kwargs):
        db.execute(
            User.__table__.insert().values(
                username=kwargs["username"], hashed_password="x", is_admin=False
            )
        )
        return create_user(db, **kwargs)

    monkeypatch.setattr(users_service, "create_user", _competitor_first)

    r = test_client.post(
        "/api/users",
        json={"username": "bob", "password": "bobpass99", "is_admin": False},
        headers=admin_headers,
    )

    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "Benutzername bereits vergeben"


@pytest.fixture()
def committed_server(pg_engine):
    # Committed through its own connection, so a second session can delete it; listed before
    # test_client/db_session, so this teardown runs after their rollback.
    server_id = f"srv-create-race-{uuid.uuid4().hex[:8]}"
    with sessionmaker(bind=pg_engine)() as setup:
        setup.add(Server(id=server_id, name=server_id, hostname="192.0.2.8"))
        setup.commit()
    yield server_id
    with pg_engine.begin() as conn:
        conn.execute(delete(Server).where(Server.id == server_id))


def test_a_server_deleted_during_the_create_is_left_out(
    committed_server, pg_engine, test_client, db_session, admin_user, admin_headers
):
    """R-2618: the route holds the servers it assigns, so one that is being deleted counts as
    unknown. Without the lock the insert breaks the foreign key instead."""
    other = sessionmaker(bind=pg_engine)()
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        other.execute(delete(Server).where(Server.id == committed_server))
        other_pid = other.execute(text("SELECT pg_backend_pid()")).scalar()
        posting = ex.submit(
            test_client.post,
            "/api/users",
            headers=admin_headers,
            json={
                "username": "carol",
                "password": "carolpass99",
                "is_admin": False,
                "server_ids": [committed_server],
            },
        )
        assert _a_session_waits_for(pg_engine, other_pid, timeout=30), (
            "the create must wait for the server row"
        )
        other.commit()
        res = posting.result(30)
        assert res.status_code == 201, res.text
        assert res.json()["server_ids"] == []
    finally:
        other.close()
        ex.shutdown(wait=True)


def test_an_admin_cannot_delete_their_own_account(
    test_client, db_session, admin_user, admin_headers
):
    # The only guard of the delete path: without it, deleting oneself as the last admin
    # leaves no admin and no way back short of a database edit.
    r = test_client.delete(f"/api/users/{admin_user.id}", headers=admin_headers)
    assert r.status_code == 400, r.text
    assert db_session.query(User).filter(User.id == admin_user.id).count() == 1


def test_the_self_delete_guard_holds_with_a_second_admin_too(
    test_client, db_session, admin_user, admin_headers
):
    db_session.add(
        User(username="admin2", hashed_password=hash_password("x2pass99"), is_admin=True)
    )
    db_session.commit()
    r = test_client.delete(f"/api/users/{admin_user.id}", headers=admin_headers)
    assert r.status_code == 400, r.text


def test_an_admin_can_delete_another_admin(test_client, db_session, admin_user, admin_headers):
    other = User(username="admin2", hashed_password=hash_password("x2pass99"), is_admin=True)
    db_session.add(other)
    db_session.commit()
    r = test_client.delete(f"/api/users/{other.id}", headers=admin_headers)
    assert r.status_code == 204, r.text
    db_session.refresh(admin_user)
    assert admin_user.is_admin is True


@pytest.fixture()
def second_admin(pg_engine):
    # Committed through its own connection, so a second session can lock the row; listed
    # before test_client/db_session, so this teardown runs after their rollback.
    with sessionmaker(bind=pg_engine)() as setup:
        user = User(
            username=f"last-admin-race-{uuid.uuid4().hex[:8]}",
            hashed_password=hash_password("oldpass99"),
            is_admin=True,
        )
        setup.add(user)
        setup.commit()
        user_id = user.id
    yield user_id
    with pg_engine.begin() as conn:
        conn.execute(delete(User).where(User.id == user_id))


def test_a_demotion_waits_for_a_concurrent_change_of_the_other_admin(
    second_admin, pg_engine, test_client, db_session, admin_user, admin_headers
):
    """4.142: the demotion locks the admin rows, so it sees what a concurrent transaction
    did to the other admin. Without the lock it counts two admins from its snapshot, answers
    200 at once, and the two parallel demotions leave zero admins."""
    headers = admin_headers
    other = sessionmaker(bind=pg_engine)()
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        rival = other.query(User).filter(User.id == second_admin).with_for_update().one()
        other_pid = other.execute(text("SELECT pg_backend_pid()")).scalar()
        putting = ex.submit(
            test_client.put,
            f"/api/users/{admin_user.id}",
            headers=headers,
            json={"is_admin": False},
        )
        assert _a_session_waits_for(pg_engine, other_pid, timeout=30), (
            "the demotion must wait for the row"
        )
        rival.is_admin = False
        other.commit()
        res = putting.result(30)
        assert res.status_code == 400, res.text
    finally:
        other.close()
        ex.shutdown(wait=True)
    db_session.refresh(admin_user)
    assert admin_user.is_admin is True


@pytest.fixture()
def committed_admins(pg_engine):
    # Caller and target committed through their own connection, so a rival session sees
    # both; the test's own admin_user would sit in the outer transaction, unseen by it.
    ids = []
    with sessionmaker(bind=pg_engine)() as setup:
        for role in ("caller", "target"):
            user = User(
                username=f"delete-race-{role}-{uuid.uuid4().hex[:8]}",
                hashed_password=hash_password("racepass99"),
                is_admin=True,
            )
            setup.add(user)
            setup.commit()
            ids.append((user.id, user.username))
    yield ids
    with pg_engine.begin() as conn:
        conn.execute(delete(User).where(User.id.in_([i for i, _ in ids])))


def test_a_delete_waits_for_a_concurrent_demotion_of_the_caller(
    committed_admins, pg_engine, test_client, db_session
):
    """R-1988: the delete of an admin locks the admin rows like a demotion, so it sees a
    concurrent demotion of the caller. Without the lock the caller deletes the other admin
    on its snapshot while being demoted, and no admin is left."""
    (caller_id, caller_name), (target_id, _) = committed_admins
    headers = {"Authorization": f"Bearer {_login(test_client, caller_name, 'racepass99')}"}
    other = sessionmaker(bind=pg_engine)()
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        # NO KEY UPDATE, as a plain UPDATE takes it: the login may hold a key-share lock on
        # the caller row, which FOR UPDATE here would wait for.
        rival = other.query(User).filter(User.id == caller_id).with_for_update(key_share=True).one()
        other_pid = other.execute(text("SELECT pg_backend_pid()")).scalar()
        deleting = ex.submit(test_client.delete, f"/api/users/{target_id}", headers=headers)
        assert _a_session_waits_for(pg_engine, other_pid, timeout=30), (
            "the delete must wait for the admin rows"
        )
        rival.is_admin = False
        other.commit()
        res = deleting.result(30)
        assert res.status_code == 400, res.text
    finally:
        other.close()
        ex.shutdown(wait=True)
    assert db_session.get(User, target_id) is not None
