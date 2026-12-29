# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import json
import math
import re

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import synonym, validates

from app.core.bounds import CREDENTIAL_REF_MAX, CREDENTIAL_REF_PATTERN, readable
from app.core.database import Base
from app.core.time import iso_utc, utc_now_sql


def _finite_float(text: str) -> float | None:
    value = float(text)
    return value if math.isfinite(value) else None


def _float_range_int(text: str) -> int | None:
    value = int(text)
    try:
        float(value)
    except OverflowError:
        return None
    return value


def loads_readable(text: str):
    """json.loads for a stored column that goes into an API response: NaN, Infinity,
    -Infinity, a float beyond range (1e400) and an integer beyond float range come back as
    None. Python wrote such values in older rows; JSONResponse refuses a non-finite float, and
    a strict reader such as serde_json in the desktop also rejects the integer, either way the
    whole listing with it. A lone surrogate escape comes back as U+FFFD (readable). The stored
    text stays as it is."""
    return readable(
        json.loads(
            text,
            parse_constant=lambda _token: None,
            parse_float=_finite_float,
            parse_int=_float_range_int,
        )
    )


def masked_channel_config(cfg):
    """A copy of an alert channel_config with a set smtp_password shown as "***", for an
    API response: the secret is never reflected to callers (3.27). The update handlers of
    alert rules and templates read the mask back with keep_smtp_password. Anything but a
    dict comes back as it is."""
    if not isinstance(cfg, dict):
        return cfg
    cfg = dict(cfg)
    if cfg.get("smtp_password"):
        cfg["smtp_password"] = "***"
    return cfg


def _smtp_relay(cfg: dict) -> tuple[str, str]:
    """The relay a channel_config names, as compared on update: smtp_host stripped and in
    lower case, smtp_port as stripped text (587 is "587"), a missing key as empty."""
    host, port = cfg.get("smtp_host"), cfg.get("smtp_port")
    return (
        "" if host is None else str(host).strip().lower(),
        "" if port is None else str(port).strip(),
    )


def keep_smtp_password(cfg: dict, stored) -> None:
    """Resolves the smtp_password of a channel_config sent on update against stored, the
    channel_config it replaces (None if there is none). A masked ("***"), empty or missing
    password means "unchanged" and keeps the stored secret, but only for the relay it was
    stored for: with smtp_host or smtp_port changed, the mask raises ValueError (the
    handler answers 422) and an empty or missing one drops the secret, so it never goes
    to another relay. A new password is taken as sent."""
    password = cfg.get("smtp_password")
    if password not in ("***", "", None):
        return
    stored_password = stored.get("smtp_password") if isinstance(stored, dict) else None
    if stored_password and _smtp_relay(cfg) == _smtp_relay(stored):
        cfg["smtp_password"] = stored_password
    elif stored_password and password == "***":
        raise ValueError("smtp_password must be entered again when smtp_host or smtp_port changes")
    else:
        cfg.pop("smtp_password", None)


def masked_alert_definitions(definitions):
    """Template alert definitions with masked_channel_config applied to each; a definition
    that is not a dict or has no channel_config stays as it is."""
    if not isinstance(definitions, list):
        return definitions
    return [
        {**d, "channel_config": masked_channel_config(d["channel_config"])}
        if isinstance(d, dict) and "channel_config" in d
        else d
        for d in definitions
    ]


class MonitorCheck(Base):
    __tablename__ = "monitor_checks"
    # One check per template definition and server (R-2003): two syncs at once must not
    # both create it. NULLs (a hand-made check) stay free.
    __table_args__ = (
        UniqueConstraint(
            "template_id", "server_id", "template_def_id", name="uq_check_template_server_def"
        ),
    )

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=True, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    check_type = Column(String, nullable=False)
    config = Column(String, nullable=False, default="{}")
    enabled = Column(Boolean, default=True)
    interval = Column(String, nullable=False, default="5m")
    severity = Column(String, nullable=False, default="critical")
    consecutive_fails = Column(Integer, default=3)
    consecutive_oks = Column(Integer, nullable=False, default=2, server_default="2")
    template_id = Column(String, nullable=True, index=True)
    template_def_id = Column(String, nullable=True)  # stable def_id from the template
    # JSON list of the fields a user changed on a template check, which the template
    # sync must not overwrite. Checks from before the column start with [] until the
    # first start marks what differs from the template (record_override_baseline).
    overridden_fields = Column(Text, nullable=False, default="[]", server_default="[]")
    # A check an adopted catalog module brought (docs/features/arch-monitoring-module.md):
    # the module, the instance it watches and the catalog check it stands for. NULL for
    # every check from before modules and for every hand-made one.
    module_id = Column(String, nullable=True, index=True)
    module_instance = Column(String, nullable=True)
    module_check_key = Column(String, nullable=True)
    # The hash of the catalog definition the module check was made from: a sync that finds
    # another offers the new definition as an update. NULL for a check from before it.
    module_check_hash = Column(String, nullable=True)
    # The catalog rules a module's probe check is bound to and the admin's overrides over
    # them, as JSON (app/rule_layer.py, R-1638). NULL for any other check and for a probe
    # check whose rules the admin changed before the layer and could not be converted: they
    # stay.
    rule_layer = Column(Text, nullable=True)
    # Evaluated and shown, never alerted: a module check the admin took over quietly.
    silent = Column(Boolean, nullable=False, default=False, server_default=false())
    # The timed or wide skip that keeps the check from running now (R-1903): SQL cannot
    # weigh a weekly window or a tag, so the readers of many checks read this instead
    # (app.exception_scope.runs). No foreign key: a deleted exception must not clear it
    # behind the scheduler's back.
    skipped_by = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=utc_now_sql())
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())

    def to_dict(self, state: MonitorState | None = None, *, running: bool) -> dict:
        """``running`` (check_runs) is what enabled reports: the column alone says nothing
        about a skip the admin switched the check off with (R-1637)."""
        d = {
            "id": self.id,
            "serverId": self.server_id,
            "name": self.name,
            "description": self.description,
            "checkType": self.check_type,
            "config": loads_readable(self.config) if self.config else {},
            "enabled": running,
            "interval": self.interval,
            "severity": self.severity,
            "consecutiveFails": self.consecutive_fails,
            "consecutiveOks": self.consecutive_oks,
            "templateId": self.template_id,
            "templateDefId": self.template_def_id,
            "overriddenFields": json.loads(self.overridden_fields)
            if self.overridden_fields
            else [],
            "moduleId": self.module_id,
            "moduleInstance": self.module_instance,
            "moduleCheckKey": self.module_check_key,
            "silent": bool(self.silent),
            "createdAt": iso_utc(self.created_at),
            "updatedAt": iso_utc(self.updated_at),
        }
        if state:
            d["state"] = state.to_dict()
        return d


class MonitorState(Base):
    __tablename__ = "monitor_states"

    check_id = Column(String, ForeignKey("monitor_checks.id", ondelete="CASCADE"), primary_key=True)
    status = Column(String, nullable=False, default="pending")
    since = Column(DateTime, nullable=False, server_default=utc_now_sql())
    last_check = Column(DateTime, nullable=True)
    fail_count = Column(Integer, default=0)
    ok_count = Column(Integer, nullable=False, default=0, server_default="0")
    # The undamped status of the last run and how many non-OK runs of that stage came
    # in a row: a change of stage of a problem in effect is damped on its own (R-2013).
    last_raw_status = Column(String, nullable=True)
    stage_count = Column(Integer, nullable=False, default=0, server_default="0")
    message = Column(String, nullable=True)
    details = Column(String, nullable=True)
    # Sent-state (docs/features/alert-sent-state.md): the status the alerter
    # last actually reported. NULL = never reported. A discrepancy to `status`
    # means a suppressed transition awaits catch-up notification.
    notified_status = Column(String, nullable=True)
    # Bell record (alerter.hub_decision): the status the notification hub last
    # accepted and when it last got a problem; the pair tells one reservation of
    # the bell from a later one. Kept apart from notified_status because the bell
    # can skip a problem the alert rules did report (capped at info), and must
    # then not send its recovery either.
    hub_status = Column(String, nullable=True)
    hub_sent_at = Column(DateTime, nullable=True)
    # The metrics and attributes of the check's objects at its last result, JSON keyed by
    # object key (R-1560). Next to the state, which every result writes anyway, so the
    # object rows stay written on change only (ADR 0004 §5); /objects reads it, /status
    # does not.
    object_values = Column(Text, nullable=True)
    # What the check reports while an exception mutes some of its objects or rules (R-1903),
    # JSON; NULL: what the state says.
    reporting = Column(Text, nullable=True)

    def to_report(self) -> tuple[str, str | None]:
        """The status and the message the alerter and the bell report: the check's own, or,
        while an exception mutes some of its objects or rules, those of the rest."""
        if self.reporting is None:
            return self.status, self.message
        rest = json.loads(self.reporting)
        return rest["status"], rest["message"]

    def to_dict(self) -> dict:
        # Unreadable details must not take the whole answer down; the stored text stays.
        try:
            details = loads_readable(self.details) if self.details else None
        except (json.JSONDecodeError, TypeError):
            details = None
        return {
            "checkId": self.check_id,
            "status": self.status,
            "since": iso_utc(self.since),
            "lastCheck": iso_utc(self.last_check),
            "failCount": self.fail_count,
            "message": self.message,
            "details": details,
            "notifiedStatus": self.notified_status,
        }


class MonitorAlertRule(Base):
    __tablename__ = "monitor_alert_rules"
    __table_args__ = (
        UniqueConstraint(
            "template_id",
            "match_server_id",
            "template_def_id",
            name="uq_rule_template_server_def",
        ),
    )

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    match_severity = Column(String, nullable=True)
    match_server_id = Column(String, nullable=True)
    channel = Column(String, nullable=False)  # webhook, email
    channel_config = Column(String, nullable=False, default="{}")
    cooldown_minutes = Column(Integer, default=30)
    enabled = Column(Boolean, default=True)
    template_id = Column(String, nullable=True, index=True)
    template_def_id = Column(String, nullable=True)
    # The template fields a user changed on a template rule, as a JSON list in the
    # order of template_sync.TEMPLATE_RULE_FIELDS: the sync leaves them alone (R-2007).
    overridden_fields = Column(Text, nullable=False, default="[]", server_default="[]")
    created_at = Column(DateTime, server_default=utc_now_sql())
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())

    def to_dict(self) -> dict:
        cfg = masked_channel_config(
            loads_readable(self.channel_config) if self.channel_config else {}
        )
        return {
            "id": self.id,
            "name": self.name,
            "matchSeverity": self.match_severity,
            "matchServerId": self.match_server_id,
            "channel": self.channel,
            "channelConfig": cfg,
            "cooldownMinutes": self.cooldown_minutes,
            "enabled": self.enabled,
            "templateId": self.template_id,
            "createdAt": iso_utc(self.created_at),
            "updatedAt": iso_utc(self.updated_at),
        }


class MonitorAlertLog(Base):
    __tablename__ = "monitor_alert_log"
    # The cooldown check (alert_rule_id + check_id + sent_at >= cutoff, on the alerter hot path), the
    # daily retention cleanup (sent_at < cutoff) and GET /alerts/log (ORDER BY sent_at DESC) all
    # filter or sort on sent_at, which was unindexed — seq-scans/full-sorts once the table grows over
    # 90 days of flapping checks. The composite covers the cooldown query; the sent_at index covers
    # the cleanup and the log listing (5.19).
    __table_args__ = (
        Index("ix_alert_log_rule_check_sent", "alert_rule_id", "check_id", "sent_at"),
        Index("ix_alert_log_sent_at", "sent_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    alert_rule_id = Column(
        String, ForeignKey("monitor_alert_rules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    check_id = Column(
        String, ForeignKey("monitor_checks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    old_status = Column(String, nullable=False)
    new_status = Column(String, nullable=False)
    sent_at = Column(DateTime, nullable=False, server_default=utc_now_sql())
    success = Column(Boolean, nullable=False)
    error = Column(String, nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "alertRuleId": self.alert_rule_id,
            "checkId": self.check_id,
            "oldStatus": self.old_status,
            "newStatus": self.new_status,
            "sentAt": iso_utc(self.sent_at),
            "success": self.success,
            "error": self.error,
        }


class MonitorStatusChange(Base):
    """One change of a damped status, whatever the alert rules say (ADR 0004 §5).

    object_key NULL is the check itself, any other value one of its objects. origin
    'state' was written when the status changed; 'alert_log' was taken over from
    monitor_alert_log once, by the revision that added the table, one row per rule
    that was notified."""

    __tablename__ = "monitor_status_log"
    # The server's events read a time range of its checks, the daily cleanup deletes by time;
    # apply_objects counts a check's object rows of the day, without reading its own rows.
    __table_args__ = (
        Index("ix_status_log_check_at", "check_id", "at"),
        Index("ix_status_log_at", "at"),
        Index(
            "ix_status_log_object_at",
            "check_id",
            "at",
            postgresql_where=text("object_key IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    check_id = Column(String, ForeignKey("monitor_checks.id", ondelete="CASCADE"), nullable=False)
    object_key = Column(String(200), nullable=True)
    old_status = Column(String, nullable=False)
    new_status = Column(String, nullable=False)
    at = Column(DateTime, nullable=False)
    origin = Column(String, nullable=False)


class MonitorObjectState(Base):
    """The damped state of one object a check names (ADR 0004 §5), written only when it
    changes (ADR §12.4): the time it was last seen is the check's last_check.

    object_key is `<server>/<kind>/<id>` (app.objects.object_key); stable False marks a
    key built from a fallback that can change under the object (a device path, a
    container name). bad_since holds while the status stays among warning, critical and
    unknown; gone_at is set when a complete result no longer named the object."""

    __tablename__ = "monitor_object_state"

    check_id = Column(String, ForeignKey("monitor_checks.id", ondelete="CASCADE"), primary_key=True)
    object_key = Column(String(200), primary_key=True)
    kind = Column(String, nullable=False)
    name = Column(String, nullable=False)
    status = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    since = Column(DateTime, nullable=False)
    bad_since = Column(DateTime, nullable=True)
    fail_count = Column(Integer, nullable=False)
    stable = Column(Boolean, nullable=False)
    gone_at = Column(DateTime, nullable=True)
    # What excludes the object: a setting (ignore_mounts …, R-1636) or the id of a no_rating
    # exception (R-1637). The checker still names it, as not_collected, so the object list
    # shows it instead of losing it.
    excluded = Column(String(40), nullable=True)


class MonitorTemplate(Base):
    __tablename__ = "monitor_templates"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    # Origin marker for shipped standard templates (app/builtin_templates.py).
    # Informational after creation — built-ins stay fully editable/deletable.
    builtin_slug = Column(String, nullable=True, unique=True, index=True)
    # Shipped version and sha256 of the shipped definitions last rolled out to this
    # row; NULL on user templates.
    builtin_version = Column(Integer, nullable=True)
    builtin_hash = Column(String, nullable=True)
    check_definitions = Column(String, nullable=False, default="[]")
    alert_definitions = Column(String, nullable=False, default="[]")
    created_at = Column(DateTime, server_default=utc_now_sql())
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())

    def to_dict(
        self,
        assignments: list | None = None,
        tag_assignments: list | None = None,
        *,
        builtin_edited: bool,
        builtin_update_available: bool,
    ) -> dict:
        d = {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "builtinSlug": self.builtin_slug,
            "builtinVersion": self.builtin_version,
            "builtinEdited": builtin_edited,
            "builtinUpdateAvailable": builtin_update_available,
            "checkDefinitions": loads_readable(self.check_definitions)
            if self.check_definitions
            else [],
            "alertDefinitions": masked_alert_definitions(loads_readable(self.alert_definitions))
            if self.alert_definitions
            else [],
            "createdAt": iso_utc(self.created_at),
            "updatedAt": iso_utc(self.updated_at),
        }
        if assignments is not None:
            d["assignments"] = [a.to_dict() for a in assignments]
        if tag_assignments is not None:
            d["tagAssignments"] = [t.to_dict() for t in tag_assignments]
        return d


class MonitorTemplateAssignment(Base):
    __tablename__ = "monitor_template_assignments"
    # A template can be assigned to a server at most once. The DB constraint is
    # the only race-free guard — the read-then-insert check in the router has a
    # TOCTOU window under concurrent assign requests.
    __table_args__ = (
        UniqueConstraint("template_id", "server_id", name="uq_assignment_template_server"),
    )

    id = Column(String, primary_key=True)
    template_id = Column(
        String, ForeignKey("monitor_templates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    server_id = Column(String, nullable=False, index=True)
    server_hostname = Column(String, nullable=False)
    server_name = Column(String, nullable=False)
    # 'manual' = user-created, 'tag' = materialized by tag_sync. The sync only
    # ever creates/removes its own 'tag' rows — manual assignments are never
    # touched by tag membership changes.
    source = Column(String, nullable=False, default="manual", server_default="manual")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "templateId": self.template_id,
            "serverId": self.server_id,
            "serverHostname": self.server_hostname,
            "serverName": self.server_name,
            "source": self.source,
        }


class MonitorCheckTombstone(Base):
    """A template check a user deleted on one server, so the template sync does not
    create (template, server, def_id) again. Deleting the template drops its
    tombstones in the database (ON DELETE CASCADE, no ORM relationship)."""

    __tablename__ = "monitor_check_tombstones"
    __table_args__ = (
        UniqueConstraint(
            "template_id", "server_id", "def_id", name="uq_check_tombstone_template_server_def"
        ),
    )

    id = Column(String, primary_key=True)
    template_id = Column(
        String, ForeignKey("monitor_templates.id", ondelete="CASCADE"), nullable=False
    )
    server_id = Column(String, nullable=False, index=True)
    def_id = Column(String, nullable=False)
    created_at = Column(DateTime, server_default=utc_now_sql())


class MonitorAlertRuleTombstone(Base):
    """A template alert rule a user deleted on one server, so the template sync does
    not create (template, server, def_id) again (R-2007). Deleting the template drops
    its tombstones in the database (ON DELETE CASCADE, no ORM relationship)."""

    __tablename__ = "monitor_alert_rule_tombstones"
    __table_args__ = (
        UniqueConstraint(
            "template_id", "server_id", "def_id", name="uq_rule_tombstone_template_server_def"
        ),
    )

    id = Column(String, primary_key=True)
    template_id = Column(
        String, ForeignKey("monitor_templates.id", ondelete="CASCADE"), nullable=False
    )
    server_id = Column(String, nullable=False, index=True)
    def_id = Column(String, nullable=False)
    created_at = Column(DateTime, server_default=utc_now_sql())


class MonitorModuleTombstone(Base):
    """A module check the admin deleted on one server, so neither the catalog sync nor
    an adopt creates (server, module, instance, check key) again."""

    __tablename__ = "monitor_module_tombstones"
    __table_args__ = (
        UniqueConstraint(
            "server_id",
            "module_id",
            "instance_key",
            "check_key",
            name="uq_module_tombstone_server_module_instance_check",
        ),
    )

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=False, index=True)
    module_id = Column(String, nullable=False)
    instance_key = Column(String, nullable=False)
    check_key = Column(String, nullable=False)
    created_at = Column(DateTime, server_default=utc_now_sql())


class MonitorTemplateTagAssignment(Base):
    """Template→tag binding. Materialization into per-server assignments
    (source='tag') happens in app/tag_sync.py — the server DB stays the only
    source of tag membership (GET /api/internal/servers)."""

    __tablename__ = "monitor_template_tag_assignments"
    __table_args__ = (
        UniqueConstraint("template_id", "tag", name="uq_tag_assignment_template_tag"),
    )

    id = Column(String, primary_key=True)
    template_id = Column(
        String, ForeignKey("monitor_templates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tag = Column(String, nullable=False, index=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "templateId": self.template_id,
            "tag": self.tag,
        }


class MonitorServerTag(Base):
    """A tag a server carries in the inventory (R-1885), mirrored by app/tag_sync.py
    with every read of it: the scope tag of an exception and check_type with a tag
    read it. The server DB stays the source; a server the inventory no longer has
    loses its rows with the orphan cleanup."""

    __tablename__ = "monitor_server_tags"

    server_id = Column(String, primary_key=True)
    tag = Column(String(100), primary_key=True, index=True)


class MonitorAgentKey(Base):
    __tablename__ = "monitor_agent_keys"

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=False, unique=True, index=True)
    hashed_key = Column(String, nullable=False, unique=True, index=True)
    created_at = Column(DateTime, server_default=utc_now_sql())

    @staticmethod
    def hash_key(raw_key: str) -> str:
        import hashlib

        return hashlib.sha256(raw_key.encode()).hexdigest()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "serverId": self.server_id,
            "apiKey": "***" + self.hashed_key[-8:],
            "createdAt": iso_utc(self.created_at),
        }


class MonitorSeedState(Base):
    """Tombstone for built-in template seeding: a slug recorded here has been
    seeded once and is never re-created — user deletions and edits win over
    re-seeding (see app/builtin_templates.py). One key is no slug:
    template_sync.OVERRIDE_BASELINE_KEY records that the first start marked the
    changes made to template checks before overridden_fields existed."""

    __tablename__ = "monitor_seed_state"

    slug = Column(String, primary_key=True)
    seeded_at = Column(DateTime, nullable=False, server_default=utc_now_sql())


class MonitorMaintenance(Base):
    """Maintenance window (collect-but-mute): state transitions keep flowing,
    but process_alert suppresses dispatch + hub emit while a window is active.

    kind 'once': naive-UTC starts_at/ends_at.
    kind 'weekly': weekdays (JSON list, 0=Monday) + start_time "HH:MM" +
    duration_minutes, evaluated in `timezone` (IANA) via zoneinfo — "Sunday
    02:00" stays wall-clock correct across DST transitions.
    server_id NULL = window applies to every server."""

    __tablename__ = "monitor_maintenance"

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=True, index=True)
    note = Column(String, nullable=True)
    kind = Column(String, nullable=False)  # once | weekly
    starts_at = Column(DateTime, nullable=True)
    ends_at = Column(DateTime, nullable=True)
    weekdays = Column(String, nullable=True)  # JSON [0-6], 0=Monday
    start_time = Column(String, nullable=True)  # "HH:MM" wall clock in `timezone`
    duration_minutes = Column(Integer, nullable=True)
    timezone = Column(String, nullable=False, default="UTC", server_default="UTC")
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=utc_now_sql())

    # Frozen since R-1636: the windows live on as exceptions (MonitorException). The
    # names of an exception let app.maintenance read both kinds of row.
    duration_kind = synonym("kind")
    reason = synonym("note")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "serverId": self.server_id,
            "note": self.note,
            "kind": self.kind,
            "startsAt": iso_utc(self.starts_at),
            "endsAt": iso_utc(self.ends_at),
            "weekdays": json.loads(self.weekdays) if self.weekdays else [],
            "startTime": self.start_time,
            "durationMinutes": self.duration_minutes,
            "timezone": self.timezone,
            "enabled": self.enabled,
            "createdAt": iso_utc(self.created_at),
        }


# Object kinds whose name is no stable key of the object (ADR 0004 §4, §10).
UNSTABLE_OBJECT_KINDS = ("disk", "container")


class MonitorException(Base):
    """An exception in the sense of ADR 0004 §7 (R-1636), not a Python one: where it
    applies (scope), what it does (effect), for how long (duration), why, and who
    created, changed and ended it.

    scope_kind check: check_id, and server_id holds the check's server for listing and
    cleanup; check_type: every check of that type on every server; server: server_id;
    all: every check; object (R-1637): the objects of check_id whose kind is object_kind
    and whose name matches object_pattern (fnmatch, case-sensitive); cluster (R-1535): the
    same of the guest backups of every check whose report names that cluster, on whichever
    node the guest runs. effect no_notify: it is not reported; skip: it does not run;
    no_rating: it is collected, not rated (schemas.EFFECT_SCOPES: which scopes each takes).
    duration_kind permanent, or once and weekly with the fields and rules of
    MonitorMaintenance. An ended row (ended_at set) no longer applies and is kept for
    EXCEPTION_ENDED_RETENTION_DAYS. origin: api, maintenance (the /maintenance facade) or
    migration (taken over from monitor_maintenance). The API checks which columns belong to
    which scope; the database does not.

    P2b (R-1885, R-1826): scope_kind rule takes one rule (rule_key) of the probe check
    check_id out of its rating; tag (and check_type with tag set) takes in the servers
    carrying the tag (monitor_server_tags). bound_metric/bound_value bind an object
    exception to the value the object had when it was made: when it changes the
    exception ends. cond_* make it apply only while the object cond_object_key of the
    check cond_check_id has cond_field == cond_value. reviewed_* mark it as checked in
    the list of hidden things. ended_reason says why the system ended it (its binding
    let go: bound_changed, bound_missing; its end passed: expired); an end by a user
    leaves it empty."""

    __tablename__ = "monitor_exceptions"
    # The engine loads the object exceptions in force of a check with every run.
    __table_args__ = (
        Index(
            "ix_monitor_exceptions_object",
            "check_id",
            "object_kind",
            "object_pattern",
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id = Column(String, primary_key=True)
    scope_kind = Column(String, nullable=False)
    server_id = Column(String, nullable=True, index=True)
    check_id = Column(
        String, ForeignKey("monitor_checks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    check_type = Column(String, nullable=True)
    object_kind = Column(String(20), nullable=True)
    object_pattern = Column(String(255), nullable=True)
    effect = Column(String, nullable=False)
    duration_kind = Column(String, nullable=False)
    starts_at = Column(DateTime, nullable=True)
    ends_at = Column(DateTime, nullable=True)
    weekdays = Column(String, nullable=True)  # JSON [0-6], 0=Monday
    start_time = Column(String, nullable=True)  # "HH:MM" wall clock in `timezone`
    duration_minutes = Column(Integer, nullable=True)
    timezone = Column(String, nullable=False, default="UTC", server_default="UTC")
    reason = Column(String, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    origin = Column(String, nullable=False)
    created_at = Column(DateTime, server_default=utc_now_sql())
    created_by = Column(String, nullable=True)
    created_by_id = Column(String, nullable=True)
    updated_at = Column(DateTime, nullable=True)
    updated_by = Column(String, nullable=True)
    updated_by_id = Column(String, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    ended_by = Column(String, nullable=True)
    ended_by_id = Column(String, nullable=True)
    rule_key = Column(String(100), nullable=True)
    tag = Column(String(100), nullable=True)
    bound_metric = Column(String(100), nullable=True)
    bound_value = Column(Text, nullable=True)  # JSON value
    cond_check_id = Column(String, nullable=True)
    cond_object_key = Column(String(200), nullable=True)
    cond_field = Column(String(100), nullable=True)
    cond_value = Column(String(200), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_by_id = Column(String, nullable=True)
    ended_reason = Column(String(40), nullable=True)
    cluster = Column(String(255), nullable=True)

    @property
    def scope_value(self) -> str | None:
        """The one value the scope names: the check (also of an object or a rule), the
        check type, the server, the tag or the cluster."""
        return {
            "check": self.check_id,
            "object": self.check_id,
            "rule": self.check_id,
            "check_type": self.check_type,
            "server": self.server_id,
            "tag": self.tag,
            "cluster": self.cluster,
        }.get(self.scope_kind)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "scopeKind": self.scope_kind,
            "scopeValue": self.scope_value,
            "serverId": self.server_id,
            "objectKind": self.object_kind,
            "objectPattern": self.object_pattern,
            # Keyed by device path or container name (ADR 0004 §4): a pattern on such a
            # name can name another object after a reboot or a re-create.
            "unstable": self.object_kind in UNSTABLE_OBJECT_KINDS,
            "effect": self.effect,
            "durationKind": self.duration_kind,
            "startsAt": iso_utc(self.starts_at),
            "endsAt": iso_utc(self.ends_at),
            "weekdays": json.loads(self.weekdays) if self.weekdays else [],
            "startTime": self.start_time,
            "durationMinutes": self.duration_minutes,
            "timezone": self.timezone,
            "reason": self.reason,
            "enabled": self.enabled,
            "origin": self.origin,
            "createdAt": iso_utc(self.created_at),
            "createdBy": self.created_by,
            "createdById": self.created_by_id,
            "updatedAt": iso_utc(self.updated_at),
            "updatedBy": self.updated_by,
            "updatedById": self.updated_by_id,
            "endedAt": iso_utc(self.ended_at),
            "endedBy": self.ended_by,
            "endedById": self.ended_by_id,
            "ruleKey": self.rule_key,
            "tag": self.tag,
            "boundMetric": self.bound_metric,
            "boundValue": self._bound_value(),
            "condition": None
            if self.cond_object_key is None
            else {
                "checkId": self.cond_check_id,
                "objectKey": self.cond_object_key,
                "field": self.cond_field,
                "value": self.cond_value,
            },
            "reviewedAt": iso_utc(self.reviewed_at),
            "reviewedBy": self.reviewed_by,
            "reviewedById": self.reviewed_by_id,
        }

    def _bound_value(self) -> int | float | str | None:
        # A value that is not one scalar reads as none, like the engine that ends such a
        # binding (exception_scope).
        if self.bound_value is None:
            return None
        try:
            value = loads_readable(self.bound_value)
        except (ValueError, TypeError, RecursionError):
            return None
        return (
            value if isinstance(value, int | float | str) and not isinstance(value, bool) else None
        )


class MonitorAgentLiveness(Base):
    """Persisted last agent report per server. The in-memory _last_report map
    (checkers/agent.py) alone made every service restart look like agent
    staleness; this row rehydrates it on startup."""

    __tablename__ = "monitor_agent_liveness"

    server_id = Column(String, primary_key=True)
    last_report_at = Column(DateTime, nullable=False)


class MonitorHostFacts(Base):
    """What a server's agent last reported about its host (the report's ``host``
    block), from which the service suggests standard templates. One row per
    server."""

    __tablename__ = "monitor_host_facts"

    server_id = Column(String, primary_key=True)
    os = Column(String, nullable=True)
    platform = Column(String, nullable=True)
    platform_version = Column(String, nullable=True)
    virt_system = Column(String, nullable=True)
    virt_role = Column(String, nullable=True)
    subsystems = Column(Text, nullable=False, default="[]", server_default="[]")  # JSON list
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())


class MonitorTemplateSuggestionDismissal(Base):
    """A suggested standard template an admin ignored on one server, by built-in
    slug, so it is not suggested there again."""

    __tablename__ = "monitor_template_suggestion_dismissals"
    __table_args__ = (
        UniqueConstraint("server_id", "builtin_slug", name="uq_suggestion_dismissal_server_slug"),
    )

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=False, index=True)
    builtin_slug = Column(String, nullable=False)
    dismissed_at = Column(DateTime, server_default=utc_now_sql())


_CREDENTIAL_REF = re.compile(CREDENTIAL_REF_PATTERN)


class MonitorDiscovery(Base):
    """What a server's agent last found on its host (services, containers, units,
    listening ports, markers) and when it looks again. One row per server.

    ``credentials`` holds references only (``<module>/<instance>/<slot>`` → whether the
    agent has the secret); the secrets themselves stay on the host.
    """

    __tablename__ = "monitor_discovery"

    server_id = Column(String, primary_key=True)
    scanned_at = Column(DateTime, nullable=True)
    next_scan_at = Column(DateTime, nullable=True)
    # Set by "scan now": the next plan asks the agent for a discovery regardless of
    # next_scan_at.
    scan_requested_at = Column(DateTime, nullable=True)
    inventory = Column(Text, nullable=False, default="{}", server_default="{}")  # JSON
    credentials = Column(Text, nullable=False, default="{}", server_default="{}")  # JSON
    updated_at = Column(DateTime, server_default=utc_now_sql(), onupdate=utc_now_sql())

    @validates("credentials")
    def _check_credentials(self, _key: str, value: str) -> str:
        # The column is free text to the database; a value of another form would reach the
        # findings API, which reads it as {ref: true}.
        refs = json.loads(value)
        if not isinstance(refs, dict) or not all(
            present is True
            and isinstance(ref, str)
            and len(ref) <= CREDENTIAL_REF_MAX
            and _CREDENTIAL_REF.fullmatch(ref)
            for ref, present in refs.items()
        ):
            raise ValueError("credentials holds {<credential ref>: true} only")
        return value


class MonitorFinding(Base):
    """One entry of the discovery inbox: a catalog module whose instance appeared,
    changed or went away on a server, until the admin adopts or dismisses it."""

    __tablename__ = "monitor_findings"
    __table_args__ = (
        UniqueConstraint(
            "server_id", "module_id", "instance_key", name="uq_finding_server_module_instance"
        ),
    )

    id = Column(String, primary_key=True)
    server_id = Column(String, nullable=False, index=True)
    module_id = Column(String, nullable=False)
    instance_key = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # new | changed | gone
    status = Column(String, nullable=False, default="open", server_default="open")
    summary = Column(Text, nullable=False, default="{}", server_default="{}")  # JSON
    catalog_version = Column(String, nullable=False)
    first_seen = Column(DateTime, nullable=False, server_default=utc_now_sql())
    last_seen = Column(DateTime, nullable=False, server_default=utc_now_sql())
    decided_at = Column(DateTime, nullable=True)


class MonitorServiceInventory(Base):
    """The full service inventory a server's agent last reported (systemd units,
    Windows services) and whether its agent sends the error lines of failed
    services. One row per server; the switch can exist before the first report."""

    __tablename__ = "monitor_service_inventory"

    server_id = Column(String, primary_key=True)
    reported_at = Column(DateTime, nullable=True)
    services = Column(Text, nullable=False, default="[]", server_default="[]")  # JSON list
    log_lines = Column(Boolean, nullable=False, default=True, server_default=true())


class MonitorServiceLog(Base):
    """The redacted error lines of one failed service, kept while the unit stays
    failed. Shown in the desktop only: never in a check's text, details, history
    or an alert."""

    __tablename__ = "monitor_service_logs"

    server_id = Column(String, primary_key=True)
    unit = Column(String, primary_key=True)
    since = Column(DateTime, nullable=True)
    collected_at = Column(DateTime, nullable=False, server_default=utc_now_sql())
    lines = Column(Text, nullable=False, default="[]", server_default="[]")  # JSON list
