# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from ah_common.pagination import paginate
from app.core.auth import get_current_admin, require_internal_key
from app.core.bounds import Offset
from app.core.database import get_db
from app.core.events import queue_event
from app.core.identity import SCOPE_AGENT
from app.core.monitoring_client import request as monitoring_request
from app.core.request_context import actor_from_request
from app.modules.audit import service as audit
from app.modules.enrollment.models import revoke_identity
from app.modules.frp.policy import sync_policy
from app.modules.servers.models import Server
from app.modules.servers.schemas import (
    FrpKeyRotateOut,
    InternalServerOut,
    ServerCreate,
    ServerNotes,
    ServerOut,
    ServerSummary,
    ServerUpdate,
    reject_windows_unsafe_server_name,
    stored_hostname,
)

logger = logging.getLogger("adminhelper.servers")


def _invalid_name(msg: str, value: object) -> RequestValidationError:
    """A 422 in the format the OpenAPI promises (HTTPValidationError, R-0207, R-1450):
    FastAPI's own handler renders it as {"detail": [{"loc", "msg", "type", "input"}]}."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", "name"), "msg": msg, "input": value}]
    )


_NOTES = TypeAdapter(ServerNotes)


def _check_changed_notes(notes: str | None, stored: str | None) -> None:
    """A changed note within the bound of a new server (R-1991); one sent back as stored passes."""
    if notes is None or notes == (stored or ""):
        return
    try:
        _NOTES.validate_python(notes)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**err, "loc": ("body", "notes")} for err in exc.errors(include_url=False)]
        ) from None


def _check_new_name(db: Session, name: str, server_id: str | None = None) -> None:
    """A new or changed name: a folder name on Windows (R-1056), and no other server's name,
    case aside (R-1210: every connection and tunnel shows it). Names stored twice before
    stay, an edit that keeps the name passes."""
    try:
        reject_windows_unsafe_server_name(name)
    except ValueError as e:
        raise _invalid_name(f"name {e}", name) from None
    taken = db.query(Server.id).filter(func.lower(Server.name) == func.lower(name))
    if server_id is not None:
        taken = taken.filter(Server.id != server_id)
    if taken.first() is not None:
        raise HTTPException(status_code=409, detail="name is already used by another server")


router = APIRouter(prefix="/api/servers", tags=["servers"])


# Single worker: notifies are best-effort nudges — serialize them instead of
# stacking threads when many CRUD calls land at once (T46).
_NOTIFY_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tag-sync-notify")


def _notify_monitoring_tag_sync(reason: str) -> None:
    """Best-effort nudge to the monitoring service after inventory changes so
    tag-based template assignments materialize promptly (its 15-minute
    scheduler safety net catches missed notifies). Must never fail the server
    operation — same contract as the cleanup call on delete. Fire-and-forget
    on a worker thread: the callee's reconciliation (inventory round-trip +
    apply commits) can take longer than any sane inline deadline, and server
    CRUD must not stall on it (T46)."""
    _NOTIFY_POOL.submit(_do_notify_tag_sync, reason)


def _do_notify_tag_sync(reason: str) -> None:
    try:
        resp = monitoring_request("POST", "/templates/tag-sync", timeout=30)
        if resp.status_code >= 300:
            logger.warning("Tag-sync notify (%s): HTTP %d", reason, resp.status_code)
    except Exception as exc:
        logger.warning("Tag-sync notify (%s) failed: %s", reason, exc)


# Service-to-service surface (X-Internal-Key, same gate as /api/internal/events).
# Registered WITHOUT the session-auth dependencies of the admin router.
internal_router = APIRouter(prefix="/api/internal", tags=["internal"])


@internal_router.get("/servers", response_model=list[InternalServerOut])
def list_servers_internal(
    db: Session = Depends(get_db),
    _internal: None = Depends(require_internal_key),
):
    """Inventory listing for the monitoring service's tag-sync: the server DB
    is the only source of tag membership. Deliberately minimal — id, hostname,
    name, tags; no connections, notes or pagination (fleet-sized, not user-facing)."""
    servers = db.query(Server).order_by(Server.id).all()
    return [
        {
            "id": s.id,
            "hostname": s.address,
            "name": s.name,
            "tags": json.loads(s.tags) if s.tags else [],
        }
        for s in servers
    ]


@router.get("", response_model=list[ServerOut], response_model_exclude_unset=True)
def list_servers(
    response: Response,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
):
    query = db.query(Server).order_by(Server.name, Server.id)
    servers = paginate(query, response, limit, offset).all()
    return [s.to_dict() for s in servers]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ServerOut,
    response_model_exclude_unset=True,
)
def create_server(
    data: ServerCreate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    _check_new_name(db, data.name)
    server = Server(
        id=str(uuid.uuid4()),
        name=data.name,
        hostname=stored_hostname(data.name, data.hostname),
        os_type=data.os_type,
        tags=json.dumps(data.tags) if data.tags else None,
        notes=data.notes or "",
    )
    db.add(server)
    db.flush()
    queue_event(
        db, "server.created", {"id": server.id, "name": server.name, "hostname": server.address}
    )
    db.commit()
    db.refresh(server)
    audit.record(
        db,
        "server.created",
        actor=actor_from_request(request),
        object_type="server",
        object_id=server.id,
        object_label=server.name,
    )
    _notify_monitoring_tag_sync("server.created")
    return server.to_dict()


# Declared before /{server_id}, else FastAPI reads "summary" as a server id. The user
# dialog only needs these three fields to assign servers; GET /api/servers loads every
# connection and tunnel of every server for them.
@router.get("/summary", response_model=list[ServerSummary])
def list_server_summaries(db: Session = Depends(get_db), _admin=Depends(get_current_admin)):
    rows = db.query(Server.id, Server.name, Server.hostname).order_by(Server.name, Server.id)
    return [ServerSummary(id=r.id, name=r.name, hostname=r.hostname or r.name) for r in rows]


@router.get("/{server_id}", response_model=ServerOut, response_model_exclude_unset=True)
def get_server(server_id: str, db: Session = Depends(get_db), _admin=Depends(get_current_admin)):
    server = db.query(Server).filter(Server.id == server_id).first()
    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server nicht gefunden")
    return server.to_dict()


@router.put("/{server_id}", response_model=ServerOut, response_model_exclude_unset=True)
def update_server(
    server_id: str,
    data: ServerUpdate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    server = db.query(Server).filter(Server.id == server_id).first()
    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server nicht gefunden")

    sent = data.model_fields_set
    if "name" in sent and data.name is None:
        raise _invalid_name("name must not be null", None)
    # Only a new name: one stored before the rule stays valid when an edit sends it back.
    if "name" in sent and data.name != server.name:
        _check_new_name(db, data.name, server.id)
    if "notes" in sent:
        _check_changed_notes(data.notes, server.notes)
    hostname = data.hostname if "hostname" in sent else server.hostname
    # An older client sends back the address it was shown: while the address followed the
    # name, that is the old name, which must not become an own address on a rename.
    if (
        "hostname" in sent
        and server.hostname is None
        and (hostname or "").strip().lower() == server.name.strip().lower()
    ):
        hostname = None
    for field in ["name", "os_type", "notes"]:
        if field in sent:
            setattr(server, field, getattr(data, field))
    # Also after a rename alone: an own hostname that now equals the name follows it again.
    server.hostname = stored_hostname(server.name, hostname)
    if "tags" in sent:
        server.tags = json.dumps(data.tags) if data.tags else None
    queue_event(db, "server.updated", {"id": server.id, "name": server.name})
    db.commit()
    db.refresh(server)
    audit.record(
        db,
        "server.updated",
        actor=actor_from_request(request),
        object_type="server",
        object_id=server.id,
        object_label=server.name,
    )
    # Only tag/name/hostname affect tag-materialization (membership or the
    # {{hostname}}/{{server_name}} substitution of future materializations).
    # Gates on sent, not necessarily changed — over-notification is harmless,
    # the sync is idempotent.
    if sent & {"tags", "name", "hostname"}:
        _notify_monitoring_tag_sync("server.updated")
    return server.to_dict()


@router.post("/{server_id}/frp-key/rotate", response_model=FrpKeyRotateOut)
def rotate_frp_key(
    server_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    """Replaces the server's frps proxy key: frps admits its tunnels only with the new key,
    which the agent fetches with its next frpc.toml."""
    # The row lock of an activation, which raises the generation as well: neither of two
    # concurrent raises is lost, and foreign keys to the server still get through.
    server = db.query(Server).filter(Server.id == server_id).with_for_update(key_share=True).first()
    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server nicht gefunden")
    server.frp_key_generation += 1
    generation = server.frp_key_generation
    server_name = server.name
    db.commit()
    policy_synced = sync_policy(db)
    audit.record(
        db,
        "server.frp_key.rotated",
        actor=actor_from_request(request),
        object_type="server",
        object_id=server_id,
        object_label=server_name,
        detail=f"generation={generation}",
    )
    return {"generation": generation, "policySynced": policy_synced}


@router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_server(
    server_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    # The row first, the identity after: an activation holds this row until it commits,
    # over its call to the monitoring service. Waiting for it with the identity lock in
    # hand would hold every enrollment and renewal of the agent, up to the ca-issuer's
    # statement_timeout (R-0322).
    server = db.query(Server).filter(Server.id == server_id).with_for_update().first()
    if not server:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Server nicht gefunden")
    server_name = server.name
    # Its connections stay, without a server: each keeps the name it showed (R-1210).
    for connection in server.connections:
        connection.name = connection.display_name()
    # Deprovision the agent's mTLS identity (CN = stable server_id, tunnel scope):
    # the ca-issuer stops renewing its cert and the data plane rejects it (F1).
    revoke_identity(db, server.id, SCOPE_AGENT)
    db.delete(server)
    queue_event(db, "server.deleted", {"id": server_id, "name": server_name})
    db.commit()
    sync_policy(db)
    audit.record(
        db,
        "server.deleted",
        actor=actor_from_request(request),
        object_type="server",
        object_id=server_id,
        object_label=server_name,
    )

    # Monitoring cleanup: delete all checks/alerts/assignments of this server
    try:
        resp = monitoring_request("DELETE", f"/servers/{server_id}/cleanup", timeout=5)
        # Evaluate the status: a 403 (wrong internal key) or 5xx must not silently count as done —
        # the deleted server's checks/alerts/assignments would linger as orphans in monitoring with
        # no log trace (4.140).
        if resp.status_code >= 300:
            logger.warning(
                "Monitoring-Cleanup fuer Server %s: HTTP %d", server_id, resp.status_code
            )
    except Exception as exc:
        logger.warning("Monitoring-Cleanup fuer Server %s fehlgeschlagen: %s", server_id, exc)
    # Belt-and-braces after the cleanup: if it failed, the reconciliation still
    # removes materialized tag assignments of the vanished server.
    _notify_monitoring_tag_sync("server.deleted")
