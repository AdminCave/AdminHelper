# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The objects the checks name, with their damped state (ADR 0004 §5, R-1559)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import ColumnElement, and_, case, func, or_
from sqlalchemy.orm import Session

from ah_common.pagination import paginate
from app.core.auth import require_internal
from app.core.bounds import Offset
from app.core.database import get_db
from app.core.time import iso_utc, utcnow_naive
from app.exception_scope import (
    NOT_RATED,
    OBJECT_KINDS,
    Muting,
    load_muting,
    load_skips,
    match_name,
    object_pattern,
    skipped,
)
from app.history import repeated_alert_row
from app.models import (
    UNSTABLE_OBJECT_KINDS,
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorState,
    MonitorStatusChange,
    loads_readable,
)
from app.objects import FALLBACK_KIND, KEY_MAX, NOT_COLLECTED, SEVERITY
from app.schemas import MonitorObjectOut, ObjectHistoryOut

router = APIRouter()

# The settings that exclude objects (R-1636). Any other mark is the id of the exception that
# excluded the object, a no_rating (R-1637) or a skip (R-1903).
_SETTINGS = frozenset(kind.list_key for kind in OBJECT_KINDS.values())
_NOT_CHECKED = "Not checked by exception"
# The status changes of one object the history answers with, newest first.
HISTORY_MAX = 500


def _worst_first(muting: Muting) -> tuple[ColumnElement, ColumnElement]:
    """What sorts the objects: one a setting or an exception excludes last, whatever its
    status (R-1636, R-1637), and so the objects of a check a skip keeps from running or a
    no_rating from being rated (R-1903); then by status, worst first. Those objects count as
    what they show, not collected; a status outside SEVERITY as the worst, as in
    app.objects._rank."""
    out = or_(skipped, muting.unrated())
    excluded_last = case((and_(MonitorObjectState.excluded.is_(None), ~out), 0), else_=1)
    status = case(
        {status: rank for rank, status in enumerate(SEVERITY)},
        value=MonitorObjectState.status,
        else_=0,
    )
    return excluded_last, case((out, SEVERITY.index(NOT_COLLECTED)), else_=status)


def _mark(exc: MonitorException) -> dict:
    return {
        "source": "exception",
        "effect": exc.effect,
        "setting": None,
        "id": exc.id,
        "scopeKind": exc.scope_kind,
        "reason": exc.reason,
        "unstable": exc.object_kind in UNSTABLE_OBJECT_KINDS
        if exc.scope_kind == "object"
        else None,
    }


def _stored_values(text: str | None) -> dict:
    """The values of a check's objects as its last result left them (app.objects._values);
    unreadable ones count as none rather than failing the listing."""
    if not text:
        return {}
    try:
        values = loads_readable(text)
    except (json.JSONDecodeError, TypeError):
        return {}
    return values if isinstance(values, dict) else {}


def _object_values(values: dict, key: str) -> tuple[list[dict], list[dict]]:
    entry = values.get(key)
    if not isinstance(entry, dict):
        return [], []
    metrics = [
        {
            "key": metric["key"],
            "value": metric["value"],
            "unit": metric.get("unit"),
            "warn": metric.get("warn"),
            "crit": metric.get("crit"),
            "below": metric.get("below"),
            "status": metric.get("status"),
        }
        for metric in entry.get("metrics") or []
    ]
    return metrics, list(entry.get("attributes") or [])


def _exception(
    obj: MonitorObjectState,
    skip: MonitorException | None,
    marked: dict[str, MonitorException],
    over: MonitorException | None,
) -> dict | None:
    """What keeps the object out: the skip in force on its check (R-1637), else what its
    check excluded it by at its last run (the mark), else the active exception over it or
    its check (Muting.over): a no_rating, else the narrowest no_notify. A setting counts as an
    object scope (R-1636); an exception that excluded the object names it until the check
    runs again, ended or not. A no_notify does not change the object's status or place."""
    if skip is not None:
        return _mark(skip)
    if obj.excluded in _SETTINGS:
        return {
            "source": "setting",
            "effect": "skip",
            "setting": obj.excluded,
            "id": None,
            "scopeKind": None,
            "reason": None,
            "unstable": None,
        }
    if obj.excluded is not None:
        exc = marked.get(obj.excluded)
        if exc is not None:
            return _mark(exc)
        # Its row is gone (ended rows are purged after a retention): what the mark tells.
        return {
            "source": "exception",
            "effect": "no_rating",
            "setting": None,
            "id": obj.excluded,
            "scopeKind": "object",
            "reason": None,
            "unstable": obj.kind in UNSTABLE_OBJECT_KINDS,
        }
    return None if over is None else _mark(over)


@router.get(
    "/objects",
    response_model=list[MonitorObjectOut],
    dependencies=[Depends(require_internal)],
)
def list_objects(
    response: Response,
    server_id: str | None = Query(None),
    check_id: str | None = Query(None),
    kind: str | None = Query(None),
    include_gone: bool = Query(False),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
    db: Session = Depends(get_db),
):
    """The objects of the checks, worst first, then by name, the ones a setting or an
    exception excludes last; gone ones only on request. The objects of a check a skip keeps
    from running or a no_rating from being rated show not collected and come last. Each
    names the setting or exception that keeps it out, and the metrics and attributes the
    last result of its check named for it (R-1560)."""
    q = (
        db.query(
            MonitorObjectState,
            MonitorCheck.name,
            MonitorCheck.server_id,
            MonitorCheck.check_type,
            MonitorState.last_check,
        )
        .join(MonitorCheck, MonitorCheck.id == MonitorObjectState.check_id)
        .outerjoin(MonitorState, MonitorState.check_id == MonitorObjectState.check_id)
    )
    if server_id:
        q = q.filter(MonitorCheck.server_id == server_id)
    if check_id:
        q = q.filter(MonitorObjectState.check_id == check_id)
    if kind:
        q = q.filter(MonitorObjectState.kind == kind)
    if not include_gone:
        q = q.filter(MonitorObjectState.gone_at.is_(None))
    now = utcnow_naive()
    muting, skips = load_muting(db, now), load_skips(db)
    order = (
        *_worst_first(muting),
        MonitorObjectState.name,
        MonitorObjectState.check_id,
        MonitorObjectState.object_key,
    )
    rows = paginate(q.order_by(*order), response, limit, offset).all()
    # One query each for the whole page, matched to its objects after paging.
    ids = {obj.excluded for obj, *_ in rows if obj.excluded not in _SETTINGS} - {None}
    marked = {}
    if ids:
        marked = {e.id: e for e in db.query(MonitorException).filter(MonitorException.id.in_(ids))}
    # object_values holds every object of its check: read once per check of the page, not
    # with each object row (R-1956).
    page_checks = {obj.check_id for obj, *_ in rows}
    texts = dict(
        db.query(MonitorState.check_id, MonitorState.object_values).filter(
            MonitorState.check_id.in_(page_checks)
        )
        if page_checks
        else []
    )
    stored = {check_id: _stored_values(texts.get(check_id)) for check_id in page_checks}
    entries = []
    for obj, check_name, check_server, check_type, last_check in rows:
        skip = skips.get(obj.check_id)
        metrics, attributes = _object_values(stored[obj.check_id], obj.object_key)
        name = match_name(obj.kind, obj.name, {a["key"]: a["value"] for a in attributes})
        over = muting.over(obj.check_id, check_type, check_server, now, name and (obj.kind, name))
        entry = {
            "checkId": obj.check_id,
            "checkName": check_name,
            "serverId": check_server,
            "key": obj.object_key,
            "kind": obj.kind,
            "name": obj.name,
            "pattern": object_pattern(obj.kind, obj.name, stored[obj.check_id].get(obj.object_key)),
            "status": obj.status,
            "reason": obj.reason,
            "since": iso_utc(obj.since),
            "badSince": iso_utc(obj.bad_since),
            "stable": obj.stable,
            "goneAt": iso_utc(obj.gone_at),
            "lastCheck": iso_utc(last_check),
            "exception": _exception(obj, skip, marked, over),
            "metrics": metrics,
            "attributes": attributes,
        }
        if skip is not None:
            # The check does not run: not the state it froze (ADR 0004 §12.2), but not
            # collected, at the latest since the skip.
            since = max(obj.since, skip.created_at) if skip.created_at else obj.since
            entry.update(
                status=NOT_COLLECTED,
                reason=_NOT_CHECKED,
                since=iso_utc(since),
                badSince=None,
                metrics=[],
                attributes=[],
            )
        elif obj.excluded in marked and marked[obj.excluded].effect == "skip":
            entry.update(reason=_NOT_CHECKED, metrics=[], attributes=[])
        elif obj.excluded is None and over is not None and over.effect == "no_rating":
            # Its state goes on being rated; shown are its values, without a rating.
            since = max(obj.since, over.created_at) if over.created_at else obj.since
            rating = dict.fromkeys(("warn", "crit", "below", "status"))
            entry.update(
                status=NOT_COLLECTED,
                reason=NOT_RATED,
                since=iso_utc(since),
                badSince=None,
                metrics=[{**metric, **rating} for metric in metrics],
            )
        entries.append(entry)
    return entries


@router.get(
    "/objects/history",
    response_model=list[ObjectHistoryOut],
    dependencies=[Depends(require_internal)],
)
def object_history(
    check_id: str = Query(..., max_length=255),
    key: str = Query(..., max_length=KEY_MAX),
    days: int = Query(30, ge=1, le=90),
    db: Session = Depends(get_db),
):
    """The status changes of one object of a check in the last `days` days, newest first,
    at most 500; none for an object the check does not know. The object of the check itself
    has the check's changes since the check last had objects of its own, next to such
    objects since it turned bad."""
    log = MonitorStatusChange
    start = utcnow_naive() - timedelta(days=days)
    state = db.get(MonitorObjectState, (check_id, key))
    if state is None or state.kind != FALLBACK_KIND:
        rows = (
            db.query(log)
            .filter(log.check_id == check_id, log.at >= start, log.object_key == key)
            .order_by(log.at.desc(), log.id.desc())
            .limit(HISTORY_MAX)
            .all()
        )
    else:
        # The object of a check without objects of its own writes no rows: its changes are
        # the check's (app.objects._apply_fallback), and those taken over from the alert log
        # repeat one change once per notified rule, as in the server's events. A change of
        # the check from while it had objects was theirs: the last time it had any is when
        # they went, or a change of one of them (a gone row is deleted after 30 days).
        # Next to objects present it stands for what they do not carry: since it turned bad.
        objects = MonitorObjectState
        own = db.query(objects).filter(objects.check_id == check_id, objects.kind != FALLBACK_KIND)
        if own.filter(objects.gone_at.is_(None)).first() is not None:
            since = [state.bad_since or state.since]
        else:
            went = own.with_entities(func.max(objects.gone_at)).scalar()
            changed = (
                db.query(func.max(log.at))
                .filter(log.check_id == check_id, log.object_key.isnot(None), log.at >= start)
                .scalar()
            )
            since = [at for at in (went, changed) if at is not None]
        start = max([start, *since])
        last_seen: dict[tuple, datetime] = {}
        checks = (
            db.query(log)
            .filter(log.check_id == check_id, log.at >= start, log.object_key.is_(None))
            .order_by(log.at.desc(), log.id.desc())
            .limit(HISTORY_MAX * 5)
            .all()
        )
        rows = [row for row in checks if not repeated_alert_row(row, last_seen)][:HISTORY_MAX]
    return [
        {"at": iso_utc(row.at), "oldStatus": row.old_status, "newStatus": row.new_status}
        for row in rows
    ]
