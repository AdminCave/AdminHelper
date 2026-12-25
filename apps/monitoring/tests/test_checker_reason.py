# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A check's message names the cause in fixed words, never in an exception's own (R-2504)."""

import errno
import socket
import ssl

import httpx
import pytest

from app.checkers import http as http_mod
from app.checkers.ping import PingChecker
from app.checkers.reason import reason
from app.checkers.tcp import TcpChecker

from ._helpers import no_env_proxy

_TEXT = "text of the library"


def _chained(outer: Exception, cause: Exception) -> Exception:
    outer.__cause__ = cause
    return outer


def _cert_error() -> ssl.SSLCertVerificationError:
    exc = ssl.SSLCertVerificationError(1, f"[SSL: CERTIFICATE_VERIFY_FAILED] {_TEXT}")
    exc.verify_code, exc.verify_message = 10, "certificate has expired"
    return exc


def _tls_error() -> ssl.SSLError:
    exc = ssl.SSLError(1, f"[SSL: WRONG_VERSION_NUMBER] {_TEXT}")
    exc.reason = "WRONG_VERSION_NUMBER"
    return exc


@pytest.mark.parametrize(
    ("exc", "text"),
    [
        (ConnectionRefusedError(errno.ECONNREFUSED, _TEXT), "Connection refused"),
        (OSError(errno.EHOSTUNREACH, _TEXT), "No route to host"),
        (socket.gaierror(socket.EAI_NONAME, _TEXT), "name could not be resolved"),
        (_cert_error(), "certificate has expired"),
        (_tls_error(), "TLS error WRONG_VERSION_NUMBER"),
        (OSError(_TEXT), "OSError"),
        (ValueError(_TEXT), "ValueError"),
        (httpx.ConnectError(_TEXT), "ConnectError"),
        (_chained(httpx.ConnectError(_TEXT), _cert_error()), "certificate has expired"),
    ],
)
def test_the_reason_is_the_innermost_known_cause(exc, text):
    assert reason(exc) == text


def _raise(exc):
    def raiser(*_a, **_k):
        raise exc

    return raiser


@pytest.mark.parametrize(
    ("exc", "result"),
    [
        (httpx.ConnectError(_TEXT), ("critical", "Connection failed: ConnectError", None)),
        (httpx.InvalidURL(_TEXT), ("unknown", "Error: InvalidURL", None)),
        (ValueError(_TEXT), ("unknown", "Error: ValueError", None)),
    ],
)
def test_an_http_check_does_not_quote_the_exception(monkeypatch, exc, result):
    no_env_proxy(monkeypatch)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _raise(exc))
    # Public on purpose, as in test_http_checker.py: the guard refuses RFC 5737 addresses.
    assert http_mod.HttpChecker().run({"url": "http://93.184.216.34/"}) == result


def test_tcp_and_ping_do_not_quote_the_exception(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _raise(OSError(_TEXT)))
    monkeypatch.setattr("subprocess.run", _raise(ValueError(_TEXT)))

    assert TcpChecker().run({"target": "192.0.2.1", "port": 80}) == (
        "critical",
        "Port 80: OSError",
        None,
    )
    assert PingChecker().run({"target": "192.0.2.1"})[:2] == ("unknown", "Error: ValueError")
