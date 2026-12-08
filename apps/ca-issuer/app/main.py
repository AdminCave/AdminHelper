# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""AdminHelper — ca-issuer service (PKI plane, ADR 0001).

Internal-only. The only component that holds the online intermediate keys and
signs certificates. Two doors, each self-authorizing:
  POST /enroll  — one-time token  → first leaf
  POST /renew   — gateway-verified current cert → follow-up leaf
and one answer to the same check as /renew:
  GET  /trust   — gateway-verified current cert → trust generation of its scope (R-1054)
"""

from __future__ import annotations

import logging
import logging.config
import os
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from app import config, gateway_peer, trust
from app.issuer import IssuanceError, Issuer, IssuerUnavailable
from app.storage import Intermediate, ensure_frps_cert, ensure_gateway_cert, ensure_hierarchy
from app.tokens import InMemoryTokenStore, TokenStore

# The format of ah_common.logging_config, so `docker compose logs` reads the same for all
# three services; ah_common itself is not in this image (R-0699).
_LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(process)d] %(name)s %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _log_level() -> str:
    raw = os.environ.get("LOG_LEVEL", "")
    level = raw.strip().upper() or "INFO"
    # A fixed list, not getLevelName: uvicorn registers TRACE, and any package may add a name.
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError(f"LOG_LEVEL={raw!r} is not one of DEBUG, INFO, WARNING, ERROR, CRITICAL")
    return level


def configure_logging() -> None:
    level = _log_level()
    console = {"handlers": ["console"], "level": level, "propagate": False}
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"default": {"format": _LOG_FORMAT, "datefmt": _DATE_FORMAT}},
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "stream": "ext://sys.stderr",
                },
            },
            "root": {"handlers": ["console"], "level": level},
            # uvicorn installs its own handlers before it imports the app; re-route them.
            "loggers": {"uvicorn": console, "uvicorn.access": console, "uvicorn.error": console},
        }
    )


configure_logging()
logger = logging.getLogger("ca-issuer")


def provision_boot_material(intermediates: dict[str, Intermediate]) -> None:
    """First-boot bootstrap: hand the gateway + frps their TLS material and the server
    the listed intermediates. Kept separate from build_issuer so constructing the
    issuer has NO side effects on foreign volumes — calling build_issuer in a
    test/script must not provision certs into whatever CA_*_DIR happens to be set."""
    # The server checks the issuer of a client cert against these (R-1009): the gateway
    # anchors at the root and lets a dropped intermediate through. First, so a failing
    # gateway or frps step after a rotation leaves no list with a dropped intermediate.
    if config.trust_dir():
        trust.write_trust(Path(config.trust_dir()), intermediates)
    # The gateway can't sign its own leaf (chicken-egg, D6): give it an
    # access-signed TLS leaf + trust bundle.
    if config.gateway_cert_dir():
        if config.covers_frps_tls_name(config.gateway_domain()):
            raise RuntimeError(
                f"DOMAIN must not cover {config.FRPS_TLS_NAME}: only the frps leaf carries it"
            )
        ensure_gateway_cert(
            Path(config.gateway_cert_dir()),
            intermediates["access"],
            config.gateway_domain(),
            config.gateway_extra_sans(),
        )
    # frps gets a tunnel-signed server cert + the tunnel trust bundle (A7),
    # replacing its former self-run FRP CA.
    if config.frps_cert_dir():
        ensure_frps_cert(
            Path(config.frps_cert_dir()),
            intermediates["tunnel"],
            config.frps_server_addr(),
            config.frps_leaf_sans(),
            # The desktop STCP visitor presents its access cert (F2), so frps must
            # trust the access intermediate alongside tunnel.
            extra_trust=(intermediates["access"],),
        )


def record_inventory() -> None:
    """Write the snapshot of the infrastructure certificates (app.inventory) when the DB
    store is configured. A failure is logged and the start goes on: the overview must not
    cost the enrollment. Only the exception type is logged, a driver error may quote the
    connection string with its password."""
    if not config.database_url():
        return
    from app import inventory
    from app.db import make_engine

    def _dir(value: str) -> Path | None:
        return Path(value) if value else None

    try:
        certs = inventory.collect(
            config.pki_dir(), _dir(config.gateway_cert_dir()), _dir(config.frps_cert_dir())
        )
        engine = make_engine(config.database_url())
        try:
            inventory.record(engine, certs)
        finally:
            engine.dispose()
    except Exception as exc:
        logger.warning("Certificate overview not written (%s)", type(exc).__name__)


def build_issuer(
    intermediates: dict[str, Intermediate], token_store: TokenStore | None = None
) -> Issuer:
    """Wire an Issuer over an already-loaded hierarchy + a token store. Pure
    construction — hierarchy load + boot provisioning happen in lifespan.

    With DATABASE_URL set, tokens come from the shared AdminHelper DB; otherwise
    an in-memory store is used (tests/dev). Tests may inject their own store."""
    if token_store is None:
        if config.database_url():
            from app.db import DbTokenStore, make_engine

            token_store = DbTokenStore(make_engine(config.database_url()))
            logger.info("Token-Store: DB")
        elif config.allow_memory_store():
            token_store = InMemoryTokenStore()
            logger.warning("Token-Store: in-memory — NUR für dev/tests (nicht thread-safe)")
        else:
            # Fail loud, don't silently fall back: an empty DATABASE_URL in prod (env typo,
            # forgotten variable) would otherwise 403 every enrollment while tokens sit in the
            # DB, sending the operator to debug token handling instead of the env (4.17).
            raise RuntimeError(
                "DATABASE_URL fehlt — der In-Memory-Store ist nur mit CA_ALLOW_MEMORY_STORE=1 "
                "erlaubt (dev/tests)."
            )
    return Issuer(intermediates, token_store)


@asynccontextmanager
async def lifespan(app: FastAPI):
    intermediates = ensure_hierarchy(config.pki_dir(), config.root_passphrase())
    provision_boot_material(intermediates)
    record_inventory()
    issuer = build_issuer(intermediates)  # auto-selects DB store or in-memory
    app.state.issuer = issuer
    app.state.token_store = issuer.tokens  # exposed for tests / the server mint flow
    logger.info("ca-issuer bereit (PKI geladen)")
    yield


app = FastAPI(
    title="AdminHelper CA Issuer",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
    lifespan=lifespan,
)


def get_issuer(request: Request) -> Issuer:
    return request.app.state.issuer


class EnrollRequest(BaseModel):
    token: str
    csr: str  # PEM
    # Fingerprint (SHA-256 over DER, hex) of the certificate this device held before;
    # the issuer revokes its line when it belongs to the same subject and scope.
    replaces: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RenewRequest(BaseModel):
    csr: str  # PEM
    # Base64 of an ECDSA signature by the key of the presented certificate over
    # issuer.RENEW_PROOF_PREFIX + the CSR's DER (R-1812). Optional in the schema, so a
    # client without it gets the issuer's 403 like any refused renewal (R-1843).
    proof: str | None = Field(default=None, max_length=128)


class TrustGeneration(BaseModel):
    generation: str = Field(pattern=r"^[0-9a-f]{64}$")  # pki.trust_generation


def _presented_cert(request: Request) -> bytes:
    """The client cert the gateway verified, as PEM, or a 401."""
    # The gateway terminates mTLS and forwards the verified client cert. We act
    # only on a SUCCESS verdict + the escaped PEM (ADR 0001 §3.2 / A0 spike), and
    # only when the request comes straight from the gateway: from any other peer it
    # counts as one without a cert.
    peer = request.client.host if request.client else None
    from_gateway = gateway_peer.GATEWAY.is_gateway(peer)
    if not from_gateway and (
        config.HEADER_VERIFY in request.headers or config.HEADER_CERT in request.headers
    ):
        gateway_peer.log_ignored(peer, request.method, request.url.path)
    if not from_gateway or request.headers.get(config.HEADER_VERIFY, "").upper() != "SUCCESS":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Kein verifiziertes Client-Cert"
        )
    escaped = request.headers.get(config.HEADER_CERT, "")
    if not escaped:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Client-Cert-Header fehlt"
        )
    return urllib.parse.unquote(escaped).encode()


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/enroll")
def enroll(body: EnrollRequest, issuer: Issuer = Depends(get_issuer)):
    try:
        return issuer.enroll(body.token, body.csr.encode(), body.replaces)
    except IssuanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except IssuerUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@app.post("/renew")
def renew(body: RenewRequest, request: Request, issuer: Issuer = Depends(get_issuer)):
    cert_pem = _presented_cert(request)
    try:
        return issuer.renew(cert_pem, body.csr.encode(), body.proof)
    except IssuanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except IssuerUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


# Clients compare the answer with the hash of the `chain` they hold and renew on a
# difference, so a rotation reaches them within one check instead of at half their
# lifetime (R-1054).
@app.get("/trust", response_model=TrustGeneration)
def trust_generation(request: Request, issuer: Issuer = Depends(get_issuer)) -> TrustGeneration:
    cert_pem = _presented_cert(request)
    try:
        return TrustGeneration(generation=issuer.trust_generation(cert_pem))
    except IssuanceError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
