# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
import shutil
import uuid
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.core.auth import get_current_admin
from app.core.config import DATA_DIR
from app.core.database import get_db
from app.core.events import queue_event
from app.core.request_context import actor_from_request
from app.modules.ansible.models import Playbook
from app.modules.ansible.schemas import (
    PlaybookContent,
    PlaybookContentOut,
    PlaybookCreate,
    PlaybookDescription,
    PlaybookName,
    PlaybookOut,
    PlaybookUpdate,
)
from app.modules.audit import service as audit

logger = logging.getLogger("adminhelper.ansible")

PLAYBOOKS_DIR = DATA_DIR / "ansible" / "playbooks"
PLAYBOOKS_DIR.mkdir(parents=True, exist_ok=True)

router = APIRouter(prefix="/api/ansible/playbooks", tags=["ansible"])


def _playbook_path(playbook_id: str, filename: str):
    safe_name = Path(filename).name
    if not safe_name:
        raise HTTPException(status_code=400, detail="Ungueltiger Dateiname")
    return PLAYBOOKS_DIR / playbook_id / safe_name


@router.get("", response_model=list[PlaybookOut])
def list_playbooks(db: Session = Depends(get_db), _admin=Depends(get_current_admin)):
    playbooks = db.query(Playbook).order_by(Playbook.name).all()
    return [p.to_dict() for p in playbooks]


def _check_yaml(content: str) -> None:
    """A 422 in the format the OpenAPI promises (HTTPValidationError, R-1494); the
    content is not echoed back as input."""
    try:
        yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "content"),
                    "msg": f"Ungueltiges YAML: {e}",
                    "input": None,
                }
            ]
        ) from None


_BOUNDS = {
    "name": TypeAdapter(PlaybookName),
    "description": TypeAdapter(PlaybookDescription),
    "content": TypeAdapter(PlaybookContent),
}


def _check_changed(field: str, value: str | None, stored: str | None) -> None:
    """A changed value within the bound of a new playbook (R-2545); one sent back as stored
    passes."""
    if value is None or value == (stored or ""):
        return
    try:
        _BOUNDS[field].validate_python(value)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**err, "loc": ("body", field)} for err in exc.errors(include_url=False)]
        ) from None


@router.post("", status_code=status.HTTP_201_CREATED, response_model=PlaybookOut)
def create_playbook(
    data: PlaybookCreate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    # Validate YAML
    _check_yaml(data.content)

    playbook_id = str(uuid.uuid4())
    playbook = Playbook(
        id=playbook_id,
        name=data.name,
        filename=data.filename,
        description=data.description or "",
        tags=json.dumps(data.tags) if data.tags else None,
    )
    db.add(playbook)
    db.flush()  # surface DB constraint errors before touching the disk

    # Write YAML to disk, then commit. On a commit failure remove the file again
    # so a partial write can't orphan a file that has no DB row.
    path = _playbook_path(playbook_id, data.filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data.content, encoding="utf-8")

    queue_event(db, "playbook.created", {"id": playbook.id, "name": playbook.name})
    try:
        db.commit()
    except Exception:
        shutil.rmtree(PLAYBOOKS_DIR / playbook_id, ignore_errors=True)
        raise
    db.refresh(playbook)
    audit.record(
        db,
        "playbook.created",
        actor=actor_from_request(request),
        object_type="playbook",
        object_id=playbook.id,
        object_label=playbook.name,
    )
    return playbook.to_dict()


@router.get("/{playbook_id}", response_model=PlaybookOut)
def get_playbook(
    playbook_id: str, db: Session = Depends(get_db), _admin=Depends(get_current_admin)
):
    playbook = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not playbook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook nicht gefunden")
    return playbook.to_dict()


@router.get("/{playbook_id}/content", response_model=PlaybookContentOut)
def get_playbook_content(
    playbook_id: str, db: Session = Depends(get_db), _admin=Depends(get_current_admin)
):
    playbook = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not playbook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook nicht gefunden")

    path = _playbook_path(playbook.id, playbook.filename)
    if not path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Playbook-Datei nicht gefunden"
        )

    content = path.read_text(encoding="utf-8")
    return {"content": content}


def _restore_file(old_path: Path, new_path: Path, previous: str | None) -> None:
    """Put the file back as the row still describes it after a failed commit."""
    try:
        if new_path != old_path or previous is None:
            new_path.unlink(missing_ok=True)
        if previous is not None:
            old_path.write_text(previous, encoding="utf-8")
    except OSError as exc:
        logger.error(
            "playbook file %s not restored after a failed commit: %s", old_path, type(exc).__name__
        )


@router.put("/{playbook_id}", response_model=PlaybookOut)
def update_playbook(
    playbook_id: str,
    data: PlaybookUpdate,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    playbook = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not playbook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook nicht gefunden")

    sent = data.model_fields_set
    old_filename = playbook.filename
    old_path = _playbook_path(playbook.id, old_filename)
    previous = old_path.read_text(encoding="utf-8") if old_path.exists() else None

    _check_changed("name", data.name, playbook.name)
    _check_changed("description", data.description, playbook.description)
    _check_changed("content", data.content, previous)

    for field in ["name", "description"]:
        if field in sent:
            setattr(playbook, field, getattr(data, field))
    if "tags" in sent:
        playbook.tags = json.dumps(data.tags) if data.tags else None
    if "filename" in sent and data.filename:
        playbook.filename = data.filename

    content = data.content if "content" in sent and data.content is not None else None
    if content is not None:
        _check_yaml(content)
    db.flush()  # surface DB constraint errors before touching the disk

    new_path = _playbook_path(playbook.id, playbook.filename)
    if content is not None:
        new_path.parent.mkdir(parents=True, exist_ok=True)
        new_path.write_text(content, encoding="utf-8")
        if new_path != old_path and old_path.exists():
            old_path.unlink()
    elif new_path != old_path and old_path.exists():
        old_path.rename(new_path)

    queue_event(db, "playbook.updated", {"id": playbook.id, "name": playbook.name})
    try:
        db.commit()
    except Exception:
        _restore_file(old_path, new_path, previous)
        raise
    db.refresh(playbook)
    audit.record(
        db,
        "playbook.updated",
        actor=actor_from_request(request),
        object_type="playbook",
        object_id=playbook.id,
        object_label=playbook.name,
    )
    return playbook.to_dict()


@router.delete("/{playbook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_playbook(
    playbook_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin=Depends(get_current_admin),
):
    playbook = db.query(Playbook).filter(Playbook.id == playbook_id).first()
    if not playbook:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playbook nicht gefunden")

    pb_id, pb_name = playbook.id, playbook.name

    db.delete(playbook)
    queue_event(db, "playbook.deleted", {"id": pb_id, "name": pb_name})
    db.commit()

    # Remove files only after the DB row is committed-deleted: a failed commit
    # must not orphan the row (which would 404 on a "live" playbook).
    playbook_dir = PLAYBOOKS_DIR / pb_id
    if playbook_dir.exists():
        shutil.rmtree(playbook_dir, ignore_errors=True)
    audit.record(
        db,
        "playbook.deleted",
        actor=actor_from_request(request),
        object_type="playbook",
        object_id=pb_id,
        object_label=pb_name,
    )
