# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Input validation on the users endpoints (GHSA-g95r): password min-length
and username charset (the username is interpolated into FRP TOML / PKI file
names, so it must be restricted)."""


def _admin_headers(test_client) -> dict:
    login = test_client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


class TestUserCreateValidation:
    def test_short_password_rejected(self, test_client, admin_user):
        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "alice", "password": "short"},
        )
        assert res.status_code == 422

    def test_bad_username_charset_rejected(self, test_client, admin_user):
        for bad in ["bad name", "evil;rm", 'a"b', "a\nb", "tab\tname"]:
            res = test_client.post(
                "/api/users",
                headers=_admin_headers(test_client),
                json={"username": bad, "password": "validpass123"},
            )
            assert res.status_code == 422, f"{bad!r} must be rejected"

    def test_valid_user_accepted(self, test_client, admin_user):
        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "bob.k-1", "password": "validpass123"},
        )
        assert res.status_code == 201, res.text


class TestUserUpdateValidation:
    def test_short_password_on_update_rejected(self, test_client, admin_user):
        res = test_client.put(
            f"/api/users/{admin_user.id}",
            headers=_admin_headers(test_client),
            json={"password": "short"},
        )
        assert res.status_code == 422


def test_login_nonexistent_user_runs_constant_time(test_client, admin_user, monkeypatch):
    """3.94: a login for a missing user still runs one verify_password against the dummy
    hash, so the response time doesn't reveal whether the username exists."""
    import app.modules.users.auth_router as ar

    ar._reset_rate_limit("testclient")
    seen = []
    real = ar.verify_password

    def spy(plain, hashed):
        seen.append(hashed)
        return real(plain, hashed)

    monkeypatch.setattr(ar, "verify_password", spy)
    r = test_client.post(
        "/api/auth/login", json={"username": "ghost-user-xyz", "password": "whatever"}
    )
    assert r.status_code == 401
    assert seen and seen[0] == ar._DUMMY_HASH


def test_login_rejects_oversized_fields(test_client):
    """3.96: an unbounded username/password is rejected at the schema boundary (422)."""
    assert (
        test_client.post(
            "/api/auth/login", json={"username": "a" * 65, "password": "x"}
        ).status_code
        == 422
    )
    assert (
        test_client.post(
            "/api/auth/login", json={"username": "admin", "password": "p" * 129}
        ).status_code
        == 422
    )
    assert (
        test_client.post("/api/auth/login", json={"username": "", "password": "x"}).status_code
        == 422
    )


class TestDefaultAdminSubscription:
    """T30: a user created with is_admin=True gets the bell-only baseline
    subscription (all / warning), so alerts on a fresh install reach someone."""

    def test_new_admin_gets_default_subscription(self, test_client, admin_user, db_session):
        from app.modules.notifications.models import NotificationSubscription

        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "second-admin", "password": "validpass123", "is_admin": True},
        )
        assert res.status_code == 201, res.text
        sub = (
            db_session.query(NotificationSubscription)
            .filter(NotificationSubscription.user_id == res.json()["id"])
            .one()
        )
        assert (sub.scope_type, sub.scope_ref, sub.min_severity) == ("all", None, "warning")
        assert sub.enabled is True
        # No channel settings: the default matrix, the desktop only (R-1080).
        from app.modules.notifications.models import NotificationSettings

        assert db_session.get(NotificationSettings, res.json()["id"]) is None

    def test_plain_user_gets_no_default_subscription(self, test_client, admin_user, db_session):
        from app.modules.notifications.models import NotificationSubscription

        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "plain-user", "password": "validpass123"},
        )
        assert res.status_code == 201, res.text
        assert (
            db_session.query(NotificationSubscription)
            .filter(NotificationSubscription.user_id == res.json()["id"])
            .count()
            == 0
        )


class TestPromotionDefaultSubscription:
    """T39: promoting an existing user to admin adds the baseline rule —
    unless the user already has any subscription (a deliberately deleted rule
    must not resurrect)."""

    def _create_plain(self, test_client, name="promo-user"):
        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": name, "password": "validpass123"},
        )
        assert res.status_code == 201, res.text
        return res.json()["id"]

    def test_promotion_adds_default_subscription(self, test_client, admin_user, db_session):
        from app.modules.notifications.models import NotificationSubscription

        uid = self._create_plain(test_client)
        res = test_client.put(
            f"/api/users/{uid}", headers=_admin_headers(test_client), json={"is_admin": True}
        )
        assert res.status_code == 200, res.text
        sub = (
            db_session.query(NotificationSubscription)
            .filter(NotificationSubscription.user_id == uid)
            .one()
        )
        assert (sub.scope_type, sub.min_severity) == ("all", "warning")

    def test_promotion_does_not_duplicate_default_subscription(
        self, test_client, admin_user, db_session
    ):
        from app.modules.notifications.models import NotificationSubscription

        uid = self._create_plain(test_client, name="promo-user2")
        # An existing rule (any rule) suppresses the baseline on promotion.
        db_session.add(NotificationSubscription(user_id=uid, scope_type="tag", scope_ref="prod"))
        db_session.commit()
        res = test_client.put(
            f"/api/users/{uid}", headers=_admin_headers(test_client), json={"is_admin": True}
        )
        assert res.status_code == 200, res.text
        subs = (
            db_session.query(NotificationSubscription)
            .filter(NotificationSubscription.user_id == uid)
            .all()
        )
        assert len(subs) == 1
        assert subs[0].scope_type == "tag"

    def test_readmin_of_admin_does_not_duplicate(self, test_client, admin_user, db_session):
        from app.modules.notifications.models import NotificationSubscription

        # admin_user has no subscription (created directly by the fixture);
        # PUT is_admin=True on an already-admin user is a no-op promotion-wise.
        res = test_client.put(
            f"/api/users/{admin_user.id}",
            headers=_admin_headers(test_client),
            json={"is_admin": True},
        )
        assert res.status_code == 200, res.text
        assert (
            db_session.query(NotificationSubscription)
            .filter(NotificationSubscription.user_id == admin_user.id)
            .count()
            == 0
        )


class TestUserResponseShape:
    """R-0043: GET/POST/PUT declare UserResponse. Pydantic drops a key the model does not
    declare without a word, so each route's body must equal what the builder hands out —
    and created_at must be the raw datetime in UTC with Z (iso_utc, R-0064)."""

    def _servers(self, db_session):
        from app.modules.servers.models import Server

        db_session.add_all(
            [
                Server(id="srv-shape-a", name="A", hostname="a.example.test"),
                Server(id="srv-shape-b", name="B", hostname="b.example.test"),
            ]
        )
        db_session.commit()
        return ["srv-shape-a", "srv-shape-b"]

    def _expected(self, db_session, uid):
        from fastapi.encoders import jsonable_encoder

        from app.core.time import iso_utc
        from app.modules.users.models import User
        from app.modules.users.router import _user_response

        user = db_session.get(User, uid)
        db_session.refresh(user)
        expected = jsonable_encoder(_user_response(user))
        assert expected["created_at"] == iso_utc(user.created_at)
        assert expected["created_at"].endswith("Z")
        return expected

    def _assert_same(self, body, expected):
        # Nothing orders server_ids: two loads of the same assignments may swap them.
        def ordered(user):
            return {**user, "server_ids": sorted(user["server_ids"])}

        assert ordered(body) == ordered(expected)

    def test_created_at_is_rfc3339_utc(self, test_client, admin_user, db_session):
        # format: date-time promises an offset (R-0064): the API writes UTC with Z.
        res = test_client.get("/api/users", headers=_admin_headers(test_client))
        assert res.status_code == 200, res.text
        assert res.json() and all(u["created_at"].endswith("Z") for u in res.json()), res.text

    def test_post_without_servers(self, test_client, admin_user, db_session):
        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "shape-plain", "password": "validpass123"},
        )
        assert res.status_code == 201, res.text
        assert res.json()["server_ids"] == []
        self._assert_same(res.json(), self._expected(db_session, res.json()["id"]))

    def test_post_with_servers(self, test_client, admin_user, db_session):
        ids = self._servers(db_session)
        res = test_client.post(
            "/api/users",
            headers=_admin_headers(test_client),
            json={"username": "shape-srv", "password": "validpass123", "server_ids": ids},
        )
        assert res.status_code == 201, res.text
        assert sorted(res.json()["server_ids"]) == ids
        self._assert_same(res.json(), self._expected(db_session, res.json()["id"]))

    def test_put_with_and_without_servers(self, test_client, admin_user, db_session):
        ids = self._servers(db_session)
        headers = _admin_headers(test_client)
        uid = test_client.post(
            "/api/users",
            headers=headers,
            json={"username": "shape-put", "password": "validpass123"},
        ).json()["id"]
        for server_ids in (ids, []):
            res = test_client.put(
                f"/api/users/{uid}", headers=headers, json={"server_ids": server_ids}
            )
            assert res.status_code == 200, res.text
            assert sorted(res.json()["server_ids"]) == server_ids
            self._assert_same(res.json(), self._expected(db_session, uid))

    def test_get_list_with_and_without_servers(self, test_client, admin_user, db_session):
        ids = self._servers(db_session)
        headers = _admin_headers(test_client)
        test_client.post(
            "/api/users",
            headers=headers,
            json={"username": "shape-list", "password": "validpass123", "server_ids": ids},
        )
        res = test_client.get("/api/users", headers=headers)
        assert res.status_code == 200, res.text
        body = {u["id"]: u for u in res.json()}
        assert len(body) == 2
        assert {tuple(u["server_ids"]) != () for u in body.values()} == {True, False}
        for uid, got in body.items():
            self._assert_same(got, self._expected(db_session, uid))
