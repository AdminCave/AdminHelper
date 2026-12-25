# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Why a check could not reach its target, in fixed words.

The text of an exception is the library's and changes with it; a check's message is shown
and sent on, so it says one of a few known things (R-2504).
"""

from __future__ import annotations

import os
import socket
import ssl


def reason(exc: BaseException) -> str:
    """The cause of `exc` in the words of the operating system or OpenSSL has for its code,
    else the type of `exc`. httpx wraps the socket's error, so the chain is searched."""
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        text = _known(cause)
        if text:
            return text
        cause = cause.__cause__ or cause.__context__
    return type(exc).__name__


def _known(exc: BaseException) -> str | None:
    if isinstance(exc, ssl.SSLCertVerificationError):
        # OpenSSL's words for the verify code; at most they name the host.
        return getattr(exc, "verify_message", None) or None
    if isinstance(exc, ssl.SSLError):
        return f"TLS error {exc.reason}" if exc.reason else None
    if isinstance(exc, socket.gaierror):
        return "name could not be resolved"
    if isinstance(exc, OSError) and exc.errno:
        return os.strerror(exc.errno)
    return None
