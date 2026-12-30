# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exception CRUD (R-1636, ADR 0004 §7): where an exception applies, what it does and for
how long. DELETE ends an exception instead of deleting it: an ended one no longer applies
and stays readable until the history cleanup removes it
(scheduler.EXCEPTION_ENDED_RETENTION_DAYS). The /maintenance facade works on the same
rows (routers/maintenance.py).

A permanent skip of a check made, changed or ended here switches it as the check's own
switch does (app.check_switch, R-1637): the scheduler, the all-clear and the fresh start
follow. The checks a skip with a duration, or of a check type, a server or a tag, takes in
follow it through their mark (app.exception_sync, R-1903). A no_rating one, and a skip of
an object, rates its check again at once (R-1917, _rerate), one of a cluster every check
with guests of that cluster (R-1535).

Each exception goes out with its state, the number of present objects it takes in and why
it is up for review (docs/features/arch-monitoring-neu-p2b.md): computed, not stored."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Annotated, NamedTuple

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from ah_common.pagination import paginate
from app.check_engine import dispatch_alert_bg
from app.check_switch import AllClear, send_all_clear, started, stopped
from app.checkers.probe import rule_key
from app.core.actor import Actor, request_actor
from app.core.auth import require_internal
from app.core.bounds import Offset
from app.core.database import get_db
from app.core.time import utcnow_naive
from app.exception_scope import (
    CHECK_SCOPES,
    OBJECT_KINDS,
    check_runs,
    check_skips,
    cluster_checks,
    conditions_gone,
    count_affected,
    exception_state,
    load_observed,
    load_present,
    review_reason,
    unmask,
)
from app.exception_sync import settle_after_change
from app.models import MonitorCheck, MonitorException, MonitorObjectState
from app.routers.agent import rerate_push_check
from app.scheduler import add_check, remove_check
from app.schemas import CHECK_BOUND_EFFECTS, ExceptionCondition, ExceptionInput, ExceptionOut

logger = logging.getLogger(__name__)

router = APIRouter()


class _Switch(NamedTuple):
    """A check a skip started or stopped, and the all-clear it owes the bell."""

    check: MonitorCheck
    clear: AllClear | None


def _rule_keys(check: MonitorCheck) -> set[str]:
    """The keys of the rules a probe check rates (config["rules"])."""
    try:
        config = json.loads(check.config) if check.config else {}
    except (TypeError, ValueError):
        return set()
    rules = config.get("rules") if isinstance(config, dict) else None
    return {
        rule_key(rule)
        for rule in (rules if isinstance(rules, list) else ())
        if isinstance(rule, dict)
    }


def _check_condition(db: Session, condition: ExceptionCondition, server_id: str | None) -> None:
    """A condition reads an object present on the server of its exception, only there
    (ADR 0004 §15): an exception without a server cannot carry one."""
    if server_id is None:
        raise HTTPException(422, "A condition needs an exception on one server")
    object_state = db.get(MonitorObjectState, (condition.check_id, condition.object_key))
    if object_state is None or object_state.gone_at is not None:
        raise HTTPException(422, "Unknown condition object")
    if db.get(MonitorCheck, condition.check_id).server_id != server_id:
        raise HTTPException(422, "The condition object lies on another server")


def _bound(db: Session, row: MonitorException, data: ExceptionInput, check: MonitorCheck) -> str:
    """The JSON value a binding stores: the value of bound_metric the object the pattern
    names reports now (ADR 0004 §6.5). A full update that keeps check, object and metric
    keeps the stored value: the binding holds the value of when it was made. A
    bound_value sent along that differs is a 409, nothing is bound blind."""
    expected = data.bound_value
    if (
        row.bound_value is not None
        and row.check_id == check.id
        and row.object_kind == data.object_kind
        and row.object_pattern == data.object_pattern
        and row.bound_metric == data.bound_metric
    ):
        try:
            stored = json.loads(row.bound_value)
        except (TypeError, ValueError, RecursionError):
            stored = None
        if expected is not None and expected != stored:
            raise HTTPException(409, f"{data.bound_metric} is bound to {row.bound_value}")
        return row.bound_value
    name = unmask(data.object_pattern)
    objects = [
        present
        for present in load_present(db, [check.id]).get(check.id, [])
        if present.kind == data.object_kind and present.match == name
    ]
    if not objects:
        raise HTTPException(422, "No present object matches the pattern")
    values = [
        next(
            (
                m.get("value")
                for m in present.entry.get("metrics") or []
                if isinstance(m, dict) and m.get("key") == data.bound_metric
            ),
            None,
        )
        for present in objects
    ]
    if any(value is None for value in values):
        raise HTTPException(422, f"The object reports no value of {data.bound_metric}")
    value = values[0]
    if any(other != value for other in values[1:]):
        raise HTTPException(422, f"The objects report different values of {data.bound_metric}")
    if expected is not None and expected != value:
        raise HTTPException(409, f"{data.bound_metric} is {json.dumps(value)} now")
    return json.dumps(value)


def _apply(db: Session, row: MonitorException, data: ExceptionInput) -> None:
    check = None
    if data.scope_kind in ("check", "object", "rule"):
        # A skip locks its check: a parallel one waits and then finds it in force (R-2137).
        check = db.get(MonitorCheck, data.scope_value, with_for_update=data.effect == "skip")
        if check is None:
            raise HTTPException(422, "Unknown check")
    if data.scope_kind == "object":
        owner = OBJECT_KINDS[data.object_kind].check_type
        if check.check_type != owner:
            raise HTTPException(422, f"Objects of kind {data.object_kind} belong to {owner} checks")
    if data.scope_kind == "rule":
        if check.check_type != "probe":
            raise HTTPException(422, "Rules belong to probe checks")
        if data.rule_key not in _rule_keys(check):
            raise HTTPException(422, "Unknown rule")
    server_id = check.server_id if check is not None else None
    if data.scope_kind == "server":
        server_id = data.scope_value
    if data.condition is not None:
        _check_condition(db, data.condition, server_id)
    bound = _bound(db, row, data, check) if data.bound_metric is not None else None
    if (
        data.effect == "skip"
        and data.scope_kind == "check"
        and data.duration_kind == "permanent"
        and data.enabled
        and any(skip.id != row.id for skip in check_skips(db, check.id))
    ):
        raise HTTPException(409, "The check has a skip in force")
    row.scope_kind = data.scope_kind
    row.check_id = None
    row.check_type = None
    # The check's server, for the server filter of the list, the server cleanup and the
    # server a condition reads.
    row.server_id = server_id
    if check is not None:
        row.check_id = check.id
    elif data.scope_kind == "check_type":
        row.check_type = data.scope_value
    row.tag = data.scope_value if data.scope_kind == "tag" else data.tag
    row.cluster = data.scope_value if data.scope_kind == "cluster" else None
    row.rule_key = data.rule_key
    row.object_kind = data.object_kind
    row.object_pattern = data.object_pattern
    row.bound_metric = data.bound_metric
    row.bound_value = bound
    condition = data.condition
    row.cond_check_id = condition.check_id if condition else None
    row.cond_object_key = condition.object_key if condition else None
    row.cond_field = condition.field if condition else None
    row.cond_value = condition.value if condition else None
    row.effect = data.effect
    row.duration_kind = data.duration_kind
    # Only the fields of the duration kind are stored, as for a maintenance window.
    once = data.duration_kind == "once"
    weekly = data.duration_kind == "weekly"
    row.starts_at = data.starts_at if once else None
    row.ends_at = data.ends_at if once else None
    row.weekdays = json.dumps(data.weekdays) if weekly else None
    row.start_time = data.start_time if weekly else None
    row.duration_minutes = data.duration_minutes if weekly else None
    row.timezone = data.timezone
    row.reason = data.reason
    row.enabled = data.enabled


def _open(db: Session, exception_id: str) -> MonitorException:
    """The exception with this id, as long as it has not ended."""
    row = db.get(MonitorException, exception_id)
    if row is None:
        raise HTTPException(404, "Exception not found")
    if row.ended_at is not None:
        raise HTTPException(409, "Exception has ended")
    return row


def _anchor(scope_kind: str, scope_value: str | None) -> tuple[str, str | None]:
    """What a skip or no_rating keeps on a full update: its check, whether it names the
    check, an object or a rule of it, else its check type, server, tag or cluster."""
    return "check" if scope_kind in ("object", "rule") else scope_kind, scope_value


def _before(db: Session, row: MonitorException) -> tuple[MonitorCheck | None, bool]:
    """The check a skip names and whether it runs, taken before the skip changes; no check
    for a wider skip and for another effect, which does not decide whether a check runs."""
    if row.effect != "skip" or row.check_id is None:
        return None, False
    check = db.get(MonitorCheck, row.check_id)
    return check, check_runs(db, check)


def _follow(db: Session, check: MonitorCheck | None, ran: bool) -> _Switch | None:
    """Brings a check in line with its skip that came, changed or ended: one that stopped
    running owes the bell its all-clear, one that runs again starts fresh."""
    if check is None:
        return None
    db.flush()
    runs = check_runs(db, check)
    if runs == ran:
        return None
    if runs:
        started(db, check)
        return _Switch(check, None)
    return _Switch(check, stopped(db, check))


def _described(db: Session, rows: list[MonitorException]) -> list[dict]:
    """What ExceptionOut carries of each row: to_dict with its state (exception_state),
    the present objects it takes in (count_affected) and why it is up for review
    (review_reason, conditions_gone)."""
    now = utcnow_naive()
    observed = load_observed(db, rows, now)
    affected = count_affected(db, rows)
    gone = conditions_gone(db, rows)
    described = []
    for row in rows:
        state, reason = exception_state(row, now, observed)
        count = affected.get(row.id, 0)
        described.append(
            row.to_dict()
            | {
                "state": state,
                "stateReason": reason,
                "affected": count,
                "reviewReason": review_reason(row, state, count, now, row.id in gone),
            }
        )
    return described


def _after_commit(
    db: Session, row: MonitorException, switch: _Switch | None, background_tasks: BackgroundTasks
) -> None:
    """The scheduler in line with the committed check, the all-clear after the answer; then
    the checks a skip holds through their mark follow it."""
    if switch is not None:
        check = switch.check
        if check_runs(db, check):
            add_check(check.id, check.interval, check.check_type)
        else:
            remove_check(check.id)
        if switch.clear is not None:
            background_tasks.add_task(send_all_clear, switch.clear)
    if row.effect == "skip" or (row.effect == "no_rating" and row.scope_kind in CHECK_SCOPES):
        settle_after_change(db)


def _part_checks(db: Session, row: MonitorException) -> list[str]:
    """The checks an exception takes some objects or rules of, whatever its effect: one of a
    cluster every check with guests of it."""
    if row.scope_kind == "cluster":
        return cluster_checks(db, row.cluster)
    if row.scope_kind in ("object", "rule") and row.check_id is not None:
        return [row.check_id]
    return []


def _rerate(db: Session, check_ids: list[str], background_tasks: BackgroundTasks) -> None:
    """Rates the checks of an exception (_part_checks) that came, changed or ended again at
    once and quietly (check_engine.apply_result), so the objects it takes in or gives back,
    the check's status and what is reported of it follow now, not with its next run
    (R-1917): from its server's last report, before the answer. Only push checks have
    objects and rules an exception names (OBJECT_KINDS, probe); without a report the agent's
    next one rates the check. Each on its own: one that fails leaves the others rated."""
    for check_id in check_ids:
        check = db.get(MonitorCheck, check_id)
        if check is None or not check_runs(db, check):
            continue
        try:
            _, alert = rerate_push_check(db, check)
        except Exception:
            # The exception is stored: a checker that raises on the report must not turn the
            # answer into an error a retry would store twice. The next report rates the check.
            db.rollback()
            logger.exception("Rating check '%s' again failed", check.name)
            continue
        if alert is not None:
            background_tasks.add_task(dispatch_alert_bg, *alert)


@router.get(
    "/exceptions",
    response_model=list[ExceptionOut],
    dependencies=[Depends(require_internal)],
)
def list_exceptions(
    response: Response,
    include_ended: bool = False,
    server_id: str | None = None,
    check_id: str | None = None,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
    db: Session = Depends(get_db),
):
    """Lists the exceptions, oldest first; ended ones only with include_ended. limit and
    offset page the list, X-Total-Count carries the whole count."""
    query = db.query(MonitorException)
    if not include_ended:
        query = query.filter(MonitorException.ended_at.is_(None))
    if server_id is not None:
        query = query.filter(MonitorException.server_id == server_id)
    if check_id is not None:
        query = query.filter(MonitorException.check_id == check_id)
    query = query.order_by(MonitorException.created_at, MonitorException.id)
    return _described(db, paginate(query, response, limit, offset).all())


@router.post(
    "/exceptions",
    status_code=status.HTTP_201_CREATED,
    response_model=ExceptionOut,
    dependencies=[Depends(require_internal)],
)
def create_exception(
    data: ExceptionInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Creates an exception."""
    row = MonitorException(
        id=str(uuid.uuid4()), origin="api", created_by=actor.name, created_by_id=actor.id
    )
    _apply(db, row, data)
    check, ran = _before(db, row)
    db.add(row)
    switch = _follow(db, check, ran)
    db.commit()
    db.refresh(row)
    _after_commit(db, row, switch, background_tasks)
    _rerate(db, _part_checks(db, row), background_tasks)
    return _described(db, [row])[0]


@router.put(
    "/exceptions/{exception_id}",
    response_model=ExceptionOut,
    dependencies=[Depends(require_internal)],
)
def update_exception(
    exception_id: str,
    data: ExceptionInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Full update of an exception (same payload as create); an ended one is 409. Its
    effect stays, and a skip or no_rating keeps its check, check type, server, tag or
    cluster (422)."""
    row = _open(db, exception_id)
    if data.effect != row.effect or (
        row.effect in CHECK_BOUND_EFFECTS
        and _anchor(data.scope_kind, data.scope_value) != _anchor(row.scope_kind, row.scope_value)
    ):
        raise HTTPException(
            422, "An exception keeps its effect, a skip or no_rating what its scope names"
        )
    check, ran = _before(db, row)
    # A no_notify may move to another check: the one it leaves reports again.
    left = _part_checks(db, row)
    _apply(db, row, data)
    row.updated_at = utcnow_naive()
    row.updated_by = actor.name
    row.updated_by_id = actor.id
    switch = _follow(db, check, ran)
    db.commit()
    db.refresh(row)
    _after_commit(db, row, switch, background_tasks)
    _rerate(db, list(dict.fromkeys([*left, *_part_checks(db, row)])), background_tasks)
    return _described(db, [row])[0]


@router.post(
    "/exceptions/{exception_id}/review",
    response_model=ExceptionOut,
    dependencies=[Depends(require_internal)],
)
def review_exception(
    exception_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Marks an exception as reviewed, so for 90 days it is not up for review; an ended
    one is 409."""
    row = _open(db, exception_id)
    row.reviewed_at = utcnow_naive()
    row.reviewed_by = actor.name
    row.reviewed_by_id = actor.id
    db.commit()
    db.refresh(row)
    if row.origin == "migration":
        # The review can be what puts it into effect (from_unread_list).
        _rerate(db, _part_checks(db, row), background_tasks)
    return _described(db, [row])[0]


@router.delete(
    "/exceptions/{exception_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_internal)],
)
def end_exception(
    exception_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Ends an exception: it no longer applies and stays readable with include_ended."""
    row = _open(db, exception_id)
    check, ran = _before(db, row)
    # Only one still open: one the system ended since it was read keeps that end and its reason.
    ended = (
        db.query(MonitorException)
        .filter(MonitorException.id == row.id, MonitorException.ended_at.is_(None))
        .update(
            {
                MonitorException.ended_at: utcnow_naive(),
                MonitorException.ended_by: actor.name,
                MonitorException.ended_by_id: actor.id,
            },
            synchronize_session=False,
        )
    )
    if not ended:
        db.rollback()
        raise HTTPException(409, "Exception has ended")
    db.refresh(row)
    switch = _follow(db, check, ran)
    db.commit()
    _after_commit(db, row, switch, background_tasks)
    _rerate(db, _part_checks(db, row), background_tasks)
