# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Agent key management and server cleanup."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.bell_catch_up import send_all_clears
from app.core.auth import require_internal
from app.core.database import get_db
from app.models import MonitorAgentKey
from app.schemas import AgentKeyDeletedOut, AgentKeyOut, ServerCleanupOut
from app.server_cleanup import cleanup_server

router = APIRouter()


@router.post(
    "/agent-keys/{server_id}",
    response_model=AgentKeyOut,
    dependencies=[Depends(require_internal)],
)
def create_agent_key(server_id: str, db: Session = Depends(get_db)):
    """Generates a new agent API key for a server.

    The raw key is only returned on creation. For an existing key it must be
    regenerated (DELETE + POST).
    """
    try:
        key, raw_key = _replace_agent_key(db, server_id)
    except IntegrityError:
        # A parallel call stored its key between our delete and insert (R-2137): the
        # unique server_id refuses ours. Once more, now deleting that key.
        db.rollback()
        key, raw_key = _replace_agent_key(db, server_id)
    d = key.to_dict()
    d["apiKey"] = raw_key  # Return the raw key once
    return d


def _replace_agent_key(db: Session, server_id: str) -> tuple[MonitorAgentKey, str]:
    """Deletes the server's key, if any, stores a new one and commits."""
    db.query(MonitorAgentKey).filter(MonitorAgentKey.server_id == server_id).delete()
    raw_key = secrets.token_urlsafe(48)
    key = MonitorAgentKey(
        id=str(uuid.uuid4()),
        server_id=server_id,
        hashed_key=MonitorAgentKey.hash_key(raw_key),
    )
    db.add(key)
    db.commit()
    db.refresh(key)
    return key, raw_key


@router.delete(
    "/agent-keys/{server_id}",
    response_model=AgentKeyDeletedOut,
    dependencies=[Depends(require_internal)],
)
def delete_agent_key(server_id: str, db: Session = Depends(get_db)):
    """Deletes the agent API key of a server."""
    db.query(MonitorAgentKey).filter(MonitorAgentKey.server_id == server_id).delete()
    db.commit()
    return {"deleted": True}


@router.delete(
    "/servers/{server_id}/cleanup",
    response_model=ServerCleanupOut,
    dependencies=[Depends(require_internal)],
)
def server_cleanup(
    server_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)
):
    """Cleans up all monitoring data of a server."""
    result = cleanup_server(
        db, server_id, lambda clears: background_tasks.add_task(send_all_clears, clears)
    )
    return result
