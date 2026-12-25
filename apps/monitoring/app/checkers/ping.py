# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import ipaddress
import re
import subprocess

from app.checkers.reason import reason

# A hostname or IPv4 address: it starts with a letter or a digit, so ping never reads
# it as an option. fullmatch, since $ also matches before a trailing newline.
_VALID_HOST = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


def _valid_target(target: str) -> bool:
    """A hostname, an IPv4 address or an IPv6 address without a zone index."""
    if len(target) > 253:
        return False
    if _VALID_HOST.fullmatch(target):
        return True
    try:
        return ipaddress.IPv6Address(target).scope_id is None
    except ValueError:
        return False


class PingChecker:
    """ICMP Ping Check via subprocess."""

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        target = config.get("target", "")
        timeout = config.get("timeout", 5)

        if not target:
            return "unknown", "No target given", None

        if not _valid_target(target):
            return "unknown", "Invalid target (only hostnames and IPs allowed)", None

        # NO private/reserved block here (unlike the http checker): monitoring
        # servers on RFC1918 networks IS the product's core use case — a ping
        # check that refuses 10.x/192.168.x is useless for a self-hosted
        # infrastructure tool. The risk is acceptable because check creation is
        # admin-only (require_internal behind the server's admin proxy) and an
        # ICMP probe yields reachability only, never response content. The
        # http checker and alert webhooks stay guarded: those DO return/forward
        # response bodies (cloud metadata credentials).

        try:
            result = subprocess.run(
                ["ping", "-c", "1", "-W", str(timeout), "--", target],
                capture_output=True,
                text=True,
                timeout=timeout + 2,
            )

            if result.returncode == 0:
                rtt = _parse_rtt(result.stdout)
                return (
                    "ok",
                    f"Reachable ({rtt:.1f} ms)" if rtt is not None else "Reachable",
                    {"ping_rtt_ms": rtt} if rtt is not None else None,
                )
            else:
                return "critical", f"{target} unreachable", None

        except subprocess.TimeoutExpired:
            return "critical", f"Timeout after {timeout}s", None
        except Exception as exc:
            return "unknown", f"Error: {reason(exc)}", None


def _parse_rtt(output: str) -> float | None:
    """Extracts the round-trip time from the ping output."""
    match = re.search(r"time[=<](\d+\.?\d*)", output)
    if match:
        return float(match.group(1))
    return None
