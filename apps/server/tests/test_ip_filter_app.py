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


@pytest.mark.parametrize("path", ["/api/health", "/api/internal/anything", "/api/nothing-here"])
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
