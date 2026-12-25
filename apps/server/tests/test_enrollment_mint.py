# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Human enrollment-token minting (A5): a logged-in user mints a one-time,
access-scoped token to redeem at the ca-issuer for its mTLS client cert."""

from __future__ import annotations

import datetime

import pytest

from app.core.auth import hash_api_key
from app.core.time import utcnow_naive
from app.modules.enrollment import router as enrollment_router
from app.modules.enrollment.models import EnrollmentToken


def _login(test_client, username: str, password: str) -> str:
    resp = test_client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _expires_at(body: dict) -> datetime.datetime:
    """``expiresAt`` of a grant as naive UTC, after checking it is UTC with ``Z``."""
    value = body["expiresAt"]
    assert value.endswith("Z"), value
    parsed = datetime.datetime.fromisoformat(value.removesuffix("Z"))
    assert parsed.tzinfo is None, value
    return parsed


def _row(db_session, raw_token: str) -> EnrollmentToken:
    return (
        db_session.query(EnrollmentToken)
        .filter(EnrollmentToken.hashed_token == hash_api_key(raw_token))
        .one()
    )


def test_mint_returns_access_scoped_token(test_client, admin_user, db_session):
    token = _login(test_client, "admin", "adminpass")
    res = test_client.post("/api/enrollment/token", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["subjectId"] == "admin"  # the cert CN = username, issuer-dictated
    assert body["scope"] == "access"
    assert body["enrollPort"] == 8444
    assert body["token"]

    # The minted row is consumable: hashed with the same SHA-256 the ca-issuer
    # uses, access scope, the username as identity, still valid.
    row = (
        db_session.query(EnrollmentToken)
        .filter(EnrollmentToken.hashed_token == hash_api_key(body["token"]))
        .one()
    )
    assert row.subject_id == "admin"
    assert row.scope == "access"
    assert row.browser is False
    assert row.used_at is None
    assert row.is_valid()


def test_mint_requires_authentication(test_client):
    # No JWT -> the bootstrap door is still auth-gated.
    res = test_client.post("/api/enrollment/token")
    assert res.status_code == 401


def test_mint_uses_the_callers_identity(test_client, normal_user, db_session):
    # A non-admin user mints a token for THEIR username, not someone else's.
    token = _login(test_client, "viewer", "viewerpass")
    res = test_client.post("/api/enrollment/token", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200, res.text
    assert res.json()["subjectId"] == "viewer"


def test_mint_browser_flag_marks_long_lived_token(test_client, admin_user, db_session):
    # browser=true -> the ca-issuer signs a long-lived leaf (D5), for the P12 the
    # desktop exports to the browser cert store (A5c).
    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token?browser=true",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["browser"] is True
    row = (
        db_session.query(EnrollmentToken)
        .filter(EnrollmentToken.hashed_token == hash_api_key(res.json()["token"]))
        .one()
    )
    assert row.browser is True


# ── /token/for — admin mints FOR another user (ADR 0003 decoupled door) ──────


def test_admin_mint_for_other_user(test_client, admin_user, normal_user, db_session):
    # The decoupled-enrollment door: an admin mints a token FOR another existing
    # user, who redeems it certless at :8444 — no :443 login by the new user.
    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["subjectId"] == "viewer"  # cert CN = the TARGET user, not the admin
    assert body["scope"] == "access"
    row = (
        db_session.query(EnrollmentToken)
        .filter(EnrollmentToken.hashed_token == hash_api_key(body["token"]))
        .one()
    )
    assert row.subject_id == "viewer"
    assert row.used_at is None
    assert row.is_valid()


def test_mint_for_unknown_user_is_404(test_client, admin_user):
    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "ghost"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 404, res.text


def test_mint_for_requires_admin(test_client, normal_user):
    # A non-admin must not mint tokens for other identities (rejected before the
    # user lookup, so it does not matter that "viewer" exists).
    token = _login(test_client, "viewer", "viewerpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 403, res.text


def test_mint_for_requires_authentication(test_client):
    res = test_client.post("/api/enrollment/token/for", json={"username": "admin"})
    assert res.status_code == 401


def test_self_mint_writes_audit(test_client, admin_user, db_session):
    from app.modules.audit.models import AuditLog

    token = _login(test_client, "admin", "adminpass")
    res = test_client.post("/api/enrollment/token", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200, res.text
    # 3.9: minting a cert-granting token must leave an audit trail (self-mint).
    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "enrollment.token.minted", AuditLog.object_id == "admin")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert row.actor_id == str(admin_user.id)


def test_admin_mint_for_writes_audit(test_client, admin_user, normal_user, db_session):
    from app.modules.audit.models import AuditLog

    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    # 3.9: an admin minting FOR another identity is the sensitive path — the audit
    # row records who (actor=admin) minted for whom (object_id=viewer).
    row = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "enrollment.token.minted_for",
            AuditLog.object_id == "viewer",
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert row.actor_id == str(admin_user.id)


def test_admin_mint_for_browser_flags_long_lived_leaf(
    test_client, admin_user, normal_user, db_session
):
    from app.modules.audit.models import AuditLog

    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "viewer", "browser": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    # 3.32: a browser=true grant for another identity is a long-lived (~1y) leaf that
    # is only revocable under enforcement — the audit detail must flag that.
    row = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "enrollment.token.minted_for",
            AuditLog.object_id == "viewer",
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert "long-lived" in row.detail and "MTLS_ENFORCE" in row.detail


def _self_mint_audit_detail(test_client, db_session, query: str) -> str:
    from app.modules.audit.models import AuditLog

    token = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        f"/api/enrollment/token{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "enrollment.token.minted", AuditLog.object_id == "admin")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    return row.detail


def test_self_mint_browser_flags_long_lived_leaf(test_client, admin_user, db_session):
    # R-0204: a self-minted browser grant is the same long-lived (~1y) leaf as one an
    # admin mints for another user — the audit detail flags it alike, still marked self.
    detail = _self_mint_audit_detail(test_client, db_session, "?browser=true")
    assert "long-lived" in detail and "MTLS_ENFORCE" in detail
    assert detail.endswith("(self)")


def test_self_mint_without_browser_has_no_long_lived_flag(test_client, admin_user, db_session):
    assert _self_mint_audit_detail(test_client, db_session, "") == "browser=False (self)"


def test_mint_for_writes_audit(test_client, admin_user, normal_user, db_session):
    # 6.81: the admin-mint /token/for path must leave an audit trail (3.32) — a long-lived for-another
    # grant has to be greppable. The finding described the pre-3.32 state ("it doesn't"); this pins
    # the current behaviour so the audit line can't silently regress out again.
    from app.modules.audit.models import AuditLog

    tok = _login(test_client, "admin", "adminpass")
    res = test_client.post(
        "/api/enrollment/token/for",
        json={"username": "viewer"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 200, res.text
    n = db_session.query(AuditLog).filter(AuditLog.action == "enrollment.token.minted_for").count()
    assert n == 1, f"expected exactly one enrollment audit row, got {n}"


# ── ttl_minutes and expiresAt (R-0396: the web panel shows the server's expiry) ──


def _mint_for(test_client, json: dict):
    token = _login(test_client, "admin", "adminpass")
    return test_client.post(
        "/api/enrollment/token/for",
        json=json,
        headers={"Authorization": f"Bearer {token}"},
    )


def test_mint_for_defaults_to_ten_minutes(test_client, admin_user, normal_user, db_session):
    before = utcnow_naive()
    res = _mint_for(test_client, {"username": "viewer"})
    after = utcnow_naive()
    assert res.status_code == 200, res.text
    expires = _expires_at(res.json())
    ttl = datetime.timedelta(minutes=10)
    assert before + ttl <= expires <= after + ttl
    # What the client is told is what the issuer will check: the stored row.
    assert expires == _row(db_session, res.json()["token"]).expires_at


@pytest.mark.parametrize("minutes", [60, 1440])
def test_mint_for_stores_the_chosen_ttl(test_client, admin_user, normal_user, db_session, minutes):
    before = utcnow_naive()
    res = _mint_for(test_client, {"username": "viewer", "ttl_minutes": minutes})
    after = utcnow_naive()
    assert res.status_code == 200, res.text
    ttl = datetime.timedelta(minutes=minutes)
    stored = _row(db_session, res.json()["token"]).expires_at
    assert before + ttl <= stored <= after + ttl
    assert _expires_at(res.json()) == stored


@pytest.mark.parametrize("minutes", [0, 1441])
def test_mint_for_rejects_a_ttl_out_of_range(
    test_client, admin_user, normal_user, db_session, minutes
):
    res = _mint_for(test_client, {"username": "viewer", "ttl_minutes": minutes})
    assert res.status_code == 422, res.text
    assert res.json()["detail"][0]["loc"][-1] == "ttl_minutes"
    assert db_session.query(EnrollmentToken).filter_by(subject_id="viewer").count() == 0


def test_mint_for_audit_names_the_ttl(test_client, admin_user, normal_user, db_session):
    from app.modules.audit.models import AuditLog

    res = _mint_for(test_client, {"username": "viewer", "ttl_minutes": 60})
    assert res.status_code == 200, res.text
    row = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "enrollment.token.minted_for",
            AuditLog.object_id == "viewer",
        )
        .one()
    )
    assert row.detail == "browser=False, ttl=60min"


def test_self_mint_returns_expires_at(test_client, admin_user, db_session):
    token = _login(test_client, "admin", "adminpass")
    before = utcnow_naive()
    res = test_client.post("/api/enrollment/token", headers={"Authorization": f"Bearer {token}"})
    after = utcnow_naive()
    assert res.status_code == 200, res.text
    expires = _expires_at(res.json())
    ttl = datetime.timedelta(minutes=10)
    assert before + ttl <= expires <= after + ttl
    assert expires == _row(db_session, res.json()["token"]).expires_at


def test_self_mint_is_limited_per_user(
    test_client, admin_user, normal_user, db_session, monkeypatch
):
    monkeypatch.setattr(enrollment_router, "_TOKEN_LIMIT", (2, 3600))
    viewer = {"Authorization": f"Bearer {_login(test_client, 'viewer', 'viewerpass')}"}
    codes = [
        test_client.post("/api/enrollment/token", headers=viewer).status_code for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    # Nothing is minted beyond the limit.
    assert db_session.query(EnrollmentToken).filter_by(subject_id="viewer").count() == 2

    # Another user has a count of their own, and an admin mints for the limited one.
    admin = {"Authorization": f"Bearer {_login(test_client, 'admin', 'adminpass')}"}
    assert test_client.post("/api/enrollment/token", headers=admin).status_code == 200
    for _ in range(3):
        assert _mint_for(test_client, {"username": "viewer"}).status_code == 200
