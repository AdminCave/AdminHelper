# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Alert-rules CRUD and alert log."""

from __future__ import annotations

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ah_common.pagination import paginate
from app.core.auth import require_internal
from app.core.bounds import Offset
from app.core.database import get_db
from app.models import MonitorAlertLog, MonitorAlertRule, keep_smtp_password
from app.schemas import (
    VALID_CHANNELS,
    VALID_SEVERITIES,
    AlertLogOut,
    AlertRuleCreate,
    AlertRuleOut,
    AlertRuleUpdate,
)
from app.template_sync import TEMPLATE_RULE_FIELDS, mark_rule_overrides, tombstone_rule

router = APIRouter()


@router.get("/alerts", response_model=list[AlertRuleOut], dependencies=[Depends(require_internal)])
def list_alert_rules(
    response: Response,
    db: Session = Depends(get_db),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
):
    """Lists all alert rules."""
    query = db.query(MonitorAlertRule).order_by(MonitorAlertRule.name, MonitorAlertRule.id)
    rules = paginate(query, response, limit, offset).all()
    return [r.to_dict() for r in rules]


@router.post(
    "/alerts",
    status_code=status.HTTP_201_CREATED,
    response_model=AlertRuleOut,
    dependencies=[Depends(require_internal)],
)
def create_alert_rule(data: AlertRuleCreate, db: Session = Depends(get_db)):
    """Creates a new alert rule."""
    if data.channel not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel. Allowed: {', '.join(sorted(VALID_CHANNELS))}")
    if data.match_severity and data.match_severity not in VALID_SEVERITIES:
        raise HTTPException(400, "Invalid severity")
    # GET shows a stored password as the mask; a new rule has none it could stand for.
    if data.channel_config.get("smtp_password") == "***":
        raise HTTPException(422, "smtp_password must be the password itself, not the mask '***'")

    rule = MonitorAlertRule(
        id=str(uuid.uuid4()),
        name=data.name,
        match_severity=data.match_severity,
        match_server_id=data.match_server_id,
        channel=data.channel,
        channel_config=json.dumps(data.channel_config),
        cooldown_minutes=data.cooldown_minutes,
        enabled=data.enabled,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule.to_dict()


@router.get(
    "/alerts/log", response_model=list[AlertLogOut], dependencies=[Depends(require_internal)]
)
def get_alert_log(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    """Returns the alert history."""
    logs = db.query(MonitorAlertLog).order_by(MonitorAlertLog.sent_at.desc()).limit(limit).all()
    return [entry.to_dict() for entry in logs]


@router.get(
    "/alerts/{rule_id}", response_model=AlertRuleOut, dependencies=[Depends(require_internal)]
)
def get_alert_rule(rule_id: str, db: Session = Depends(get_db)):
    """Returns a single alert rule."""
    rule = db.query(MonitorAlertRule).filter(MonitorAlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")
    return rule.to_dict()


@router.put(
    "/alerts/{rule_id}", response_model=AlertRuleOut, dependencies=[Depends(require_internal)]
)
def update_alert_rule(rule_id: str, data: AlertRuleUpdate, db: Session = Depends(get_db)):
    """Updates an alert rule."""
    rule = db.query(MonitorAlertRule).filter(MonitorAlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")

    sent = data.model_fields_set
    if "channel" in sent and data.channel not in VALID_CHANNELS:
        raise HTTPException(400, "Invalid channel")
    if (
        "match_severity" in sent
        and data.match_severity
        and data.match_severity not in VALID_SEVERITIES
    ):
        raise HTTPException(400, "Invalid severity")

    for field in [
        "name",
        "match_severity",
        "match_server_id",
        "channel",
        "cooldown_minutes",
        "enabled",
    ]:
        if field in sent:
            setattr(rule, field, getattr(data, field))
    if "channel_config" in sent:
        new_cfg = dict(data.channel_config or {})
        # A masked ("***") or empty smtp_password means "unchanged" for the same relay:
        # keep the stored secret rather than overwriting it with the mask to_dict
        # returned, so editing an unrelated field never wipes or leaks the password
        # (3.27); a changed relay never gets the stored one.
        old_cfg = json.loads(rule.channel_config) if rule.channel_config else {}
        try:
            keep_smtp_password(new_cfg, old_cfg)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        rule.channel_config = json.dumps(new_cfg)
    changed = {f: getattr(rule, f) for f in TEMPLATE_RULE_FIELDS if f in sent}
    if "channel_config" in changed:
        changed["channel_config"] = json.loads(rule.channel_config)
    try:
        # Its first query already writes the changed rule.
        mark_rule_overrides(db, rule, changed)
        db.commit()
    except IntegrityError:
        # A template's rule exists once per server (uq_rule_template_server_def): the server
        # it was moved to has its own copy (R-2547).
        db.rollback()
        taken = rule.template_id and (
            db.query(MonitorAlertRule.id)
            .filter(
                MonitorAlertRule.id != rule_id,
                MonitorAlertRule.template_id == rule.template_id,
                MonitorAlertRule.template_def_id == rule.template_def_id,
                MonitorAlertRule.match_server_id == data.match_server_id,
            )
            .first()
        )
        if not taken:
            raise
        raise HTTPException(409, "The server already has this rule of the template")
    db.refresh(rule)
    return rule.to_dict()


@router.delete(
    "/alerts/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_internal)],
)
def delete_alert_rule(rule_id: str, db: Session = Depends(get_db)):
    """Deletes an alert rule."""
    rule = db.query(MonitorAlertRule).filter(MonitorAlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")
    tombstone_rule(db, rule)
    db.delete(rule)
    db.commit()


@router.post(
    "/alerts/{rule_id}/toggle",
    response_model=AlertRuleOut,
    dependencies=[Depends(require_internal)],
)
def toggle_alert_rule(rule_id: str, db: Session = Depends(get_db)):
    """Enables/disables an alert rule."""
    rule = db.query(MonitorAlertRule).filter(MonitorAlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")
    rule.enabled = not rule.enabled
    mark_rule_overrides(db, rule, {"enabled": rule.enabled})
    db.commit()
    db.refresh(rule)
    return rule.to_dict()
