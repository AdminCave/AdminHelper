# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
import math
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ah_common.pagination import paginate
from app.core import config
from app.core.auth import generate_api_key, get_current_admin, hash_api_key
from app.core.bounds import MAX_DEPTH, Offset, find_unstorable
from app.core.database import get_db
from app.core.request_context import actor_from_request
from app.core.time import iso_utc
from app.modules.audit import service as audit
from app.modules.hooks.models import Hook

# Scheduled-hook jobs are owned by the dedicated scheduler process; the web
# workers only persist hook rows to the DB and let the periodic reconcile pick
# them up. Its trigger parser is still needed here for interval validation.
from app.modules.hooks.scheduler import _parse_trigger
from app.modules.hooks.schemas import (
    VALID_EVENTS,
    VALID_INTERVALS,
    HookCreate,
    HookCreatedResponse,
    HookDetailResponse,
    HookResponse,
    HookTokenOut,
    HookUpdate,
)
from app.modules.hooks.script_runner import failed_run_error, run_hook_script

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/hooks", tags=["hooks"])
# Public webhook ingest (token-authenticated, no access scope). Split from the
# admin router so main.py can scope-guard the human admin CRUD (get_current_admin
# alone is not scope separation) while leaving only this ingest route open.
trigger_router = APIRouter(prefix="/api/hooks", tags=["hooks"])

# Rate limiting for webhook triggers: max 20 calls per IP in 60 seconds.
# Uses the central rate_limit backend (in-memory eviction / Redis TTL) — the
# previous hand-rolled per-IP dict grew unbounded under spoofed X-Forwarded-For
# (TRUST_PROXY_HEADERS), a memory-DoS vector.
_TRIGGER_MAX = 20
_TRIGGER_WINDOW = 60


def _check_trigger_rate_limit(request: Request) -> None:
    from app.core.middleware import resolve_client_ip
    from app.core.rate_limit import get_backend

    ip = resolve_client_ip(request)
    count = get_backend().increment(f"hook_trigger:{ip}", _TRIGGER_WINDOW)
    if count > _TRIGGER_MAX:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Zu viele Anfragen. Bitte {_TRIGGER_WINDOW} Sekunden warten.",
        )


def _to_dict(hook: Hook) -> dict:
    """Convert the ORM object into a plain dict for the response."""
    return {
        "id": hook.id,
        "name": hook.name,
        "description": hook.description,
        "hook_type": hook.hook_type,
        "enabled": hook.enabled,
        "created_at": hook.created_at,
        "script": hook.script,
        "event_triggers": json.loads(hook.event_triggers) if hook.event_triggers else None,
        "schedule_interval": hook.schedule_interval,
        "last_run": hook.last_run,
        "next_run": hook.next_run,
    }


def _invalid(field: str, msg: str, value: object) -> RequestValidationError:
    """A 422 in the format the OpenAPI promises (HTTPValidationError, R-0207): FastAPI's
    own handler renders it as {"detail": [{"loc", "msg", "type", "input"}]}."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", field), "msg": msg, "input": value}]
    )


def _validate_schedule_interval(interval: str) -> None:
    """Rejects an interval the scheduler cannot read, with the scheduler's own parser:
    five fields are not yet a cron expression ("a b c d e"), and the scheduler
    process's reconcile would skip such a hook on every run (R-0235). Shared by
    create and update."""
    try:
        _parse_trigger(interval)
    except ValueError:
        raise _invalid(
            "schedule_interval",
            f"Ungültiges Intervall. Erlaubt: {', '.join(VALID_INTERVALS)} oder Cron (5 Felder)",
            interval,
        ) from None


def _validate_create(data: HookCreate) -> None:
    if data.hook_type == "webhook":
        pass  # token is generated server-side
    elif data.hook_type == "event":
        if not data.event_triggers:
            raise _invalid(
                "event_triggers", "event_triggers erforderlich für Event-Hooks", data.event_triggers
            )
        for evt in data.event_triggers:
            if evt not in VALID_EVENTS:
                raise _invalid(
                    "event_triggers", f"Unbekanntes Event: {evt!r}. Erlaubt: {VALID_EVENTS}", evt
                )
    elif data.hook_type == "schedule":
        if not data.schedule_interval:
            raise _invalid(
                "schedule_interval",
                "schedule_interval erforderlich für Scheduled Hooks",
                data.schedule_interval,
            )
        _validate_schedule_interval(data.schedule_interval)


@router.get("", response_model=list[HookResponse])
def list_hooks(
    response: Response,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
):
    # created_at is the transaction timestamp -> identical for rows created
    # together; id breaks the tie so pages stay stable.
    query = db.query(Hook).order_by(Hook.created_at, Hook.id)
    hooks = paginate(query, response, limit, offset).all()
    return [_to_dict(h) for h in hooks]


@router.post("", response_model=HookCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_hook(
    data: HookCreate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    _validate_create(data)

    raw_token = None
    hashed_token = None
    if data.hook_type == "webhook":
        raw_token = generate_api_key()
        hashed_token = hash_api_key(raw_token)

    hook = Hook(
        id=str(uuid.uuid4()),
        name=data.name,
        description=data.description,
        hook_type=data.hook_type,
        script=data.script,
        enabled=True,
        hashed_token=hashed_token,
        event_triggers=json.dumps(data.event_triggers) if data.event_triggers else None,
        schedule_interval=data.schedule_interval,
    )
    db.add(hook)
    db.commit()
    db.refresh(hook)
    audit.record(
        db,
        "hook.created",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook.id,
        object_label=hook.name,
        detail=f"type={hook.hook_type}",
    )

    # next_run is filled in by the scheduler process's reconcile (within seconds);
    # no direct add_job here — the web worker has no running scheduler.
    result = _to_dict(hook)
    result["token"] = raw_token
    if raw_token:
        result["trigger_port"] = config.ENROLL_PORT
    return result


# Only these request headers are exposed to the (privileged) webhook script context.
# Never pass client-controlled headers like Authorization/Cookie/X-Forwarded-* into the
# exec namespace: a naive hook doing http_post(url, headers=headers) to a payload-chosen
# URL would forward AdminHelper credentials to an attacker-picked target (3.36).
_SAFE_WEBHOOK_HEADERS = {"content-type", "user-agent", "x-hook-source"}


def _find_non_finite(payload) -> tuple | None:
    """Location of a NaN or an infinity in the payload, if any.

    Python's json reads NaN, Infinity and -Infinity although JSON has none of them, and the
    answer cannot carry them back (JSONResponse writes with allow_nan=False): a script that
    returned the payload made the answer a 500. Stack, not recursion, like find_unstorable."""
    stack: list[tuple[tuple, object]] = [((), payload)]
    while stack:
        loc, value = stack.pop()
        if isinstance(value, float) and not math.isfinite(value):
            return loc
        if isinstance(value, dict):
            stack.extend(((*loc, key), item) for key, item in value.items())
        elif isinstance(value, list):
            stack.extend(((*loc, i), item) for i, item in enumerate(value))
    return None


async def _do_trigger(token: str, request: Request, db: Session):
    # This helper must stay async (request.json(), run_in_threadpool), so the
    # sync pieces — Redis rate-limit increment and the DB lookup — must not run
    # on the event loop directly (single-worker backend, see comment below).
    await run_in_threadpool(_check_trigger_rate_limit, request)
    hashed = hash_api_key(token)
    hook = await run_in_threadpool(
        lambda: (
            db.query(Hook).filter(Hook.hashed_token == hashed, Hook.hook_type == "webhook").first()
        )
    )
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")
    if not hook.enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hook ist deaktiviert")
    script = hook.script
    hook_name = hook.name
    # The lookup opened a transaction that would hold its pool connection for the whole run
    # (up to the hook timeout, one per concurrent webhook); rollback ends it and hands the
    # connection back. Nothing below reads the database.
    await run_in_threadpool(db.rollback)

    try:
        payload = await request.json()
    except RecursionError:
        # The parser itself gave up on the nesting: the same refusal as a body past
        # MAX_DEPTH, not "no JSON" (which would run the script on an empty payload).
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body",),
                    "msg": f"Value error, must not nest deeper than {MAX_DEPTH} levels",
                }
            ]
        ) from None
    except Exception:
        payload = {}
    # The payload has no schema, so RequestModel's rule is applied here by hand: a NUL
    # byte or a lone surrogate (JSON spells them \u0000 and \ud800) would reach the
    # script, and the response or the database fails once the script returns or stores it.
    if found := find_unstorable(payload):
        loc, value, reason = found
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", *loc),
                    "msg": f"Value error, {reason}",
                    "input": value,
                }
            ]
        )
    if (loc := _find_non_finite(payload)) is not None:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", *loc),
                    "msg": "Value error, must be a finite number",
                }
            ]
        )

    try:
        # Offload the blocking subprocess off the event loop — otherwise a single
        # slow hook (e.g. slow http_get) freezes the entire single-worker backend
        # (login, all APIs, health check) for up to the hook timeout.
        result = await run_in_threadpool(
            run_hook_script,
            script=script,
            hook_type="webhook",
            public=True,
            context={
                "payload": payload,
                "headers": {
                    k: v for k, v in request.headers.items() if k.lower() in _SAFE_WEBHOOK_HEADERS
                },
                "params": dict(request.query_params),
            },
        )
    except Exception:
        # The caller is not signed in: the exception's text can carry server paths or
        # connection details and stays in the log.
        logger.exception("Webhook run raised")
        return {
            "success": False,
            "error": "Script konnte nicht ausgeführt werden",
            "result": {},
            "logs": [],
        }

    if (error := failed_run_error(result)) is not None:
        logger.warning("Webhook hook %r failed: %s", hook_name, error)
    return result


@trigger_router.post(
    "/trigger",
    responses={
        401: {"description": "X-Hook-Token header missing"},
        403: {"description": "Hook is disabled"},
        404: {"description": "No webhook hook with this token"},
        429: {"description": "Rate limit exceeded for this client IP"},
    },
)
async def trigger_webhook_header(request: Request, db: Session = Depends(get_db)):
    # Token via X-Hook-Token header instead of the URL path: a token in the path leaks
    # into nginx/proxy access logs, browser history and referrers. Both variants work;
    # the UI now prefers this one (3.101).
    token = request.headers.get("X-Hook-Token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="X-Hook-Token-Header fehlt"
        )
    return await _do_trigger(token, request, db)


# Mounted BEFORE the admin router in main.py so /trigger/{token} wins over the
# admin /{hook_id}/... routes (e.g. /trigger/run vs /{hook_id}/run).
@trigger_router.post(
    "/trigger/{token}",
    responses={
        403: {"description": "Hook is disabled"},
        404: {"description": "No webhook hook with this token"},
        429: {"description": "Rate limit exceeded for this client IP"},
    },
)
async def trigger_webhook(token: str, request: Request, db: Session = Depends(get_db)):
    return await _do_trigger(token, request, db)


@router.get("/{hook_id}", response_model=HookDetailResponse)
def get_hook(hook_id: str, db: Session = Depends(get_db), _admin=Depends(get_current_admin)):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")
    return _to_dict(hook)


# Columns an update can change, in the order the audit detail names them.
_UPDATE_FIELDS = ("name", "description", "script", "event_triggers", "schedule_interval", "enabled")


@router.put("/{hook_id}", response_model=HookDetailResponse)
def update_hook(
    hook_id: str,
    data: HookUpdate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")
    before = {field: getattr(hook, field) for field in _UPDATE_FIELDS}

    if data.name is not None:
        hook.name = data.name
    # A sent null clears the description; only a missing field leaves it as it is.
    if "description" in data.model_fields_set:
        hook.description = data.description
    if data.script is not None:
        hook.script = data.script
    if data.event_triggers is not None:
        for evt in data.event_triggers:
            if evt not in VALID_EVENTS:
                raise _invalid("event_triggers", f"Unbekanntes Event: {evt!r}", evt)
        hook.event_triggers = json.dumps(data.event_triggers)
    if data.schedule_interval is not None:
        _validate_schedule_interval(data.schedule_interval)
        hook.schedule_interval = data.schedule_interval
    if data.enabled is not None:
        hook.enabled = data.enabled
        # As in toggle_hook: no stale time until the scheduler process's next reconcile.
        if hook.hook_type == "schedule" and not hook.enabled:
            hook.next_run = None

    # The scheduler process reconciles enable/disable/interval changes from the
    # DB; no direct add/remove_job here (and next_run is refreshed there too).
    db.commit()
    db.refresh(hook)
    # detail names the changed columns and carries no value but the new enabled flag.
    changed = [
        f"enabled={str(hook.enabled).lower()}" if field == "enabled" else field
        for field in _UPDATE_FIELDS
        if getattr(hook, field) != before[field]
    ]
    audit.record(
        db,
        "hook.updated",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook.id,
        object_label=hook.name,
        detail=", ".join(changed) or None,
    )
    return _to_dict(hook)


@router.delete("/{hook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_hook(
    hook_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")
    hook_name = hook.name
    # The scheduler process drops the job on its next reconcile (the hook row is
    # gone); no direct remove_job here.
    db.delete(hook)
    db.commit()
    audit.record(
        db,
        "hook.deleted",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook_id,
        object_label=hook_name,
    )


@router.post("/{hook_id}/toggle", response_model=HookResponse)
def toggle_hook(
    hook_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")

    hook.enabled = not hook.enabled
    # Clear next_run eagerly on disable so the UI doesn't show a stale time until
    # the scheduler process's next reconcile; on enable the reconcile sets it.
    if hook.hook_type == "schedule" and not hook.enabled:
        hook.next_run = None

    db.commit()
    db.refresh(hook)
    audit.record(
        db,
        "hook.updated",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook.id,
        object_label=hook.name,
        detail=f"enabled={str(hook.enabled).lower()}",
    )
    return _to_dict(hook)


@router.post("/{hook_id}/rotate", response_model=HookTokenOut)
def rotate_hook_token(
    hook_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")
    if hook.hook_type != "webhook":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Nur Webhook-Hooks haben Token"
        )
    raw_token = generate_api_key()
    hook.hashed_token = hash_api_key(raw_token)
    db.commit()
    audit.record(
        db,
        "hook.token_rotated",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook.id,
        object_label=hook.name,
    )
    return {"token": raw_token, "trigger_port": config.ENROLL_PORT}


@router.post("/{hook_id}/run")
def run_hook_manually(
    hook_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    hook = db.query(Hook).filter(Hook.id == hook_id).first()
    if not hook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hook nicht gefunden")

    now = iso_utc(datetime.now(UTC))
    context = {
        # Webhook
        "payload": {},
        "headers": {},
        "params": {},
        # Event
        "event_type": None,
        "event_data": {},
        # Schedule
        "triggered_at": now,
        "last_run": iso_utc(hook.last_run),
    }

    try:
        result = run_hook_script(script=hook.script, hook_type=hook.hook_type, context=context)
    except Exception as exc:
        result = {"success": False, "error": str(exc), "result": {}, "logs": []}

    # No detail: the error of a run is the script's own exception text or stderr.
    audit.record(
        db,
        "hook.run",
        actor=actor_from_request(request),
        object_type="hook",
        object_id=hook.id,
        object_label=hook.name,
        status="success" if result.get("success") is True else "failure",
    )
    return result
