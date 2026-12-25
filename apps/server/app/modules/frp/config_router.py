# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session, selectinload

from app.core.auth import get_current_admin
from app.core.database import get_db
from app.core.events import queue_event
from app.core.request_context import actor_from_request
from app.modules.audit import service as audit
from app.modules.frp._helpers import lock_frp_writes
from app.modules.frp.config_generator import frps_bind_port
from app.modules.frp.docker_manager import remove_frps_config, write_frps_config
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.frp.policy import sync_policy
from app.modules.frp.schemas import (
    FrpServerConfigCreate,
    FrpServerConfigDetail,
    FrpServerConfigOut,
    FrpServerConfigUpdate,
    check_dashboard_port,
)

logger = logging.getLogger("adminhelper.frp")

router = APIRouter(prefix="/api/frp", tags=["frp"])


@router.get("/server-config", response_model=list[FrpServerConfigOut])
def list_server_configs(db: Session = Depends(get_db), _admin=Depends(get_current_admin)):
    configs = db.query(FrpServerConfig).all()
    return [c.to_dict(mask_secrets=True) for c in configs]


@router.post(
    "/server-config", response_model=FrpServerConfigOut, status_code=status.HTTP_201_CREATED
)
def create_server_config(
    data: FrpServerConfigCreate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    lock_frp_writes(db)
    # frps runs one instance in token mode; the callers (agent sync, startup
    # frps.toml, status) resolve "the" config as a singleton. Enforce that here so
    # a second row can't make those callers non-deterministic (see get_frp_config).
    if db.query(FrpServerConfig).count() > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Es existiert bereits eine FRP-Server-Config",
        )
    config = FrpServerConfig(
        id=str(uuid.uuid4()),
        name=data.name,
        server_addr=data.server_addr,
        bind_port=data.bind_port,
        vhost_https_port=data.vhost_https_port,
        auth_token=data.auth_token or secrets.token_urlsafe(32),
        subdomain_host=data.subdomain_host,
        max_ports_per_client=data.max_ports_per_client,
        dashboard_port=data.dashboard_port,
        dashboard_user=data.dashboard_user,
        # Auto-generate a strong dashboard password when the dashboard is enabled but
        # none was supplied, mirroring auth_token — never leave the frps web UI open
        # or weakly protected (3.35).
        dashboard_password=(
            data.dashboard_password or (secrets.token_urlsafe(24) if data.dashboard_port else None)
        ),
        extra_config=json.dumps(data.extra_config) if data.extra_config else None,
    )
    db.add(config)
    db.flush()
    queue_event(db, "frp.config.created", {"id": config.id, "name": config.name})
    # Before the commit, like the audit values of every route here: a parallel request may
    # change or delete the row right after it.
    config_id, response = config.id, config.to_dict()
    db.commit()
    # Best-effort like the startup path (frp.startup_checks.ensure_frps_config): the DB is the
    # source of truth, so a full/read-only FRP volume must not turn a committed change into a 500
    # whose retry would then create a duplicate. The next successful write / restart reconciles
    # frps.toml (4.135).
    try:
        write_frps_config(config, warn_restart=True)
    except Exception:
        logger.exception("frps.toml schreiben nach Config-Create fehlgeschlagen (id=%s)", config_id)
    audit.record(
        db,
        "frp.config.created",
        actor=actor_from_request(request),
        object_type="frp_config",
        object_id=config_id,
        object_label=data.name,
    )
    return response


@router.get("/server-config/{config_id}", response_model=FrpServerConfigDetail)
def get_server_config(
    config_id: str, db: Session = Depends(get_db), _admin=Depends(get_current_admin)
):
    config = (
        db.query(FrpServerConfig)
        .options(selectinload(FrpServerConfig.tunnels).selectinload(FrpTunnel.target_server))
        .filter(FrpServerConfig.id == config_id)
        .first()
    )
    if not config:
        raise HTTPException(status_code=404, detail="FRP-Config nicht gefunden")
    return config.to_dict(include_tunnels=True, mask_secrets=True)


@router.put("/server-config/{config_id}", response_model=FrpServerConfigOut)
def update_server_config(
    config_id: str,
    data: FrpServerConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    # The periodic sync rewrites frps.toml under this lock (policy._sync_in_own_session).
    lock_frp_writes(db)
    config = db.query(FrpServerConfig).filter(FrpServerConfig.id == config_id).first()
    if not config:
        raise HTTPException(status_code=404, detail="FRP-Config nicht gefunden")

    sent = data.model_fields_set
    for field in [
        "name",
        "server_addr",
        "bind_port",
        "vhost_https_port",
        "subdomain_host",
        "max_ports_per_client",
        "dashboard_port",
        "dashboard_user",
        "dashboard_password",
    ]:
        if field in sent:
            setattr(config, field, getattr(data, field))

    # Only when one of these ports is sent: a row stored before this check stays editable,
    # and the startup check names its port. Against the bind port frps gets, which for a row
    # from before the port bounds is not the stored one.
    port_fields = ("dashboard_port", "bind_port", "vhost_https_port")
    if sent & set(port_fields):
        try:
            check_dashboard_port(
                config.dashboard_port, frps_bind_port(config), config.vhost_https_port
            )
        except ValueError as exc:
            db.rollback()
            field = next(f for f in port_fields if f in sent)
            # The 422 the schema declares (HTTPValidationError), as for the create.
            raise RequestValidationError(
                [
                    {
                        "type": "value_error",
                        "loc": ("body", field),
                        "msg": str(exc),
                        "input": getattr(data, field),
                    }
                ]
            )

    # The GET paths mask the token, so a blank or null auth_token from a client means
    # "keep the stored one"; a new value has already passed the schema's length floor.
    if data.auth_token:
        config.auth_token = data.auth_token

    if "extra_config" in sent:
        config.extra_config = json.dumps(data.extra_config) if data.extra_config else None

    # Mirror the create path: enabling the dashboard (or blanking its password) must
    # never leave the frps web UI unauthenticated — an empty password emits no
    # webServer.password line at all (3.35).
    if config.dashboard_port and not config.dashboard_password:
        config.dashboard_password = secrets.token_urlsafe(24)

    config_name = config.name
    queue_event(db, "frp.config.updated", {"id": config_id, "name": config_name})
    db.flush()
    # Mask like the GET paths (models.py invariant): a PUT (even an unrelated rename)
    # must not echo auth.token / dashboard_password back into DevTools / debug logs.
    # The create path reveals the freshly generated token once; a plain update must not (3.93).
    response = config.to_dict(mask_secrets=True)
    db.commit()
    try:
        write_frps_config(config, warn_restart=True)
    except Exception:
        logger.exception("frps.toml schreiben nach Config-Update fehlgeschlagen (id=%s)", config_id)
    sync_policy(db)
    audit.record(
        db,
        "frp.config.updated",
        actor=actor_from_request(request),
        object_type="frp_config",
        object_id=config_id,
        object_label=config_name,
    )
    return response


@router.delete("/server-config/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_server_config(
    config_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    # The periodic sync rewrites frps.toml under this lock (policy._sync_in_own_session).
    lock_frp_writes(db)
    config = db.query(FrpServerConfig).filter(FrpServerConfig.id == config_id).first()
    if not config:
        raise HTTPException(status_code=404, detail="FRP-Config nicht gefunden")
    config_name = config.name
    db.delete(config)
    queue_event(db, "frp.config.deleted", {"id": config_id, "name": config_name})
    db.commit()
    remove_frps_config()
    sync_policy(db)
    audit.record(
        db,
        "frp.config.deleted",
        actor=actor_from_request(request),
        object_type="frp_config",
        object_id=config_id,
        object_label=config_name,
    )
