# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import socket
import time

from app.checkers.reason import reason


class TcpChecker:
    """TCP Port Check via socket.create_connection."""

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        target = config.get("target", "")
        port = config.get("port")
        timeout = config.get("timeout", 5)

        if not target or not port:
            return "unknown", "Target or port missing", None

        # NO private/reserved block here (unlike the http checker): checking an
        # internal service port (postgres, redis, an app on 10.x) is exactly
        # what this check exists for. Admin-only creation plus a connect-only
        # signal (no response body) makes the residual port-scan risk
        # acceptable; http + alert webhooks stay guarded because they return or
        # forward content.

        try:
            start = time.monotonic()
            sock = socket.create_connection((target, int(port)), timeout=timeout)
            duration = (time.monotonic() - start) * 1000
            sock.close()
            return (
                "ok",
                f"Port {port} open ({duration:.1f} ms)",
                {"tcp_connect_ms": round(duration, 2)},
            )
        except TimeoutError:
            return "critical", f"Port {port}: timeout after {timeout}s", None
        except ConnectionRefusedError:
            return "critical", f"Port {port}: connection refused", None
        except OSError as exc:
            return "critical", f"Port {port}: {reason(exc)}", None
