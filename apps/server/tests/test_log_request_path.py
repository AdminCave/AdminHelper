# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A warning that names the request path escapes control characters in it.

`request.url.path` is percent-decoded, so a `%1B` in the URL is a real ESC byte by the
time it reaches a log call, and a client could drive the terminal of whoever tails the log.
(starlette's URL parser drops CR, LF and TAB; the other control characters stay.) The calls
write the path with %r, which escapes it."""

import asyncio
import logging

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import app.core.middleware as mw
from app.core import identity

# Decoded, as request.url.path hands it over: an ESC sequence and a BEL.
FORGED = "/api/x\x1b[2Jfake\x07"


def _request(path: str = FORGED) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [],
            "client": ("192.0.2.9", 4000),
        }
    )


def _assert_escaped(caplog) -> None:
    records = [r for r in caplog.records if r.levelno >= logging.DEBUG]
    assert records
    for record in records:
        message = record.getMessage()
        assert "\x1b" not in message
        assert "\x07" not in message
        assert "\\x1b" in message


def test_ip_filter_refusal_escapes_the_path(monkeypatch, caplog):
    monkeypatch.setattr(mw, "_ALLOWED_NETWORKS", mw._parse_networks("198.51.100.0/24", "TEST"))

    async def call_next(_request):
        raise AssertionError("a refused IP must not reach the app")

    with caplog.at_level(logging.WARNING, logger=mw.logger.name):
        response = asyncio.run(mw.IPFilterMiddleware(app=None).dispatch(_request(), call_next))

    assert response.status_code == 403
    _assert_escaped(caplog)


@pytest.mark.parametrize("verified", [True, False])
def test_permissive_scope_check_escapes_the_path(monkeypatch, caplog, verified):
    monkeypatch.setattr(identity.config, "MTLS_ENFORCE", False)
    client = identity.ClientIdentity(verified=verified, cn="x", scope="agent" if verified else None)

    with caplog.at_level(logging.DEBUG, logger=identity.logger.name):
        identity.check_scope(_request(), client, db=None, allowed=frozenset({"admin"}))

    _assert_escaped(caplog)


def test_refused_certificate_escapes_the_path(caplog):
    client = identity.ClientIdentity(verified=True, cn="x", scope="admin")

    with (
        caplog.at_level(logging.WARNING, logger=identity.logger.name),
        pytest.raises(HTTPException),
    ):
        identity._deny_refused(_request(), client)

    _assert_escaped(caplog)


def test_a_certificate_of_another_user_escapes_the_username(monkeypatch, caplog):
    """R-2116: the username comes from the login body; a line break in it must not start a
    second, forged log line."""
    client = identity.ClientIdentity(verified=True, cn="alice", scope=identity.SCOPE_ACCESS)
    monkeypatch.setattr(identity, "get_client_identity", lambda _request: client)
    monkeypatch.setattr(identity, "_refused", lambda *_args: False)

    with (
        caplog.at_level(logging.WARNING, logger=identity.logger.name),
        pytest.raises(HTTPException),
    ):
        identity.require_cert_user(_request("/api/auth/login"), "bob\nFORGED line", db=None)

    records = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "\n" not in message
    assert "'bob\\nFORGED line'" in message


def test_a_certificate_of_another_server_escapes_the_server_id(monkeypatch, caplog):
    """R-2467: the server id comes from the path, percent-decoded."""
    client = identity.ClientIdentity(verified=True, cn="srv-2", scope=identity.SCOPE_AGENT)
    monkeypatch.setattr(identity, "get_client_identity", lambda _request: client)

    with (
        caplog.at_level(logging.WARNING, logger=identity.logger.name),
        pytest.raises(HTTPException),
    ):
        identity.require_cert_server("srv-1\nFORGED line", _request("/api/monitoring/agent/x/plan"))

    records = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "\n" not in message
    assert "'srv-1\\nFORGED line'" in message
