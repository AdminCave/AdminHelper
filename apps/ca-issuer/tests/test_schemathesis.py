# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Schema-driven fuzzing of the issuer API under each way a caller can present itself.

Three contexts: no headers at all, a gateway verdict without a certificate, and a
verdict with a real certificate — the shapes /renew has to tell apart. The
issuer never terminates mTLS itself; it trusts `x-client-verify: SUCCESS` plus
the escaped PEM the gateway forwards, so those headers ARE the credential here
and fuzzing them is fuzzing the auth boundary.

Like the other two services, `ignored_auth` is not in the check list: it counts
only security parameters the schema declares, and this app declares none (the
headers are read straight from the request). With nothing to strip it degrades
to "any 2xx is a failure", which says nothing about authentication. The real
rejection paths are pinned by hand in test_enroll_renew.py.
"""

from __future__ import annotations

import os
import tomllib
import urllib.parse
from pathlib import Path

import pytest
import schemathesis
from hypothesis import HealthCheck, Phase, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    ensure_resource_availability,
    negative_data_rejection,
    response_schema_conformance,
    use_after_free,
)

from app import config
from app.main import app
from app.tokens import EnrollmentGrant, InMemoryTokenStore
from tests import client_keys

_EXCLUDE_FILE = Path(__file__).parent / "schemathesis_exclude.toml"


def _read_exclusions(known: set[str], by_name: dict) -> tuple[dict[str, list], list[str]]:
    """Reads the exclusion list. Returns (waived checks per operation, dropped operations).

    Per check, not per operation — the same two kinds the server's suite uses (the
    three services share no test package, so the rule is spelled out per suite
    rather than imported across them). Taking an operation out wholesale waives
    not_a_server_error along with everything else, and that is the check that
    finds the 500s.

    Missing file -> nothing waived. A malformed entry, an id the schema does not
    know, or a check this suite does not run -> hard error: a typo waives nothing
    and says nothing, so the file would claim a handling that does not exist.
    """
    if not _EXCLUDE_FILE.exists():
        return {}, []
    data = tomllib.loads(_EXCLUDE_FILE.read_text(encoding="utf-8"))
    waived: dict[str, list] = {}
    dropped: list[str] = []
    for entry in data.get("exclude", []):
        operation_id, reason = entry.get("operation_id"), entry.get("reason")
        if not operation_id or not reason:
            raise ValueError(f"{_EXCLUDE_FILE.name}: every entry needs operation_id and reason")
        if entry.get("raises"):
            if entry.get("checks"):
                raise ValueError(
                    f"{_EXCLUDE_FILE.name}: {operation_id} has both `raises` and `checks` — "
                    "they mean different things (no response at all vs. a response one check "
                    "objects to), so one of them is wrong"
                )
            # The call dies on an uncaught exception before a response exists, so
            # no check can look at anything. Only here is dropping the whole
            # operation honest.
            dropped.append(operation_id)
            continue
        names = entry.get("checks")
        if not names:
            raise ValueError(
                f"{_EXCLUDE_FILE.name}: {operation_id} needs a non-empty `checks` list, or "
                "`raises = true` if the call itself throws — waiving a whole operation "
                "otherwise would silence not_a_server_error with it"
            )
        unknown_checks = sorted(set(names) - set(by_name))
        if unknown_checks:
            raise ValueError(
                f"{_EXCLUDE_FILE.name}: {operation_id} names checks this suite does not run: "
                f"{', '.join(unknown_checks)}"
            )
        waived.setdefault(operation_id, []).extend(by_name[n] for n in names)
    unknown = sorted((set(waived) | set(dropped)) - known)
    if unknown:
        raise ValueError(
            f"{_EXCLUDE_FILE.name}: no such operation_id in the schema: {', '.join(unknown)}"
        )
    return waived, dropped


# from_dict + .app rather than from_asgi: from_asgi fetches the schema over the
# transport and runs the application lifespan at import time.
_RAW_SCHEMA = app.openapi()
schema = schemathesis.openapi.from_dict(_RAW_SCHEMA)
schema.app = app
_KNOWN_OPERATION_IDS = {
    operation["operationId"]
    for path in _RAW_SCHEMA["paths"].values()
    for method, operation in path.items()
    if method in ("get", "post", "put", "patch", "delete") and "operationId" in operation
}

CHECKS = [
    not_a_server_error,
    response_schema_conformance,
    negative_data_rejection,
    use_after_free,
    ensure_resource_availability,
]
# The list is empty today. The loader still enforces the two kinds, so the first
# entry someone adds cannot quietly waive not_a_server_error along with the check
# it is actually about.
_WAIVED_BY_OPERATION, _DROPPED_OPERATIONS = _read_exclusions(
    _KNOWN_OPERATION_IDS, {check.__name__: check for check in CHECKS}
)
if _DROPPED_OPERATIONS:
    schema = schema.exclude(operation_id=_DROPPED_OPERATIONS)

# 0 in the PR gate (scripts/tests/run.sh and the CI job): only Hypothesis' explicit
# phase — the schema examples and schemathesis' coverage cases, the same cases for the
# same tree (scripts/tests/schemathesis_determinism.sh measures it). Any number > 0 runs
# every phase with that many generated examples; the weekly run (heavy.sh) sets 100.
# Hypothesis refuses max_examples=0, and under phases=[Phase.explicit] the count has no
# effect, so 0 becomes 1 there (a negative number still meets Hypothesis' own error).
MAX_EXAMPLES = int(os.environ.get("AH_SCHEMATHESIS_EXAMPLES", "0"))
_PHASES = [Phase.explicit] if MAX_EXAMPLES == 0 else list(Phase)


def _client_cert_pem(client) -> str:
    """A client certificate the ca-issuer itself issued, as the gateway would forward it.
    A self-signed stand-in carries no scope, so the issuer refuses it with a 403 on every
    route that reads it: the context would fuzz only that refusal (R-2256)."""
    client.app.state.token_store.mint(
        "fuzz-token", EnrollmentGrant(subject_id="schemathesis-client", scope="access")
    )
    response = client.post(
        "/enroll", json={"token": "fuzz-token", "csr": client_keys.csr_pem("schemathesis-client")}
    )
    assert response.status_code == 200, response.text
    return response.json()["cert"]


@pytest.fixture()
def auth_headers():
    """A fresh in-memory token store per test, plus the three header shapes.

    The TestClient context manager is what builds app.state.issuer — the lifespan
    creates it, and without entering it here the state would not exist yet. The
    store is then swapped rather than cleared: no coupling to its internals, and
    nothing a generated /enroll call writes leaks into the next test.

    One wrinkle: schemathesis keeps its own lifespan cache, so the very first
    call in a process runs the lifespan a second time and replaces the objects
    this fixture just set. Harmless — that path lands on a fresh empty in-memory
    store as well — but it means the swap below is what holds for every test
    after the first, not for all of them.
    """
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        store = InMemoryTokenStore()
        app.state.issuer.tokens = store
        app.state.token_store = store

        yield {
            "anonymous": {},
            "verified_without_cert": {config.HEADER_VERIFY: "SUCCESS"},
            "verified_with_cert": {
                config.HEADER_VERIFY: "SUCCESS",
                config.HEADER_CERT: urllib.parse.quote(_client_cert_pem(client)),
            },
        }


@pytest.mark.schemathesis
@pytest.mark.parametrize("context", ["anonymous", "verified_without_cert", "verified_with_cert"])
@schema.parametrize()
@settings(
    max_examples=MAX_EXAMPLES or 1,
    phases=_PHASES,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_api_under_every_auth_context(case, context, auth_headers):
    case.call_and_validate(  # A copy per example: the transport writes its own defaults (user-agent,
        # Accept, …) into the dict it is handed, and this one is shared by every
        # example of the test — without the copy the header set grows as the run
        # goes on and later examples are sent something the earlier ones were not.
        headers=dict(auth_headers[context]),
        checks=CHECKS,
        excluded_checks=_WAIVED_BY_OPERATION.get(
            case.operation.definition.raw.get("operationId") or "", []
        ),
    )


@pytest.mark.schemathesis
def test_the_certificate_context_reaches_the_routes_that_read_the_certificate(auth_headers):
    # The proof that the context fuzzes something: with a certificate the issuer does not
    # accept, /trust answers 403 to every example and the fuzz never gets past the check.
    from fastapi.testclient import TestClient

    # No `with`: the lifespan the fixture entered has built app.state already.
    response = TestClient(app).get("/trust", headers=auth_headers["verified_with_cert"])

    assert response.status_code == 200, response.text
