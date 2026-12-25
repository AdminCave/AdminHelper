# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import base64
import hashlib
import logging
import secrets
import uuid as _uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param
from jwt.exceptions import InvalidTokenError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ah_common.auth import key_matches
from app.core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    MONITOR_API_KEY,
    REFRESH_TOKEN_EXPIRE_DAYS,
    SECRET_KEY,
)
from app.core.database import get_db
from app.core.identity import require_cert_user
from app.core.middleware import resolve_client_ip
from app.core.request_context import Actor, bind_actor
from app.core.time import utcnow_naive
from app.modules.api_keys.models import ApiKey
from app.modules.users.models import TokenBlacklist, User

logger = logging.getLogger("adminhelper.auth")

bearer_scheme = HTTPBearer(auto_error=False)
# Declared, not read by hand, so the schema names the header as a security scheme
# (Swagger "Authorize", schemathesis ignored_auth). auto_error=False: a request
# without it is judged by its ?api_key= and its bearer alone.
api_key_scheme = APIKeyHeader(name="X-API-Key", scheme_name="ApiKey", auto_error=False)


def _prehash(password: str) -> bytes:
    """SHA-256 prehash so passwords > 72 bytes work (bcrypt limit)."""
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)  # 44 bytes, safely under the 72-byte limit


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(_prehash(plain), hashed.encode("utf-8"))


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_api_key() -> str:
    return secrets.token_urlsafe(32)


def token_claims(user: User) -> dict:
    """The identity claims of a user's tokens: `uid` names the account, `sub` its name for
    logs. A name can come back after its account was deleted; the id cannot."""
    return {"sub": user.username, "uid": user.id}


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "iat": now, "type": "access", "jti": str(_uuid.uuid4())})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    now = datetime.now(UTC)
    expire = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire, "iat": now, "type": "refresh", "jti": str(_uuid.uuid4())})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def _get_user_from_token(token: str, db: Session, expected_type: str = "access") -> User | None:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type", "access") != expected_type:
            return None
        # The account by its id: a token without one (issued before tokens carried it) does
        # not hold.
        uid = payload.get("uid")
        if not isinstance(uid, int) or isinstance(uid, bool):
            return None
        # Blacklist check: reject revoked tokens and those of an ended session
        ids = [i for i in (payload.get("jti"), payload.get("sid")) if i]
        if ids and db.query(TokenBlacklist).filter(TokenBlacklist.jti.in_(ids)).first():
            return None
    except InvalidTokenError:
        return None
    user = db.get(User, uid)
    if user is None:
        return None
    # Credential-invalidation watermark: reject tokens issued before the user was
    # created or before a password reset. A token without an `iat` (issued before
    # this claim existed) is also rejected once a watermark is set.
    if user.tokens_valid_after is not None:
        iat = payload.get("iat")
        if iat is None:
            return None
        # NOTE: sub-second watermark precision is intentional. JWT `iat` is integer
        # seconds, so a token issued in the same second as the watermark is treated
        # as "before" it. This is required for refresh-reuse containment
        # (auth_router.refresh): a replay kills the family by setting the watermark,
        # and the attacker's just-rotated tokens were issued in the same second —
        # flooring the watermark would let them survive. The only downside is a
        # sub-second forced-reauth window after a password reset, which is
        # unreachable in practice (admin reset and the user's re-login are seconds
        # apart). Do NOT floor this without re-checking refresh containment.
        watermark_ts = user.tokens_valid_after.replace(tzinfo=UTC).timestamp()
        if iat < watermark_ts:
            return None
    return user


def new_session_id() -> str:
    """The `sid` claim of a sign-in: every token refreshed from it carries it on."""
    return str(_uuid.uuid4())


def session_id(token: str) -> str | None:
    """The `sid` of a token the caller has just validated, None for one issued before
    tokens carried it."""
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"verify_exp": False})
    return payload.get("sid")


def end_session(token: str, db: Session) -> bool:
    """End the sign-in session a valid token belongs to: no token with its `sid` holds any
    more. A token without one is blacklisted alone. Returns True if this call ended it,
    False for an invalid token or a session that is already over."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except InvalidTokenError:
        return False
    sid = payload.get("sid")
    if not sid:
        return blacklist_token(token, db)
    # The row has to outlast every token of the session, also a pair that a concurrent
    # refresh issues right now.
    expires_at = utcnow_naive() + timedelta(
        days=REFRESH_TOKEN_EXPIRE_DAYS, minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    return _add_to_blacklist(sid, expires_at, db)


def blacklist_token(token: str, db: Session) -> bool:
    """Add a token to the blacklist (e.g. on refresh rotation).
    Returns True if newly added, False if already present or the token is
    invalid."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except InvalidTokenError:
        return False
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return False
    return _add_to_blacklist(jti, datetime.fromtimestamp(exp, tz=UTC).replace(tzinfo=None), db)


def _add_to_blacklist(jti: str, expires_at: datetime, db: Session) -> bool:
    db.add(TokenBlacklist(jti=jti, expires_at=expires_at))
    try:
        db.commit()
    except IntegrityError:
        # A parallel request with the same token (multi-tab /auth/refresh sharing the refresh
        # cookie, or a double-click logout) can pass a pre-check and then both insert the same jti
        # PK. Catch the conflict instead of pre-checking (which was TOCTOU): the token is
        # blacklisted either way, so this is a benign False, not a 500 (4.65).
        db.rollback()
        return False
    return True


def is_token_blacklisted(token: str, db: Session) -> bool:
    """Checks whether the token (by its jti) has already been revoked.
    Required for refresh-reuse detection: a blacklisted refresh token that is
    submitted again is a theft signal."""
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"verify_exp": False},
        )
    except InvalidTokenError:
        return False
    jti = payload.get("jti")
    if not jti:
        return False
    return db.query(TokenBlacklist).filter(TokenBlacklist.jti == jti).first() is not None


def user_id_from_token_unverified(token: str) -> int | None:
    """Decode a token's account id ignoring expiry and the validity watermark, None
    without one. Used for refresh-reuse containment, like username_from_token_unverified."""
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM], options={"verify_exp": False}
        )
    except InvalidTokenError:
        return None
    uid = payload.get("uid")
    return uid if isinstance(uid, int) and not isinstance(uid, bool) else None


def web_session_start(token: str, from_cookie: bool) -> int | None:
    """Sign-in time of the browser session a valid refresh token belongs to, None for a
    desktop, CLI or script token. A cookie token without the `web` claim was issued before
    R-0887; its own `iat` stands in for the sign-in."""
    # No second expiry check: the caller has just validated the token, and one that ran out
    # in between would raise here (500) instead of the caller's 401.
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"verify_exp": False})
    if payload.get("web") is True:
        return int(payload["auth_time"])
    return int(payload["iat"]) if from_cookie else None


def username_from_token_unverified(token: str) -> str | None:
    """Decode a token's subject ignoring expiry and the validity watermark.

    Used for refresh-reuse containment: when an already-revoked refresh token is
    replayed, we must identify the user (even if a watermark is already set) to
    kill the whole token family.
    """
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM], options={"verify_exp": False}
        )
    except InvalidTokenError:
        return None
    return payload.get("sub")


def cleanup_expired_blacklist(db: Session) -> int:
    """Remove expired entries from the blacklist."""
    # Rows written before F7 may hold a session-local time up to 12 h behind UTC;
    # the cutoff keeps that margin.
    cutoff = utcnow_naive() - timedelta(hours=12)
    count = db.query(TokenBlacklist).filter(TokenBlacklist.expires_at < cutoff).delete()
    db.commit()
    return count


def get_user_from_refresh_token(token: str, db: Session) -> User | None:
    return _get_user_from_token(token, db, expected_type="refresh")


def _get_api_key(db: Session, key: str, from_query: bool = False) -> ApiKey | None:
    # Header is the safe path. Our own logs mask the query-param fallback (documented for
    # sync URLs), but a URL also ends up in browser histories and the logs of proxies on the
    # way, so audit any key that arrives that way — naming it so the operator can rotate the
    # exposed one (3.87). Dropping the fallback would be safer but breaks a documented feature.
    hashed = hash_api_key(key)
    api_key = db.query(ApiKey).filter(ApiKey.hashed_key == hashed).first()
    if api_key and from_query:
        logger.warning(
            "API-Key '%s' kam als Query-Parameter (?api_key=) — Proxys, Browser-Verlauf und "
            "ältere Logs können ihn im Klartext enthalten. Bitte rotieren und den "
            "X-API-Key-Header nutzen.",
            api_key.name,
        )
    return api_key


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    user = None

    if credentials:
        user = _get_user_from_token(credentials.credentials, db)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nicht authentifiziert",
            headers={"WWW-Authenticate": "Bearer"},
        )
    require_cert_user(request, user.username, db)
    bind_actor(request, Actor("user", str(user.id), user.username, resolve_client_ip(request)))
    return user


def get_current_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin-Rechte erforderlich"
        )
    return current_user


class ApiKeyOrUser:
    """Dependency: accepts a JWT bearer OR an API key. Returns (user_or_none, apikey_or_none).

    Authorization is intentionally per-auth-method:

    - **API-key path** is gated by ``require_write`` (a ``read_write`` key is
      required) plus any endpoint-specific scope check (e.g. the ``server_id``
      check on frp/provision). API keys have **no admin concept**, so
      ``require_admin`` does NOT apply to them.
    - **JWT/user path** is gated by ``require_admin`` (``is_admin``).

    Net effect for e.g. connection writes (``require_write=True,
    require_admin=True``): *write = a read_write API key OR an admin user*. A
    ``read_write`` key writing connections is **by design** (docs: read_write =
    read and write) and is pinned by ``tests/test_connections_authz.py`` — do
    NOT "fix" this into rejecting API keys. For genuinely admin-only endpoints
    that must reject API keys, depend on ``get_current_admin`` directly instead.
    """

    def __init__(self, require_write: bool = False, require_admin: bool = False):
        self.require_write = require_write
        self.require_admin = require_admin

    def __call__(
        self,
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
        header_key: str | None = Depends(api_key_scheme),
        db: Session = Depends(get_db),
    ):
        # Every credential the request presents has to hold, so all of them are checked
        # before anything is decided (R-0054): a valid key must not carry a broken bearer
        # through, nor a valid bearer an unknown key. Presented is a non-empty X-API-Key or
        # ?api_key=, and any Authorization header but Basic (a proxy's, or user:pass@ from a
        # sync URL — infrastructure, ignored): it has to be a valid bearer, so a foreign
        # scheme, junk or an empty value is a 401. The header is trimmed and parsed here
        # rather than taken from `credentials` (which declares HTTPBearer in the schema), so
        # "  Bearer x" is checked as the bearer it is. No client sends two.
        authorization = request.headers.get("Authorization")
        scheme, token = get_authorization_scheme_param((authorization or "").strip())
        authorization_sent = authorization is not None and scheme.lower() != "basic"
        query_key = request.query_params.get("api_key")
        header_api_key = _get_api_key(db, header_key) if header_key else None
        query_api_key = _get_api_key(db, query_key, from_query=True) if query_key else None
        user = _get_user_from_token(token, db) if scheme.lower() == "bearer" and token else None
        rejected = (
            (header_key and header_api_key is None)
            or (query_key and query_api_key is None)
            or (authorization_sent and user is None)
        )

        if not rejected:
            # Both valid: the key decides, as it did when it was checked first.
            api_key = header_api_key or query_api_key
            if api_key:
                if self.require_write and api_key.permission != "read_write":
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN, detail="Schreibzugriff erforderlich"
                    )
                bind_actor(
                    request,
                    Actor("api_key", str(api_key.id), api_key.name, resolve_client_ip(request)),
                )
                return None, api_key
            if user:
                require_cert_user(request, user.username, db)
                if self.require_admin and not user.is_admin:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN, detail="Admin-Rechte erforderlich"
                    )
                bind_actor(
                    request, Actor("user", str(user.id), user.username, resolve_client_ip(request))
                )
                return user, None

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nicht authentifiziert",
            headers={"WWW-Authenticate": "Bearer"},
        )


# A security scheme rather than a plain header parameter, so the schema says what the
# header is. Its own scheme_name: two APIKeyHeader schemes would both be "APIKeyHeader".
_internal_key_scheme = APIKeyHeader(
    name="X-Internal-Key", scheme_name="InternalKey", auto_error=False
)


def require_internal_key(x_internal_key: str | None = Depends(_internal_key_scheme)) -> None:
    """Gate for service-to-service ingress. Fail-closed: a missing/blank shared
    secret rejects everything (constant-time compare, ah_common.auth.key_matches)."""
    if not key_matches(x_internal_key, MONITOR_API_KEY):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ungültiger Internal-Key")
