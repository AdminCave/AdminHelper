# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The ALLOWED_IPS filter as a caller of the assembled app sees it: it is mounted, it refuses
an address outside the list on every path, lets an address inside through, and filters nothing
when the list is empty. The pieces (parsing, header trust) are covered in test_ip_filter.py."""

import pytest
from fastapi.testclient import TestClient

import app.core.middleware as mw
from app.main import app

INSIDE = "198.51.100.7"
OUTSIDE = "203.0.113.9"


@pytest.fixture
def allow_list(monkeypatch):
    monkeypatch.setattr(mw, "_ALLOWED_NETWORKS", mw._parse_networks("198.51.100.0/24", "TEST"))
    monkeypatch.setattr(mw, "_TRUSTED_PROXIES", [])
    monkeypatch.setattr(mw, "TRUST_PROXY_HEADERS", False)


def _client(ip: str) -> TestClient:
    return TestClient(app, client=(ip, 50000))


def test_the_filter_is_mounted_on_the_app():
    assert any(m.cls is mw.IPFilterMiddleware for m in app.user_middleware)


@pytest.mark.parametrize("path", ["/api/health", "/api/nothing-here", "/api/internalx"])
def test_an_address_outside_the_list_is_refused_on_every_path(allow_list, path):
    resp = _client(OUTSIDE).get(path)
    assert resp.status_code == 403, resp.text
    assert OUTSIDE in resp.json()["detail"]


def test_an_address_inside_the_list_gets_through(allow_list):
    assert _client(INSIDE).get("/api/health").status_code == 200


def test_an_empty_list_filters_nothing(monkeypatch):
    monkeypatch.setattr(mw, "_ALLOWED_NETWORKS", [])
    assert _client(OUTSIDE).get("/api/health").status_code == 200


def test_a_forwarded_for_header_from_an_untrusted_peer_does_not_open_the_door(
    allow_list, monkeypatch
):
    monkeypatch.setattr(mw, "_TRUSTED_PROXIES", mw._parse_networks("192.0.2.1", "TEST"))
    resp = _client(OUTSIDE).get("/api/health", headers={"X-Forwarded-For": INSIDE})
    assert resp.status_code == 403, resp.text


def test_a_forwarded_for_header_from_the_trusted_proxy_is_honoured(allow_list, monkeypatch):
    monkeypatch.setattr(mw, "_TRUSTED_PROXIES", mw._parse_networks("192.0.2.1", "TEST"))
    resp = _client("192.0.2.1").get("/api/health", headers={"X-Forwarded-For": INSIDE})
    assert resp.status_code == 200, resp.text
    refused = _client("192.0.2.1").get("/api/health", headers={"X-Forwarded-For": OUTSIDE})
    assert refused.status_code == 403, refused.text


# R-1949: the monitoring calls /api/internal/* at server:8080 from the compose network, whose
# address ALLOWED_IPS does not hold. Such a direct call passes the filter; the route still
# demands X-Internal-Key.


@pytest.fixture
def internal_key(monkeypatch, db_session):
    from app.core import auth
    from app.core.database import get_db

    monkeypatch.setattr(auth, "MONITOR_API_KEY", "k" * 32)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    return "k" * 32


def test_a_direct_internal_call_passes_the_filter_and_meets_the_key(allow_list, internal_key):
    client = _client(OUTSIDE)
    with_key = client.get("/api/internal/servers", headers={"X-Internal-Key": internal_key})
    assert with_key.status_code == 200, with_key.text
    without = client.get("/api/internal/servers")
    assert without.status_code in (401, 403), without.text
    assert OUTSIDE not in without.text


def test_an_internal_call_through_the_trusted_proxy_stays_filtered(
    allow_list, internal_key, monkeypatch
):
    monkeypatch.setattr(mw, "_TRUSTED_PROXIES", mw._parse_networks("192.0.2.1", "TEST"))
    resp = _client("192.0.2.1").get(
        "/api/internal/servers",
        headers={"X-Internal-Key": internal_key, "X-Forwarded-For": OUTSIDE},
    )
    assert resp.status_code == 403, resp.text
    assert OUTSIDE in resp.json()["detail"]


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP"])
def test_an_internal_call_carrying_a_forwarding_header_stays_filtered(
    allow_list, internal_key, header
):
    resp = _client(OUTSIDE).get(
        "/api/internal/servers", headers={"X-Internal-Key": internal_key, header: OUTSIDE}
    )
    assert resp.status_code == 403, resp.text


def test_an_internal_call_from_the_trusted_proxy_without_header_stays_filtered(
    allow_list, internal_key, monkeypatch
):
    monkeypatch.setattr(mw, "_TRUSTED_PROXIES", mw._parse_networks("192.0.2.1", "TEST"))
    resp = _client("192.0.2.1").get(
        "/api/internal/servers", headers={"X-Internal-Key": internal_key}
    )
    assert resp.status_code == 403, resp.text
