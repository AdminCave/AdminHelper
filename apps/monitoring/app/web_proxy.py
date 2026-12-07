# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A TLS proxy in front of a web server, told by the certificate it serves (R-1925).

The module web_domain checks a TLS vhost twice: `certificate`, the agent's handshake on
loopback, and `outside`, the monitoring service's handshake from outside. Behind a TLS proxy
the agent sees only the backend's certificate. When the SHA-256 of the leaf the agent was
served differs from the one served outside, the proxy's certificate is the one users see:
`certificate` rates at most info, and `outside` rates the expiry with the agent check's
thresholds (central/tls.py). Same hashes, or a side without a fresh one: both as before.

The pairing stands here and not in the catalog: a field or rule there changed the module's
check hash and opened every adopted instance for a new adoption (docs/features/web-domain-proxy.md).
"""

from __future__ import annotations

import json
import re
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.time import utcnow_naive
from app.exception_scope import runs
from app.models import MonitorCheck, MonitorState

MODULE = "web_domain"
INSIDE = "certificate"
OUTSIDE = "outside"
# Both checks run hourly: a hash counts for two runs of the other side plus one agent run,
# so a run that was late once does not end the proxy case.
FRESH_S = 2 * 3600 + 300
_SHA256 = re.compile(r"[0-9a-f]{64}")


def sha256_or_none(value: object) -> str | None:
    """`value` if it is a SHA-256 in lowercase hex, the form both sides write; else None."""
    return value if isinstance(value, str) and _SHA256.fullmatch(value) else None


def differ(inside: object, outside: object) -> bool:
    """Whether both hashes are there and differ: the sign of a TLS proxy."""
    a, b = sha256_or_none(inside), sha256_or_none(outside)
    return a is not None and b is not None and a != b


def _is(check: MonitorCheck, key: str) -> bool:
    return check.module_id == MODULE and check.module_check_key == key


def _partner_state(db: Session, check: MonitorCheck, key: str) -> MonitorState | None:
    """The state of the module's check `key` at the same server and instance, if it runs."""
    instance = (
        MonitorCheck.module_instance.is_(None)
        if check.module_instance is None
        else MonitorCheck.module_instance == check.module_instance
    )
    return (
        db.query(MonitorState)
        .join(MonitorCheck, MonitorCheck.id == MonitorState.check_id)
        .filter(
            MonitorCheck.server_id == check.server_id,
            MonitorCheck.module_id == MODULE,
            instance,
            MonitorCheck.module_check_key == key,
            runs,
        )
        .order_by(MonitorCheck.id)
        .first()
    )


def _details(state: MonitorState | None) -> dict:
    try:
        details = json.loads(state.details) if state and state.details else None
    except (TypeError, ValueError):
        return {}
    return details if isinstance(details, dict) else {}


def _fresh_details(db: Session, check: MonitorCheck, key: str) -> dict:
    """The details of the partner `key`, if its last run is at most FRESH_S old; else {}."""
    state = _partner_state(db, check, key)
    fresh = state is not None and state.last_check is not None
    if fresh and utcnow_naive() - state.last_check <= timedelta(seconds=FRESH_S):
        return _details(state)
    return {}


def fingerprints(db: Session, check: MonitorCheck, report: dict) -> dict[str, str | None] | None:
    """For the check `certificate` of web_domain: the hash the agent was served in this
    report and the one `outside` saw in a fresh run. None for every other check."""
    if not _is(check, INSIDE) or check.server_id is None:
        return None
    probes = report.get("probes")
    result = probes.get(check.id) if isinstance(probes, dict) else None
    values = result.get("values") if isinstance(result, dict) else None
    served = sha256_or_none(values.get("served_sha256")) if isinstance(values, dict) else None
    public = sha256_or_none(_fresh_details(db, check, OUTSIDE).get("sha256"))
    return {"served": served, "public": public}


def inside_sha256(db: Session, check: MonitorCheck) -> str | None:
    """For the check `outside` of web_domain: the hash the agent was served in a fresh run
    of `certificate`, as that run kept it (`fingerprints.served`). None otherwise."""
    if not _is(check, OUTSIDE) or check.server_id is None:
        return None
    prints = _fresh_details(db, check, INSIDE).get("fingerprints")
    return sha256_or_none(prints.get("served")) if isinstance(prints, dict) else None
