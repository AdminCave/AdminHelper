# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import asyncio
import hashlib
import logging
import secrets
import time
from datetime import timedelta
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import config, identity
from app.core.auth import (
    blacklist_token,
    create_access_token,
    create_refresh_token,
    end_session,
    get_current_user,
    get_user_from_refresh_token,
    hash_api_key,
    hash_password,
    is_token_blacklisted,
    new_session_id,
    session_id,
    token_claims,
    user_id_from_token_unverified,
    username_from_token_unverified,
    verify_password,
    web_session_start,
)
from app.core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    BOOTSTRAP_SETUP_FILE,
    BOOTSTRAP_TOKEN_FILE,
    REFRESH_TOKEN_EXPIRE_DAYS,
)
from app.core.database import get_db
from app.core.identity import require_cert_if_enforced, require_cert_user
from app.core.middleware import resolve_client_ip
from app.core.rate_limit import get_backend as get_rate_limit_backend
from app.core.request_context import Actor
from app.core.time import utcnow_naive
from app.modules.audit import service as audit
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.modules.users.schemas import (
    BootstrapRequest,
    LoginRequest,
    LogoutOut,
    LogoutRequest,
    PasswordChange,
    RefreshRequest,
    TokenResponse,
    UserMe,
)

logger = logging.getLogger("adminhelper.auth_router")

bearer_scheme = HTTPBearer(auto_error=False)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Rate limiting: max 5 failed login attempts per IP within 60 seconds
_MAX_ATTEMPTS = 5
_WINDOW_SECONDS = 60

# A fixed valid bcrypt hash: on a login for a non-existent user we still run one
# verify_password against it, so a missing username costs the same ~bcrypt time as a
# wrong password — otherwise the short-circuit is a timing oracle for enumeration (3.94).
_DUMMY_HASH = hash_password("login-timing-equalizer")
# One key of its own; the two-key space of the identity locks (enrollment/models.py) does not
# overlap with it.
_BOOTSTRAP_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('adminhelper.bootstrap'))"


def _rate_limit_key(ip: str) -> str:
    return f"auth:fail:{ip}"


def _too_many_attempts() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Zu viele Login-Versuche. Bitte {_WINDOW_SECONDS} Sekunden warten.",
    )


def _check_rate_limit(ip: str) -> None:
    # Increment atomically and check the result. Reading the count here and incrementing only after
    # a failed verify let N parallel requests all see count=0, all pass, and all run bcrypt —
    # bypassing the limit and forcing bulk bcrypt work. INCR is the backend's race-free op, so every
    # attempt counts up front; a successful login takes its own off again (_refund_attempts, 4.141).
    count = get_rate_limit_backend().increment(_rate_limit_key(ip), _WINDOW_SECONDS)
    if count > _MAX_ATTEMPTS:
        raise _too_many_attempts()


def _reset_rate_limit(ip: str) -> None:
    get_rate_limit_backend().reset(_rate_limit_key(ip))


# Per user name (R-0902). Name and address together get the limit of the IP, but only a sign-in or
# a password change of that name resets it. The name over all addresses it did not sign in from
# lately first delays, then refuses. Such a refusal is one anyone can cause, so an address the name
# signed in from never meets it: the account stays usable from there.
_NAME_FREE_ATTEMPTS = 5
_NAME_MAX_ATTEMPTS = 10
_NAME_DELAY_STEP = 1.5  # up to 7.5 s, below the web client's timeout of 15 s
_KNOWN_ADDRESS_SECONDS = 30 * 24 * 60 * 60


def _name_key(kind: str, username: str, ip: str | None = None) -> str:
    # Hashed: the backend logs its keys, and a login name may hold any character.
    digest = hashlib.sha256(username.encode("utf-8", "surrogatepass")).hexdigest()
    key = f"auth:{kind}:{digest}"
    return key if ip is None else f"{key}:{ip}"


def _count_name(username: str, ip: str) -> float:
    """Counts an attempt for the name and returns the seconds its answer has to wait."""
    backend = get_rate_limit_backend()
    if backend.increment(_name_key("name", username, ip), _WINDOW_SECONDS) > _MAX_ATTEMPTS:
        raise _too_many_attempts()
    if backend.get_count(_name_key("known", username, ip)):
        return 0
    count = backend.increment(_name_key("name", username), _WINDOW_SECONDS)
    if count > _NAME_MAX_ATTEMPTS:
        raise _too_many_attempts()
    return max(count - _NAME_FREE_ATTEMPTS, 0) * _NAME_DELAY_STEP


def _refund_attempts(username: str, ip: str) -> None:
    # Only what this name counted: taking the counter of the address to zero would let anyone with
    # an account of their own guess the passwords of others without end (R-2661).
    get_rate_limit_backend().refund(_rate_limit_key(ip), _name_key("name", username, ip))


def _name_signed_in(username: str, ip: str) -> None:
    # The count over all addresses stays: a sign-in must not hand a guesser new free attempts.
    _refund_attempts(username, ip)
    backend = get_rate_limit_backend()
    # increment() sets the expiry only on a new key: without the reset the 30 days would run from
    # the first sign-in, not the last.
    known = _name_key("known", username, ip)
    backend.reset(known)
    backend.increment(known, _KNOWN_ADDRESS_SECONDS)


# ── Refresh-token cookie ──────────────────────────────────────────────
# Browser clients keep the long-lived refresh token in an HttpOnly cookie so
# JavaScript (and thus an XSS) cannot read it; it is scoped to /api/auth and
# SameSite=Strict so it is never sent cross-site (the only CSRF protection
# needed, since /refresh + /logout are the only cookie-reading endpoints and
# the access token stays a Bearer header). Non-browser clients (desktop, CLI)
# ignore the cookie and keep using the request body — both paths are accepted.
# A browser request (Sec-Fetch-Site present) gets the refresh token only as the
# cookie: its JSON field is "" (_token_response).
REFRESH_COOKIE_NAME = "refresh_token"
_REFRESH_COOKIE_PATH = "/api/auth"
_REFRESH_COOKIE_MAX_AGE = REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60


def _set_refresh_cookie(request: Request, response: Response, token: str) -> None:
    # Secure follows the request scheme: True on real https, False on http://localhost
    # dev / the test client, where the browser would otherwise drop the cookie. Behind
    # the gateway the server speaks plain HTTP, so there the gateway's forwarded scheme
    # counts, and only from the gateway itself (the peer check warns for any other peer,
    # hence only when the header is there). HttpOnly + SameSite hold either way.
    secure = request.url.scheme == "https" or (
        request.headers.get("x-forwarded-proto") == "https" and identity.from_gateway(request)
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=_REFRESH_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="strict",
        path=_REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path=_REFRESH_COOKIE_PATH)


def _token_response(
    request: Request, response: Response, access: str, refresh: str
) -> TokenResponse:
    _set_refresh_cookie(request, response, refresh)
    # Only a browser sends Sec-Fetch-Site (Fetch Metadata; a forbidden header, page
    # scripts can neither set nor drop it). Node fetch sends Sec-Fetch-Mode but not
    # Sec-Fetch-Site; desktop (reqwest), CLI and scripts send neither. The field stays
    # a required string, "" for a browser: omitting it or making it nullable would
    # break the response schema.
    body_refresh = "" if _is_browser(request) else refresh
    return TokenResponse(access_token=access, refresh_token=body_refresh)


def _is_browser(request: Request) -> bool:
    return "sec-fetch-site" in request.headers


def _token_pair(user: User, web_start: int | None, sid: str | None = None) -> tuple[str, str]:
    """Access and refresh token of the session `sid`, a new one without it; a browser session
    (`web_start` = its sign-in) carries its start in the refresh token and gets no access
    token that outlives it (R-0887)."""
    claims = {**token_claims(user), "sid": sid or new_session_id()}
    if web_start is None:
        return create_access_token(claims), create_refresh_token(claims)
    lifetime = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    if config.WEB_SESSION_MAX_HOURS:
        left = web_start + config.WEB_SESSION_MAX_HOURS * 3600 - time.time()
        # Compared in seconds first: timedelta overflows on a huge WEB_SESSION_MAX_HOURS.
        if left < lifetime.total_seconds():
            lifetime = timedelta(seconds=left)
    return (
        create_access_token(claims, expires_delta=lifetime),
        create_refresh_token({**claims, "web": True, "auth_time": web_start}),
    )


def _web_session_over(web_start: int | None) -> bool:
    return (
        web_start is not None
        and config.WEB_SESSION_MAX_HOURS > 0
        and time.time() >= web_start + config.WEB_SESSION_MAX_HOURS * 3600
    )


def _resolve_refresh_token(request: Request, body_token: str | None) -> str | None:
    """Refresh token from the request body (non-browser clients) or, failing
    that, the HttpOnly cookie (browser)."""
    return body_token or request.cookies.get(REFRESH_COOKIE_NAME)


def _refuse_reused_refresh(token: str, request: Request, db: Session) -> NoReturn:
    logger.warning(
        "Refresh-Token-Reuse erkannt von IP=%s — moeglicher Token-Diebstahl",
        resolve_client_ip(request),
    )
    # Containment: a replayed (already-rotated) refresh token is a theft
    # signal. Kill the WHOLE token family for this user via the validity
    # watermark — otherwise the attacker's already-rotated chain (which they
    # obtained by refreshing first) stays valid indefinitely; only the single
    # replayed token would be blocked.
    # By the account id: a name may belong to a newer account than the token's.
    reused_id = user_id_from_token_unverified(token)
    if reused_id is not None:
        reused_user = db.get(User, reused_id)
        if reused_user is not None:
            reused_user.tokens_valid_after = utcnow_naive()
            db.commit()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Ungültiger oder abgelaufener Refresh-Token",
    )


def _login_gate(
    data: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> tuple[LoginRequest, float]:
    """Everything that can refuse a sign-in before the password; returns the seconds to wait.

    The only place that declares the body: declared again in the route, FastAPI would validate
    it twice and list every error of a 422 twice."""
    ip = resolve_client_ip(request)
    _check_rate_limit(ip)

    # The certificate has to belong to the user who signs in (R-0223). Checked before
    # the password, so the answer says nothing about it.
    try:
        require_cert_if_enforced(request)
        require_cert_user(request, data.username, db)
    except HTTPException:
        audit.record(
            db,
            "auth.login_failed",
            status="failure",
            actor=Actor("anonymous", None, data.username, ip),
            object_type="user",
            object_label=data.username,
        )
        raise

    # After the certificate check, so a certificate counts only for its own name, and before the
    # look at the user, so an unknown name waits like a known one
    # (from an address that is unknown to it).
    delay = _count_name(data.username, ip)
    if delay:
        # The certificate check read the database: hand the connection back before the wait.
        db.rollback()
    return data, delay


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def _login_wait(
    gate: tuple[LoginRequest, float] = Depends(_login_gate),
) -> LoginRequest:
    # Async, unlike the gate and the route: a wait there would hold a thread of the pool.
    data, delay = gate
    if delay:
        await _pause(delay)
    return data


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    response: Response,
    data: LoginRequest = Depends(_login_wait),
    db: Session = Depends(get_db),
):
    ip = resolve_client_ip(request)
    user = db.query(User).filter(User.username == data.username).first()
    # Always run one bcrypt verify — against a dummy hash when the user is missing — so
    # the response time doesn't reveal whether the username exists (3.94).
    if user:
        password_ok = verify_password(data.password, user.hashed_password)
    else:
        verify_password(data.password, _DUMMY_HASH)
        password_ok = False
    if not password_ok:
        audit.record(
            db,
            "auth.login_failed",
            status="failure",
            actor=Actor("anonymous", None, data.username, ip),
            object_type="user",
            object_label=data.username,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ungültige Zugangsdaten",
        )

    _name_signed_in(data.username, ip)
    audit.record(
        db,
        "auth.login",
        actor=Actor("user", str(user.id), user.username, ip),
        object_type="user",
        object_id=user.id,
        object_label=user.username,
    )
    access, refresh = _token_pair(user, int(time.time()) if _is_browser(request) else None)
    return _token_response(request, response, access, refresh)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request,
    response: Response,
    data: RefreshRequest | None = None,
    db: Session = Depends(get_db),
):
    body_token = data.refresh_token if data else None
    token = _resolve_refresh_token(request, body_token)
    # Before any look at the token, so a refused refresh neither uses it up nor counts as reuse.
    try:
        require_cert_if_enforced(request)
    except HTTPException:
        # Counted and audited like a refused login, in the login's counter: over the
        # limit the answer is 429 and no audit row is written.
        ip = resolve_client_ip(request)
        _check_rate_limit(ip)
        # The name is the token's claim, unverified.
        label = username_from_token_unverified(token) if token else None
        audit.record(
            db,
            "auth.refresh_failed",
            status="failure",
            actor=Actor("anonymous", None, label, ip),
            object_type="user",
            object_label=label,
        )
        raise
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ungültiger oder abgelaufener Refresh-Token",
        )

    # Reuse detection: an already-revoked refresh token that is submitted
    # again is a theft signal. It differs from "expired/invalid" by the
    # explicitly set blacklist entry.
    if is_token_blacklisted(token, db):
        _refuse_reused_refresh(token, request, db)

    user = get_user_from_refresh_token(token, db)
    if not user:
        # A concurrent call with the same token may have committed its blacklist row
        # since the check above; then this lookup failed on that row, which is reuse.
        if is_token_blacklisted(token, db):
            _refuse_reused_refresh(token, request, db)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ungültiger oder abgelaufener Refresh-Token",
        )
    # Before the rotation, so a refused refresh does not use up the token.
    require_cert_user(request, user.username, db)

    # An ended browser session is no theft signal: no rotation, no watermark, and the
    # stale cookie goes.
    web_start = web_session_start(token, from_cookie=not body_token)
    if _web_session_over(web_start):
        cleared = Response()
        _clear_refresh_cookie(cleared)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ungültiger oder abgelaufener Refresh-Token",
            headers={"set-cookie": cleared.headers["set-cookie"]},
        )

    # Issued before the blacklist commit: their `iat` then precedes the watermark a
    # concurrent call with the same token sets once it fails after that commit, so a
    # reuse kills this pair too. Issued after it, a delayed call could stamp a later
    # second and outlive the watermark (`iat` has whole seconds, core/auth.py).
    access, refresh = _token_pair(user, web_start, session_id(token))

    # Rotation: only the call that blacklists the old refresh token gets the new
    # pair. False means the jti was already there (a concurrent call with the same
    # token won) or the token carries no jti/exp; either way it is reuse, and the
    # pair above is discarded.
    if not blacklist_token(token, db):
        _refuse_reused_refresh(token, request, db)

    return _token_response(request, response, access, refresh)


# The route works without a bearer (the refresh token from body or cookie names the
# session to end, and the cookie is cleared), so the schema declares the auth optional.
# FastAPI deep-merges openapi_extra and appends lists, which turns the derived
# [{HTTPBearer}] into [{HTTPBearer}, {}] — `{}` being OpenAPI's "no auth" alternative
# (R-0054).
@router.post("/logout", response_model=LogoutOut, openapi_extra={"security": [{}]})
def logout(
    request: Request,
    response: Response,
    data: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    """End the session of the bearer token, if one is sent, and of the refresh token from
    body or cookie, with every token issued in it; clear the refresh cookie."""
    # Audited only when this call ended a session: a logout without a token, with an
    # invalid or expired one, or a repeat of an earlier logout ends none.
    # Both tokens are looked at unconditionally — no short circuit between them.
    uname = None
    revoked = False
    if credentials:
        revoked = end_session(credentials.credentials, db)
        uname = username_from_token_unverified(credentials.credentials)
    refresh = _resolve_refresh_token(request, data.refresh_token if data else None)
    if refresh:
        refresh_revoked = end_session(refresh, db)
        revoked = revoked or refresh_revoked
        if refresh_revoked and not uname:
            uname = username_from_token_unverified(refresh)
    _clear_refresh_cookie(response)
    if revoked:
        audit.record(
            db,
            "auth.logout",
            actor=Actor("user", None, uname, resolve_client_ip(request)),
            object_type="user",
            object_label=uname,
        )
    return {"detail": "Abgemeldet"}


@router.get("/me", response_model=UserMe)
def me(current_user: User = Depends(get_current_user)):
    return UserMe(
        id=current_user.id,
        username=current_user.username,
        is_admin=current_user.is_admin,
        idle_timeout_minutes=config.WEB_IDLE_TIMEOUT_MINUTES,
        version=config.APP_VERSION,
    )


@router.post("/password", status_code=204)
def change_password(
    data: PasswordChange,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Changes the signed-in user's own password and ends every session of the account."""
    ip = resolve_client_ip(request)
    # Counted like a login attempt: a stolen session must not guess the current password.
    _check_rate_limit(ip)
    # Only counted, for the refund below: the limit of the address is enough here.
    get_rate_limit_backend().increment(
        _name_key("name", current_user.username, ip), _WINDOW_SECONDS
    )
    actor = Actor("user", str(current_user.id), current_user.username, ip)
    if not verify_password(data.current_password, current_user.hashed_password):
        audit.record(
            db,
            "user.password_changed",
            status="failure",
            actor=actor,
            object_type="user",
            object_id=current_user.id,
            object_label=current_user.username,
        )
        # 400, not 401: the clients take a 401 for an expired token and renew or sign out.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Aktuelles Passwort falsch"
        )
    _refund_attempts(current_user.username, ip)
    current_user.hashed_password = hash_password(data.new_password)
    # Like an admin's reset (users/router.py): every token issued so far stops authenticating.
    current_user.tokens_valid_after = utcnow_naive()
    db.commit()
    audit.record(
        db,
        "user.password_changed",
        actor=actor,
        object_type="user",
        object_id=current_user.id,
        object_label=current_user.username,
    )


@router.post("/bootstrap", response_model=TokenResponse, status_code=201)
def bootstrap(
    data: BootstrapRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Creates the first admin user using the setup token.

    Active only if ADMIN_PASSWORD was empty/'admin' on first start —
    the server then wrote a token to DATA_DIR/.bootstrap_token (hash) and
    showed it in the WARNING log. As soon as a user exists, the endpoint is
    permanently dead (409).
    """
    ip = resolve_client_ip(request)
    _check_rate_limit(ip)
    # Before the lock and the token, so the answer says nothing about the server's state.
    require_cert_if_enforced(request)

    # Several workers serve this route: without the lock two calls with the token can both
    # see "no user" and both create an admin. Held until the commit below.
    db.execute(text(_BOOTSTRAP_LOCK_SQL))
    if db.query(User).count() > 0:
        # Server is already initialized – bootstrap is no longer possible. A documented
        # answer of its own (409, unlike 401 for no active token): it only says that setup
        # is done.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Server ist bereits initialisiert",
        )

    if not BOOTSTRAP_TOKEN_FILE.exists():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kein Bootstrap-Token aktiv",
        )

    expected = BOOTSTRAP_TOKEN_FILE.read_text().strip()
    # Constant-time compare like the /events internal key (3.95).
    if not secrets.compare_digest(hash_api_key(data.token), expected):
        logger.warning("Bootstrap-Versuch mit ungueltigem Token von IP=%s", ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ungueltiger Bootstrap-Token",
        )
    require_cert_user(request, data.username, db)

    try:
        user = users_service.create_user(
            db,
            username=data.username,
            password=data.password,
            is_admin=True,
            actor=lambda new: Actor("user", str(new.id), new.username, ip),
            audit_action="auth.bootstrap",
        )
    except users_service.UsernameTaken:
        # The lock keeps two bootstraps apart, not a CLI create-admin at the same moment.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Server ist bereits initialisiert",
        ) from None

    # Consume the token — even if deleting the file fails, the 'count() > 0'
    # check above remains the effective protection.
    for f in (BOOTSTRAP_TOKEN_FILE, BOOTSTRAP_SETUP_FILE):
        try:
            f.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("bootstrap file %s not removed (%s)", f, type(exc).__name__)

    _reset_rate_limit(ip)
    logger.info("Bootstrap erfolgreich: Admin '%s' angelegt von IP=%s", user.username, ip)

    access, refresh = _token_pair(user, int(time.time()) if _is_browser(request) else None)
    return _token_response(request, response, access, refresh)
