# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check CRUD, status dashboard and metrics."""

from __future__ import annotations

import json
import logging
import math
import time
import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from ah_common.pagination import paginate
from app.alerter import emit_to_hub, muted_reasons
from app.bell_catch_up import closed_message
from app.catalog.model import Rule, rule_key
from app.check_configs import (
    CENTRAL_PAIR_SENSORS,
    CENTRAL_SENSORS,
    ProbeConfig,
    validate_check_config,
)
from app.check_switch import BELL_PROBLEMS, end_skips, send_all_clear, start_check, stop_check
from app.check_types import PUSH_ONLY_TYPES, VALID_CHECK_TYPES
from app.checkers.smart import smart_baseline
from app.core.actor import Actor, request_actor
from app.core.auth import require_internal
from app.core.bounds import Offset
from app.core.database import get_db
from app.core.time import iso_utc, utcnow_naive
from app.core.victoria import escape_label_value, victoria
from app.exception_scope import (
    KIND_OF_TYPE,
    NOT_RATED,
    OBJECT_KINDS,
    Muting,
    check_runs,
    composed_config,
    load_list_exceptions,
    load_muting,
    load_no_rating,
    load_skips,
    reads_list,
    runs,
    split_list,
)
from app.history import (
    build_series,
    compare_query,
    compare_servers,
    history_queries,
    history_window,
    server_events,
    server_maintenance,
    server_thresholds,
)
from app.models import (
    MonitorAgentKey,
    MonitorAgentLiveness,
    MonitorCheck,
    MonitorException,
    MonitorServiceInventory,
    MonitorServiceLog,
    MonitorState,
)
from app.module_sync import mark_module_overrides, tombstone_module_check
from app.rule_layer import overrides_from, read_layer, store_layer
from app.scheduler import add_check, interval_timedelta, remove_check
from app.schemas import (
    VALID_INTERVALS,
    VALID_SEVERITIES,
    CheckCreate,
    CheckMetricsOut,
    CheckRulesInput,
    CheckRulesOut,
    CheckUpdate,
    MonitorCheckOut,
    MonitorCheckStatusOut,
    ServerCompareOut,
    ServerCostsOut,
    ServerHistoryOut,
    ServiceInventoryOut,
    ServiceOptionsIn,
    StatusSummaryOut,
)
from app.template_sync import (
    holds_after_substitution,
    mark_overrides,
    resolve_template_check,
    tombstone_check,
)

# Moved to core/victoria.py (shared with the forecast checker); alias kept so
# the existing call sites and tests stay untouched.
_escape_label = escape_label_value


def _serialize_with_states(db: Session, checks: list[MonitorCheck]) -> list[dict]:
    """Serialize checks with their current state, batch-loading the states with a
    single in_ query. Shared by the three check-listing endpoints."""
    check_ids = [c.id for c in checks]
    states = (
        {
            s.check_id: s
            # object_values holds every object of a check and no listing shows it (R-1956).
            for s in db.query(MonitorState)
            .options(defer(MonitorState.object_values))
            .filter(MonitorState.check_id.in_(check_ids))
            .all()
        }
        if check_ids
        else {}
    )
    skips = load_skips(db)
    lists = load_list_exceptions(db, check_ids)
    now = utcnow_naive()
    muting = load_muting(db, now)
    rows = []
    for c in checks:
        row = c.to_dict(state=states.get(c.id), running=c.enabled is True and c.id not in skips)
        row["config"] = composed_config(c.check_type, row["config"], lists.get(c.id, []))
        rows.append(_shown(row, c, states.get(c.id), muting, now))
    return rows


def _shown(row: dict, check: MonitorCheck, state, muting: Muting, now: datetime) -> dict:
    """The check as it is shown: ok with its values, not its rating, while an exception keeps
    it from being rated (R-1903). The stored state goes on being rated: conditions, the
    host-down signal and the first report after the exception read it. One that does not run
    shows the state it stopped with."""
    if state is None or not row["enabled"]:
        return row
    exc = muting.over(check.id, check.check_type, check.server_id, now)
    if exc is not None and exc.effect == "no_rating":
        since = max(state.since, exc.created_at) if exc.created_at else state.since
        row["state"].update(status="ok", since=iso_utc(since), failCount=0, message=NOT_RATED)
    return row


def _check_out(db: Session, check: MonitorCheck, state, *, running: bool) -> dict:
    """One check as the API answers it: its lists composed with the exceptions (R-1637)."""
    row = check.to_dict(state=state, running=running)
    row["config"] = composed_config(check.check_type, row["config"], load_no_rating(db, check.id))
    now = utcnow_naive()
    return _shown(row, check, state, load_muting(db, now), now)


def _end(rows: list[MonitorException], actor: Actor) -> None:
    now = utcnow_naive()
    for row in rows:
        row.ended_at, row.ended_by, row.ended_by_id = now, actor.name, actor.id


def _store_list(db: Session, check: MonitorCheck, config, actor: Actor, before=None):
    """The config to store for one sent with the list of the check's type (R-1637),
    split by split_list: a new pattern becomes a no_rating exception with the actor,
    and one in force that the list leaves out ends. Without the list the config is
    stored as sent and the exceptions stay. A service check whose config ``before`` read
    the list and the new one does not has left the auto mode: its exceptions in force go
    back into the list, so what was ignored there silences no service the list mode names."""
    kind = KIND_OF_TYPE.get(check.check_type)
    if kind is None or not isinstance(config, dict):
        return config
    left_auto = reads_list(kind, before) and not reads_list(kind, config)
    if not left_auto and OBJECT_KINDS[kind].list_key not in config:
        return config
    standing = [x for x in load_no_rating(db, check.id) if x.object_kind == kind]
    if left_auto:
        if OBJECT_KINDS[kind].list_key not in config:
            config = composed_config(check.check_type, config, standing)
        _end(standing, actor)
        standing = []
    values = resolve_template_check(db, check)
    template = values["config"] if values and isinstance(values.get("config"), dict) else None
    stored, patterns, left = split_list(kind, config, template, standing)
    for pattern in patterns:
        db.add(
            MonitorException(
                id=str(uuid.uuid4()),
                scope_kind="object",
                check_id=check.id,
                server_id=check.server_id,
                object_kind=kind,
                object_pattern=pattern,
                effect="no_rating",
                duration_kind="permanent",
                origin="api",
                created_by=actor.name,
                created_by_id=actor.id,
            )
        )
    _end(left, actor)
    return stored


def _serialize_status(db: Session, checks: list[MonitorCheck]) -> list[dict]:
    """The check listing of the status routes: with state and why its notifications
    are muted, so the desktop can show a suppressed problem as suppressed (R-1225)."""
    reasons = muted_reasons(db, checks, utcnow_naive())
    rows = _serialize_with_states(db, checks)
    for row in rows:
        row["mutedReason"] = reasons[row["id"]]
    return rows


def _schedule(db: Session, check: MonitorCheck) -> None:
    """Brings the running scheduler in line with a committed check."""
    if check_runs(db, check):
        add_check(check.id, check.interval, check.check_type)
    else:
        remove_check(check.id)


def _start(db: Session, check: MonitorCheck, actor: Actor) -> None:
    """Switches the check on. The switch ends the check's own skip only: one with a duration
    or a wider one that holds the check now (R-1903) is a 409 that names it."""
    if check.skipped_by is not None:
        detail = "An exception keeps the check from running"
        skip = db.get(MonitorException, check.skipped_by)
        if skip is not None:
            on = {"check": "this check", "server": "its server"}.get(
                skip.scope_kind, f"{skip.scope_kind.replace('_', ' ')} {skip.scope_value}"
            )
            detail = f"An exception on {on} keeps the check from running"
            detail += f": {skip.reason}" if skip.reason else ""
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    start_check(db, check, actor)


def _same_config(a, b) -> bool:
    """== on parsed JSON, except that a bool never equals a number: 0 == False would
    let a 0 sent for a stored false count as unchanged and skip the strict boundary.
    Numbers still compare by value (26 == 26.0)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_config(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_config(x, y) for x, y in zip(a, b))
    return a == b


# The parts of a probe config that say what the agent measures and where. Only a module
# of the catalog sets them; the API leaves rules, interval and timeout to the admin.
_PROBE_MEASURE = ("sensor", "target", "params", "fields", "credential", "test_object", "when")


def _probe_measure(config) -> dict | None:
    """The measuring parts of a probe config, missing ones at their default; None for a
    config of another form."""
    if not isinstance(config, dict):
        return None
    out = {}
    for key in _PROBE_MEASURE:
        field = ProbeConfig.model_fields[key]
        out[key] = config.get(key, None if field.is_required() else field.get_default())
    return out


def _central_refused(db: Session, check_type, config, interval, server_id) -> str | None:
    """Why a central check with these effective values is refused, or None (R-1224).

    The interval must not be shorter than the sensor allows (the targets are other
    people's services), and a partner must be an agent probe of the same server
    whose sensor sees the same service.
    """
    if check_type != "central" or not isinstance(config, dict):
        return None
    name = config.get("sensor")
    sensor = CENTRAL_SENSORS.get(name) if isinstance(name, str) else None
    if sensor is None:
        # The config schema refuses an unknown sensor; a stored one stays editable and
        # the checker reports it.
        return None
    period = interval_timedelta(interval)
    if period is not None and period < interval_timedelta(sensor.min_interval):
        return f"Interval too short for sensor {name}: at least {sensor.min_interval}"
    pair_id = config.get("pair_check_id")
    if pair_id is None:
        return None
    pair = None
    if isinstance(pair_id, str) and server_id is not None:
        pair = (
            db.query(MonitorCheck)
            .filter(
                MonitorCheck.id == pair_id,
                MonitorCheck.check_type == "probe",
                MonitorCheck.server_id == server_id,
            )
            .first()
        )
    if pair is None:
        return "pair_check_id must name a probe check of the same server"
    try:
        pair_config = json.loads(pair.config) if pair.config else None
    except (json.JSONDecodeError, TypeError):
        pair_config = None
    pair_config = pair_config if isinstance(pair_config, dict) else {}
    pair_sensor = pair_config.get("sensor")
    # A stored list or dict as sensor would make the set lookup raise.
    if not isinstance(pair_sensor, str) or pair_sensor not in CENTRAL_PAIR_SENSORS:
        return "pair_check_id must name a probe check with sensor " + ", ".join(
            sorted(CENTRAL_PAIR_SENSORS)
        )
    if pair_sensor != "certfile":
        return None
    # The file's date only means something next to the certificate the sensor tls
    # fetches, and the probe keeps it only as a field it stores; without either the
    # partner would never tell anything.
    if name != "tls":
        return "pair_check_id may name a certfile probe only for the sensor tls"
    fields = pair_config.get("fields")
    if not isinstance(fields, list) or "not_after" not in fields:
        return "pair_check_id must name a certfile probe that stores the field not_after"
    return None


def _probe_change_refused(check: MonitorCheck, data: CheckUpdate, sent: set[str]) -> str | None:
    """Why the update would make, unmake or re-aim a probe check, or None. A probe check
    comes only from a module of the catalog (R-1252)."""
    if "check_type" in sent and (data.check_type == "probe") != (check.check_type == "probe"):
        return "A check becomes or stops being a probe only through a module of the catalog"
    if check.check_type != "probe":
        return None
    if "server_id" in sent and data.server_id != check.server_id:
        return "A probe check stays on the server of its module"
    if "config" in sent:
        try:
            stored = json.loads(check.config) if check.config else {}
        except (json.JSONDecodeError, TypeError):
            stored = None
        new, old = _probe_measure(data.config), _probe_measure(stored)
        if new is None or old is None or not _same_config(new, old):
            return (
                "Only rules, interval_s and timeout_s of a probe config can be changed; "
                "its module sets the rest"
            )
    return None


def _module_central_refused(check: MonitorCheck, data: CheckUpdate, sent: set[str]) -> str | None:
    """Why the update would move a module's central check off what its module bound it to,
    or None: its server, sensor and host (the vhost's name) come from the module (R-1501)."""
    if check.check_type != "central" or check.module_id is None:
        return None
    if "check_type" in sent and data.check_type != "central":
        return "A central check of a module stays central"
    if "server_id" in sent and data.server_id != check.server_id:
        return "A central check of a module stays on the server of its module"
    if "config" in sent:
        try:
            stored = json.loads(check.config) if check.config else {}
        except (json.JSONDecodeError, TypeError):
            stored = {}
        new = data.config if isinstance(data.config, dict) else {}
        stored = stored if isinstance(stored, dict) else {}
        if any(new.get(part) != stored.get(part) for part in ("sensor", "host")):
            return "The sensor and host of a module's central check come from its module"
    return None


logger = logging.getLogger(__name__)
router = APIRouter()

# Type-specific metrics written to VictoriaMetrics.
# VictoriaMetrics appends '_value' to InfluxDB line protocol metrics
# (measurement + '_' + field_key), hence the suffix here.
CHECK_TYPE_METRICS: dict[str, list[str]] = {
    "ping": ["monitor_check_duration_ms_value", "monitor_ping_rtt_ms_value"],
    "tcp": ["monitor_check_duration_ms_value", "monitor_tcp_connect_ms_value"],
    "http": [
        "monitor_check_duration_ms_value",
        "monitor_http_response_ms_value",
        "monitor_http_status_code_value",
    ],
    "agent_ping": ["monitor_agent_last_seen_seconds_value"],
    "agent_resources": ["monitor_agent_cpu_percent_value", "monitor_agent_memory_percent_value"],
    "service_process": [
        "monitor_services_failed_value",
        "monitor_services_enabled_inactive_value",
        "monitor_services_down_value",
        "monitor_services_up_value",
    ],
    "proxmox_backup": [
        "monitor_proxmox_backup_ok_value",
        "monitor_proxmox_backup_missing_value",
        "monitor_proxmox_backup_outdated_value",
        "monitor_proxmox_backup_excluded_value",
        "monitor_proxmox_backup_stopped_value",
    ],
    "zfs_health": [],  # dynamic: monitor_zfs_capacity_{pool}_value
    "docker_health": [
        "monitor_docker_ok_value",
        "monitor_docker_critical_value",
        "monitor_docker_warning_value",
    ],
    "smart_health": [
        "monitor_smart_disks_ok_value",
        "monitor_smart_disks_warning_value",
        "monitor_smart_disks_critical_value",
    ],
    "disk_forecast": [
        "monitor_check_duration_ms_value",
        "monitor_disk_forecast_min_hours_value",
    ],
    # No measured values, only the status timeline; without the entry the fallback would
    # ask for monitor_check_duration_ms, which the push path does not write for it.
    "system_state": [],
    # Likewise: the values of a probe stay in its details; only the status timeline is drawn.
    "probe": [],
    "central": [
        "monitor_check_duration_ms_value",
        "monitor_days_left_value",
        "monitor_lifetime_pct_value",
        "monitor_resolvers_agree_value",
        "monitor_listed_count_value",
    ],
}

# Check types with dynamic metric names (regex query)
_DYNAMIC_METRIC_PATTERNS: dict[str, str] = {
    "zfs_health": "monitor_zfs_capacity_.*_value",
    "agent_resources": "monitor_agent_(disk_percent|temp).*_value",
    "smart_health": "monitor_smart_(temp|reallocated|pending)_.*_value",
}


# ---------------------------------------------------------------------------
# Check CRUD
# ---------------------------------------------------------------------------


@router.get(
    "/checks",
    response_model=list[MonitorCheckOut],
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def list_checks(
    response: Response,
    server_id: str | None = Query(None),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
    db: Session = Depends(get_db),
):
    """Lists all checks, optionally filtered by server_id."""
    q = db.query(MonitorCheck)
    if server_id:
        q = q.filter(MonitorCheck.server_id == server_id)
    checks = paginate(q.order_by(MonitorCheck.name, MonitorCheck.id), response, limit, offset).all()

    return _serialize_with_states(db, checks)


@router.post(
    "/checks",
    status_code=status.HTTP_201_CREATED,
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def create_check(
    data: CheckCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Creates a new check and registers it in the scheduler."""
    if data.check_type not in VALID_CHECK_TYPES:
        raise HTTPException(
            400, f"Invalid check_type. Allowed: {', '.join(sorted(VALID_CHECK_TYPES))}"
        )
    if data.interval not in VALID_INTERVALS:
        raise HTTPException(400, f"Invalid interval. Allowed: {', '.join(sorted(VALID_INTERVALS))}")
    if data.severity not in VALID_SEVERITIES:
        raise HTTPException(
            400, f"Invalid severity. Allowed: {', '.join(sorted(VALID_SEVERITIES))}"
        )
    interval = data.interval
    if data.check_type == "central" and "interval" not in data.model_fields_set:
        # The general default (5m) is shorter than most sensors allow.
        interval = CENTRAL_SENSORS[data.config["sensor"]].default_interval
    if refused := _central_refused(db, data.check_type, data.config, interval, data.server_id):
        raise HTTPException(400, refused)

    check = MonitorCheck(
        id=str(uuid.uuid4()),
        server_id=data.server_id,
        name=data.name,
        description=data.description,
        check_type=data.check_type,
        config=json.dumps(data.config),
        # The admin's off is a skip (R-1637), the column is the system's switch.
        enabled=True,
        interval=interval,
        severity=data.severity,
        consecutive_fails=data.consecutive_fails,
        consecutive_oks=data.consecutive_oks,
    )
    db.add(check)
    check.config = json.dumps(_store_list(db, check, data.config, actor))

    state = MonitorState(check_id=check.id, status="pending")
    db.add(state)
    if not data.enabled:
        # A new check owes the bell nothing.
        stop_check(db, check, actor)

    db.commit()
    db.refresh(check)

    _schedule(db, check)

    return _check_out(db, check, state, running=data.enabled)


@router.get(
    "/checks/{check_id}",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def get_check(check_id: str, db: Session = Depends(get_db)):
    """Returns a single check with its state."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")
    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    return _check_out(db, check, state, running=check_runs(db, check))


@router.put(
    "/checks/{check_id}",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def update_check(
    check_id: str,
    data: CheckUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Updates a check."""
    check = (
        db.query(MonitorCheck)
        .filter(MonitorCheck.id == check_id)
        .with_for_update(key_share=True)
        .first()
    )
    if not check:
        raise HTTPException(404, "Check not found")

    sent = data.model_fields_set
    if "check_type" in sent and data.check_type not in VALID_CHECK_TYPES:
        raise HTTPException(400, "Invalid check_type")
    if "interval" in sent and data.interval not in VALID_INTERVALS:
        raise HTTPException(400, "Invalid interval")
    if "severity" in sent and data.severity not in VALID_SEVERITIES:
        raise HTTPException(400, "Invalid severity")
    if refused := _probe_change_refused(check, data, sent) or _module_central_refused(
        check, data, sent
    ):
        raise HTTPException(422, refused)

    # Validate the effective (type, config) pair whenever either changes — a
    # type switch that keeps the old config must fail here, not surface as a
    # permanently-unknown check at runtime (see app/check_configs.py). The
    # schema can't do this: CheckUpdate doesn't know the stored type.
    unchanged = False
    if "config" in sent or "check_type" in sent:
        effective_type = data.check_type if "check_type" in sent else check.check_type
        if "config" in sent:
            effective_config = data.config
        else:
            try:
                effective_config = json.loads(check.config) if check.config else {}
            except (json.JSONDecodeError, TypeError):
                effective_config = {}
        try:
            stored_config = json.loads(check.config) if check.config else {}
        except (json.JSONDecodeError, TypeError):
            stored_config = None
        # A round-tripped, UNCHANGED config skips the strict boundary: the UI
        # resends the stored config on every edit, so re-validating it would
        # make a legacy check with a formerly-valid extra key permanently
        # uneditable (interval/severity edits included). Any actual config or
        # type change still validates strictly (T40). Unchanged is the config as GET
        # shows it, with the lists composed (R-1637).
        unchanged = (
            effective_type == check.check_type
            and stored_config is not None
            and _same_config(
                effective_config,
                composed_config(check.check_type, stored_config, load_no_rating(db, check.id)),
            )
        )
        if not unchanged:
            try:
                validate_check_config(effective_type, effective_config)
            except ValueError as exc:
                raise HTTPException(422, str(exc))

    if sent & {"check_type", "config", "interval", "server_id"}:
        if "config" in sent:
            central_config = data.config
        else:
            try:
                central_config = json.loads(check.config) if check.config else {}
            except (json.JSONDecodeError, TypeError):
                central_config = None
        if refused := _central_refused(
            db,
            data.check_type if "check_type" in sent else check.check_type,
            central_config,
            data.interval if "interval" in sent else check.interval,
            data.server_id if "server_id" in sent else check.server_id,
        ):
            raise HTTPException(400, refused)

    # Changed rules of a module's probe check become overrides over its catalog rules, so a
    # catalog update keeps them (R-1638); rules sent back unchanged keep the overrides.
    layer = read_layer(check) if "config" in sent else None
    if layer is not None:
        rules = data.config.get("rules", [])
        if _same_config(rules, _stored_rules(check)):
            overrides = layer["overrides"]
        else:
            overrides, why = overrides_from(layer["catalog"], rules)
            if overrides is None:
                raise HTTPException(
                    422,
                    f"This change to the rules cannot be kept across catalog updates ({why}); "
                    f"change them with PUT /checks/{check_id}/rules",
                )

    old_config, old_server, old_fails = check.config, check.server_id, check.consecutive_fails
    left_kind = KIND_OF_TYPE.get(check.check_type)
    for field in [
        "server_id",
        "name",
        "description",
        "check_type",
        "interval",
        "severity",
        "consecutive_fails",
        "consecutive_oks",
    ]:
        if field in sent:
            setattr(check, field, getattr(data, field))
    if check.server_id != old_server:
        # Its exceptions carry the check's server for listing and cleanup: left behind,
        # the cleanup of the old server would end the moved check's skip and lists.
        db.query(MonitorException).filter(MonitorException.check_id == check.id).update(
            {"server_id": check.server_id}, synchronize_session=False
        )
    if left_kind is not None and KIND_OF_TYPE.get(check.check_type) != left_kind:
        # Its list went with the type: kept, the exceptions would hold again once the check
        # comes back, on services its list mode names (R-2630).
        _end([x for x in load_no_rating(db, check.id) if x.object_kind == left_kind], actor)
    config = data.config
    if "config" in sent:
        # Sent back as read, the stored config stays: its lists hold the exceptions too.
        config = (
            stored_config
            if unchanged
            else _store_list(db, check, data.config, actor, stored_config)
        )
        check.config = json.dumps(config)
    if layer is not None:
        store_layer(check, layer["catalog"], overrides, layer["conflicts"])
    # enabled is the admin's switch, a skip (R-1637), no field to compare with the template;
    # the config compares as stored, without the exceptions.
    mark_overrides(
        db,
        check,
        {f: config if f == "config" else getattr(data, f) for f in sent - {"enabled"}},
    )
    mark_module_overrides(
        check,
        old_config=old_config if "config" in sent else None,
        old_fails=old_fails if "consecutive_fails" in sent else None,
    )
    clear = None
    # An explicit null leaves the switch as it is, like a key left out.
    if "enabled" in sent and data.enabled is not None and data.enabled != check_runs(db, check):
        if data.enabled:
            _start(db, check, actor)
        else:
            clear = stop_check(db, check, actor)

    # What this update left, read under the row lock as toggle_check does.
    db.flush()
    running = check_runs(db, check)
    db.commit()
    db.refresh(check)

    _schedule(db, check)

    if clear is not None:
        background_tasks.add_task(send_all_clear, clear)
    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    return _check_out(db, check, state, running=running)


def _stored_rules(check: MonitorCheck) -> list:
    try:
        config = json.loads(check.config) if check.config else {}
    except (TypeError, ValueError):
        return []
    rules = config.get("rules") if isinstance(config, dict) else None
    return rules if isinstance(rules, list) else []


def _rules_check(db: Session, check_id: str, *, lock: bool = False) -> MonitorCheck:
    """The module probe check whose catalog rules the request is about; with lock, held FOR
    NO KEY UPDATE like adopting holds it, so neither writes over the other's layer."""
    query = db.query(MonitorCheck).filter(MonitorCheck.id == check_id)
    check = (query.with_for_update(key_share=True) if lock else query).first()
    if check is None:
        raise HTTPException(404, "Check not found")
    if check.module_id is None or check.check_type != "probe":
        raise HTTPException(404, "This check has no catalog rules")
    return check


def _rules_out(check: MonitorCheck) -> dict:
    layer = read_layer(check)
    return {
        "checkId": check.id,
        "frozen": layer is None,
        **(layer or {"catalog": [], "overrides": {}, "conflicts": []}),
        "effective": _stored_rules(check),
    }


@router.get(
    "/checks/{check_id}/rules",
    response_model=CheckRulesOut,
    dependencies=[Depends(require_internal)],
)
def get_check_rules(check_id: str, db: Session = Depends(get_db)):
    """The catalog rules of a module's probe check, the admin's overrides over them, the
    rules it rates with and the conflicts of the last catalog update. A check whose rules
    the admin changed before the rule layer is frozen: its rules stay as they are and only
    effective is filled."""
    return _rules_out(_rules_check(db, check_id))


@router.put(
    "/checks/{check_id}/rules",
    response_model=CheckRulesOut,
    dependencies=[Depends(require_internal)],
)
def put_check_rules(check_id: str, data: CheckRulesInput, db: Session = Depends(get_db)):
    """Replaces the admin's overrides over the catalog rules of a module's probe check, by
    rule key; a part left out is the catalog's, an empty map gives the catalog's rules back.
    The conflicts of the last catalog update stay. 409 for a frozen check."""
    check = _rules_check(db, check_id, lock=True)
    layer = read_layer(check)
    if layer is None:
        raise HTTPException(
            409,
            "This check's rules predate the rule layer and stay as they are; "
            "change them with PUT /checks/{id}",
        )
    keys = {rule_key(Rule.model_validate(rule)) for rule in layer["catalog"]}
    if unknown := sorted(set(data.overrides) - keys):
        raise HTTPException(422, f"No catalog rule of this check has the key {unknown[0]!r}")
    overrides = {key: part.model_dump(exclude_unset=True) for key, part in data.overrides.items()}
    try:
        store_layer(check, layer["catalog"], overrides, layer["conflicts"])
    except ValueError as exc:
        raise HTTPException(422, f"The overrides do not fit the catalog rules: {exc}")
    db.commit()
    db.refresh(check)
    return _rules_out(check)


@router.delete(
    "/checks/{check_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_internal)],
)
def delete_check(check_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Deletes a check. A template check stays deleted on the next template sync."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")

    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    shown = state.hub_status if state is not None and state.hub_status in BELL_PROBLEMS else None
    # The row is gone after the commit: what the all-clear needs is taken now.
    gone = SimpleNamespace(id=check.id, name=check.name, server_id=check.server_id)
    msg = closed_message(check, "deleted")
    tombstone_check(db, check)
    # A module check stays deleted on the next adopt and catalog sync, too.
    tombstone_module_check(db, check)
    db.delete(check)
    db.commit()
    # Only now: if the commit fails, the check stays and its job must keep running.
    remove_check(check_id)
    # No later run sends the all-clear of the alarm the bell shows (R-1571). The
    # catch-up job cannot repeat it either: the row is gone (until the outbox R-1561).
    # It goes after the answer: a hub that does not answer must not hold it up (R-1660).
    if shown is not None:
        background_tasks.add_task(_all_clear_deleted, gone, shown, msg)


def _all_clear_deleted(gone: SimpleNamespace, shown: str, msg: dict) -> None:
    if not emit_to_hub(gone, shown, "ok", msg, severity=shown):
        logger.warning(
            "Check %s deleted: the hub did not take its all-clear, the incident stays open",
            gone.id,
        )


@router.post(
    "/checks/{check_id}/toggle",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def toggle_check(
    check_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Enables/disables a check."""
    # Locked: a parallel toggle waits and then sees this one's skip (R-2137).
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).with_for_update().first()
    if not check:
        raise HTTPException(404, "Check not found")

    clear = None
    if check_runs(db, check):
        clear = stop_check(db, check, actor)
    else:
        _start(db, check, actor)
    # What this toggle did, read under the row lock: after the commit a later one may be in.
    db.flush()
    running = check_runs(db, check)
    db.commit()

    _schedule(db, check)

    if clear is not None:
        background_tasks.add_task(send_all_clear, clear)
    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    return _check_out(db, check, state, running=running)


@router.post(
    "/checks/{check_id}/reset",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def reset_check(
    check_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(request_actor),
):
    """Drops the user's changes to a template check: every template field gets
    the template's value again."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")
    if not check.template_id or not check.template_def_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Check was not created by a template")
    template_values = resolve_template_check(db, check)
    if template_values is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The check's template no longer defines it for this server"
        )
    if not holds_after_substitution(template_values, check.server_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The template's values for this server do not form a valid check",
        )

    for field, value in template_values.items():
        setattr(check, field, json.dumps(value) if field == "config" else value)
    check.overridden_fields = "[]"
    # The admin's off went with the template's enabled before it became a skip (R-1637),
    # the own list entries with its config.
    end_skips(db, check, actor)
    _end(load_no_rating(db, check.id), actor)
    db.commit()
    db.refresh(check)

    _schedule(db, check)

    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    return _check_out(db, check, state, running=check_runs(db, check))


@router.post(
    "/checks/{check_id}/run",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def run_check_now(check_id: str, db: Session = Depends(get_db)):
    """Runs a check immediately (manual trigger)."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")

    # execute_check bails out silently for both cases (the enabled filter and the
    # push-only return). Without this guard the endpoint still answered 200 with an
    # unchanged state — indistinguishable from "ran, nothing changed".
    if check.check_type in PUSH_ONLY_TYPES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Check type '{check.check_type}' is evaluated only from the agent push "
            "and cannot be triggered manually",
        )
    if not check_runs(db, check):
        raise HTTPException(status.HTTP_409_CONFLICT, "Check is disabled")

    from app.check_engine import execute_check

    # The run takes up to the check's timeout and execute_check opens its own session;
    # the request's connection goes back to the pool first (R-0615).
    db.rollback()
    execute_check(check_id)

    # The rollback above expired `check`; a check deleted during the run is gone now.
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")
    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    return _check_out(db, check, state, running=check_runs(db, check))


@router.post(
    "/checks/{check_id}/rebaseline",
    response_model=MonitorCheckOut,
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def rebaseline_check(check_id: str, db: Session = Depends(get_db)):
    """Forgets the addresses a central dns check has learned, or takes the lifetime error counters a smart_health check last read as the baseline it rates the rise over."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")
    try:
        config = json.loads(check.config) if check.config else None
    except (json.JSONDecodeError, TypeError):
        config = None
    smart = check.check_type == "smart_health"
    if not smart and (
        check.check_type != "central"
        or not isinstance(config, dict)
        or config.get("sensor") != "dns"
    ):
        raise HTTPException(
            400, "Only a central check with sensor dns or a smart_health check has a baseline"
        )
    state = db.query(MonitorState).filter(MonitorState.check_id == check_id).first()
    try:
        details = json.loads(state.details) if state is not None and state.details else None
    except (json.JSONDecodeError, TypeError):
        details = None
    if smart:
        # The next report rates only a rise over these values (R-2145); its status follows then.
        if isinstance(details, dict) and isinstance(details.get("disks"), list):
            details["baseline"] = smart_baseline(details["disks"])
            state.details = json.dumps(details)
            db.commit()
        return _check_out(db, check, state, running=check_runs(db, check))
    # A run in progress may still write the old baseline back; the next call removes it.
    if isinstance(details, dict) and "baseline" in details:
        del details["baseline"]
        state.details = json.dumps(details)
        db.commit()
    return _check_out(db, check, state, running=check_runs(db, check))


# ---------------------------------------------------------------------------
# Status / Dashboard
# ---------------------------------------------------------------------------


@router.get(
    "/status",
    response_model=list[MonitorCheckStatusOut],
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def get_all_status(
    response: Response,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
    db: Session = Depends(get_db),
):
    """Returns all check states for the dashboard."""
    query = db.query(MonitorCheck).order_by(MonitorCheck.name, MonitorCheck.id)
    checks = paginate(query, response, limit, offset).all()
    return _serialize_status(db, checks)


@router.get(
    "/status/server/{server_id}",
    response_model=list[MonitorCheckStatusOut],
    response_model_exclude_unset=True,
    dependencies=[Depends(require_internal)],
)
def get_server_status(
    server_id: str,
    response: Response,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: Annotated[Offset, Query()] = 0,
    db: Session = Depends(get_db),
):
    """Returns check states for a specific server."""
    query = (
        db.query(MonitorCheck)
        .filter(MonitorCheck.server_id == server_id)
        .order_by(MonitorCheck.name, MonitorCheck.id)
    )
    return _serialize_status(db, paginate(query, response, limit, offset).all())


def _known_server(db: Session, server_id: str) -> bool:
    """Whether the service knows the server: its agent holds a key or has reported, or its
    switch was set. Anything else is a mistyped or a deleted server, for which a PUT must
    not leave a row behind that no cleanup would remove."""
    return (
        db.get(MonitorAgentLiveness, server_id) is not None
        or db.get(MonitorServiceInventory, server_id) is not None
        or db.query(MonitorAgentKey.id).filter(MonitorAgentKey.server_id == server_id).first()
        is not None
    )


def _services_out(db: Session, server_id: str, row: MonitorServiceInventory | None) -> dict:
    log_lines = row is None or row.log_lines is not False
    # Lines stored while the switch is off are not shown: a report for a server without an
    # inventory row yet has no row to lock (store_service_report), and its successor
    # deletes them.
    logs = (
        db.query(MonitorServiceLog)
        .filter(MonitorServiceLog.server_id == server_id)
        .order_by(MonitorServiceLog.unit)
        .all()
        if log_lines
        else []
    )
    return {
        "serverId": server_id,
        "reportedAt": iso_utc(row.reported_at) if row is not None else None,
        "logLines": log_lines,
        "services": json.loads(row.services) if row is not None else [],
        "logs": {
            log.unit: {
                "since": iso_utc(log.since),
                "collectedAt": iso_utc(log.collected_at),
                "lines": json.loads(log.lines),
            }
            for log in logs
        },
    }


@router.get(
    "/status/server/{server_id}/services",
    response_model=ServiceInventoryOut,
    dependencies=[Depends(require_internal)],
)
def get_server_services(server_id: str, db: Session = Depends(get_db)):
    """The services the server's agent last reported, the switch for their error lines
    and the redacted error lines of the failed ones."""
    if not _known_server(db, server_id):
        raise HTTPException(404, "Server not found")
    return _services_out(db, server_id, db.get(MonitorServiceInventory, server_id))


@router.put(
    "/status/server/{server_id}/services/options",
    response_model=ServiceInventoryOut,
    dependencies=[Depends(require_internal)],
)
def set_server_service_options(
    server_id: str, data: ServiceOptionsIn, db: Session = Depends(get_db)
):
    """Switches the error lines of failed services on or off for the server. Off deletes
    the stored lines at once; the agent learns it with its next plan."""
    if not _known_server(db, server_id):
        raise HTTPException(404, "Server not found")
    # Locked like store_service_report: a report in flight finishes before the lines go.
    row = db.get(MonitorServiceInventory, server_id, with_for_update=True)
    if row is None:
        db.add(MonitorServiceInventory(server_id=server_id, log_lines=data.log_lines))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # a report created the row meanwhile
        row = db.get(MonitorServiceInventory, server_id, with_for_update=True)
    row.log_lines = data.log_lines
    if not data.log_lines:
        db.query(MonitorServiceLog).filter(MonitorServiceLog.server_id == server_id).delete(
            synchronize_session=False
        )
    db.commit()
    return _services_out(db, server_id, row)


@router.get(
    "/status/summary", response_model=StatusSummaryOut, dependencies=[Depends(require_internal)]
)
def get_status_summary(db: Session = Depends(get_db)):
    """Summary: count per status, the newest result of an enabled check and the
    shortest interval of the enabled checks (null without one). Dict response
    (aggregate, not a list) — deliberately unpaginated."""
    # Aggregate in SQL: a GROUP BY count avoids materializing every MonitorState row (incl. the
    # message/details JSON blobs) just to tally per status — thousands of rows with large text
    # columns per dashboard poll at scale (5.21).
    enabled = runs
    unrated = load_muting(db, utcnow_naive()).unrated()
    # Only running checks: one switched off or skipped keeps its last state frozen, and
    # a critical one would stay on the dashboard for good.
    states = (
        db.query(MonitorState.status, func.count())
        .join(MonitorCheck, MonitorCheck.id == MonitorState.check_id)
        .filter(enabled)
        .group_by(MonitorState.status)
    )
    rows = states.filter(~unrated).all()
    # One an exception keeps from being rated counts as it is shown (_shown).
    rows += [("ok", count) for _, count in states.filter(unrated)]
    summary = {
        "total": 0,
        "ok": 0,
        "warning": 0,
        "critical": 0,
        "unknown": 0,
        "pending": 0,
        "info": 0,
    }
    for status_, count in rows:
        if status_ in summary:
            summary[status_] += count
        summary["total"] += count
    last_result = (
        db.query(func.max(MonitorState.last_check))
        .join(MonitorCheck, MonitorCheck.id == MonitorState.check_id)
        .filter(enabled)
        .scalar()
    )
    # interval is a string ("5m", "1h"): its SQL min() would be the lexical one, so the
    # few distinct values come back and the shortest is picked here.
    intervals = [
        interval_timedelta(interval)
        for (interval,) in db.query(MonitorCheck.interval).filter(enabled).distinct().all()
    ]
    seconds = [int(t.total_seconds()) for t in intervals if t is not None]
    summary["lastResultAt"] = iso_utc(last_result)
    summary["minIntervalS"] = min(seconds) if seconds else None
    return summary


# ---------------------------------------------------------------------------
# Metriken (VictoriaMetrics)
# ---------------------------------------------------------------------------


def _series_or_502(response: dict) -> list:
    """The series of a query_range response, or 502 if the query failed.

    query_range answers every failure with status "error" and an empty result; read as
    series, a dead VictoriaMetrics would look like "no data" (R-0636). The first failed
    query ends the request: no partial chart, no further 10 s wait."""
    if response.get("status") == "error":
        raise HTTPException(502, "Metrics store unavailable")
    return response.get("data", {}).get("result", [])


@router.get(
    "/checks/{check_id}/metrics",
    response_model=CheckMetricsOut,
    dependencies=[Depends(require_internal)],
)
def get_check_metrics(
    check_id: str,
    period: str = Query("1h", pattern="^(1h|6h|24h|7d|30d)$"),
    db: Session = Depends(get_db),
):
    """Type-specific time-series metrics + status timeline from VictoriaMetrics."""
    check = db.query(MonitorCheck).filter(MonitorCheck.id == check_id).first()
    if not check:
        raise HTTPException(404, "Check not found")
    check_type, server_id = check.check_type, check.server_id
    # Up to three query_range calls of up to 10 s each follow; the request's connection
    # goes back to the pool before them (R-0615).
    db.rollback()

    period_map = {
        "1h": ("1h", "1m"),
        "6h": ("6h", "5m"),
        "24h": ("24h", "15m"),
        "7d": ("7d", "1h"),
        "30d": ("30d", "6h"),
    }
    duration, step = period_map[period]

    all_results = []

    # agent_resources is the one type read by server: the agent push writes CPU, RAM,
    # disks and temperatures per server without check_id (routers/agent.py). Every other
    # type, push or pull, writes its values through its check result with the check's
    # labels (build_check_result_lines), so two checks of one type on one server read
    # only their own series (R-0749).
    if check_type == "agent_resources" and server_id:
        # Only the push handler's series, which carry no check_id: CPU/RAM copies the
        # checker wrote with its check labels stay in VictoriaMetrics until the retention
        # ends and would come back as a second series of the same name (R-0633).
        # label="" selects the series without that label (Prometheus semantics, probed
        # against the pinned VictoriaMetrics image).
        filter_label = f'server_id="{_escape_label(server_id)}",check_id=""'
    else:
        filter_label = f'check_id="{_escape_label(check_id)}"'

    # Query all type-specific metrics in one __name__ regex range query instead of one serial
    # query_range per metric (up to 4 for e.g. service_process/http): the calls are independent, so
    # serializing them — each with a 10s httpx timeout — is pure latency on the dashboard path (5.22).
    # PromQL/VictoriaMetrics anchors the __name__ regex fully (^(...)$), and the metric names are
    # literal [a-z_] identifiers, so the |-join matches exactly those names.
    metric_names = CHECK_TYPE_METRICS.get(check_type, ["monitor_check_duration_ms_value"])
    if metric_names:
        # zfs_health maps to an empty list (only dynamic patterns) — skip rather than fire a
        # degenerate {__name__=~""} query, matching the old loop which ran zero times.
        names = "|".join(metric_names)
        query = f'{{__name__=~"{names}",{filter_label}}}'
        result = victoria.query_range(query=query, start=f"now-{duration}", end="now", step=step)
        all_results.extend(_series_or_502(result))

    # Dynamic metrics (zfs pools, disk mounts)
    pattern = _DYNAMIC_METRIC_PATTERNS.get(check_type)
    if pattern:
        query = f'{{__name__=~"{pattern}",{filter_label}}}'
        result = victoria.query_range(query=query, start=f"now-{duration}", end="now", step=step)
        all_results.extend(_series_or_502(result))

    # Status timeline (always, with _value suffix)
    status_query = f'monitor_check_status_value{{check_id="{_escape_label(check_id)}"}}'
    status_result = victoria.query_range(
        query=status_query, start=f"now-{duration}", end="now", step=step
    )

    return {
        "checkId": check_id,
        "checkType": check_type,
        "period": period,
        "data": all_results,
        "statusHistory": _series_or_502(status_result),
    }


@router.get(
    "/status/server/{server_id}/history",
    response_model=ServerHistoryOut,
    dependencies=[Depends(require_internal)],
)
def get_server_history(
    server_id: str,
    period: str = Query("24h", pattern="^(1h|24h|7d|30d)$"),
    previous: bool = False,
    db: Session = Depends(get_db),
):
    """Resource history of one server from its agent: CPU, RAM, swap, load per CPU,
    network in/out and disks on one time grid, optionally the previous period, the warn/crit thresholds,
    the status changes of its checks and its maintenance windows."""
    start, end, step = history_window(period, time.time())
    thresholds = server_thresholds(db, server_id)
    events = server_events(db, server_id, start, end)
    maintenance = server_maintenance(db, server_id, start, end)
    # Up to six query_range calls follow; the connection goes back to the pool first.
    db.rollback()
    queries = history_queries(server_id, step)

    def period_series(shift: int) -> dict:
        results = [
            _series_or_502(
                victoria.query_range(
                    query=queries[kind],
                    start=str(start - shift),
                    end=str(end - shift),
                    step=f"{step}s",
                )
            )
            for kind in ("usage", "load", "net")
        ]
        return build_series(*results, start, end, step, shift)

    return {
        "serverId": server_id,
        "period": period,
        "step": step,
        "start": start,
        "end": end,
        "series": period_series(0),
        "previous": period_series(end - start) if previous else None,
        "thresholds": thresholds,
        "events": events,
        "maintenance": maintenance,
    }


# The agent's self-measurement per collector (R-1223, routers/agent.py _collector_lines).
_COST_FIELDS = {
    "monitor_agent_collector_duration_ms_value": "durationMs",
    "monitor_agent_collector_cpu_ms_value": "cpuMs",
    "monitor_agent_collector_factor_value": "factor",
    "monitor_agent_collector_throttled_value": "throttled",
}


_COST_MEAN = "monitor_agent_collector_(duration_ms|cpu_ms)_value"
_COST_LAST = "monitor_agent_collector_(factor|throttled)_value"


def _cost_queries(server_id: str) -> dict[str, str]:
    """Mean duration and CPU time of a run, the time-limit hits (a count per run, so
    summed) and the newest factor and throttle flag, each over the last hour."""
    labels = f'server_id="{_escape_label(server_id)}"'
    return {
        "mean": f'avg_over_time({{__name__=~"{_COST_MEAN}",{labels}}}[1h]) keep_metric_names',
        "timeouts": f"sum_over_time(monitor_agent_collector_timeouts_value{{{labels}}}[1h])",
        "last": f'last_over_time({{__name__=~"{_COST_LAST}",{labels}}}[1h]) keep_metric_names',
    }


def _last_points(result: list) -> list[tuple[dict, float]]:
    """(labels, value) of the newest finite point of each series."""
    points = []
    for series in result:
        values = series.get("values") or []
        try:
            value = float(values[-1][1])
        except (IndexError, TypeError, ValueError):
            continue
        if math.isfinite(value):
            points.append((series.get("metric") or {}, value))
    return points


@router.get(
    "/status/server/{server_id}/costs",
    response_model=ServerCostsOut,
    dependencies=[Depends(require_internal)],
)
def get_server_costs(server_id: str):
    """What monitoring costs one server, per agent collector over the last hour: mean
    duration and CPU time of a run, the time-limit hits, the current factor and whether
    the agent throttles the collector."""
    end = int(time.time())
    collectors: dict[str, dict] = {}
    for kind, query in _cost_queries(server_id).items():
        # The newest point of a short range stands for the hour before it.
        result = _series_or_502(
            victoria.query_range(query=query, start=str(end - 300), end=str(end), step="60s")
        )
        for labels, value in _last_points(result):
            name = labels.get("collector")
            if not name:
                continue
            entry = collectors.setdefault(
                name,
                {
                    "collector": name,
                    "durationMs": None,
                    "cpuMs": None,
                    "timeouts": None,
                    "factor": None,
                    "throttled": None,
                },
            )
            field = "timeouts" if kind == "timeouts" else _COST_FIELDS.get(labels.get("__name__"))
            if field == "throttled":
                entry[field] = value != 0
            elif field:
                entry[field] = value
    return {
        "serverId": server_id,
        "window": "1h",
        "collectors": [collectors[name] for name in sorted(collectors)],
    }


@router.get(
    "/status/compare",
    response_model=ServerCompareOut,
    dependencies=[Depends(require_internal)],
)
def get_status_compare(
    metric: str = Query(..., pattern="^(cpu|ram|disk|load|net)$"),
    period: str = Query("24h", pattern="^(1h|24h|7d|30d)$"),
):
    """One metric of every server with agent data on the history grid: CPU, RAM, the
    fullest disk, load per CPU or incoming network traffic."""
    start, end, step = history_window(period, time.time())
    result = _series_or_502(
        victoria.query_range(
            query=compare_query(metric, step), start=str(start), end=str(end), step=f"{step}s"
        )
    )
    return {
        "metric": metric,
        "period": period,
        "step": step,
        "start": start,
        "end": end,
        "servers": compare_servers(result, start, end, step),
    }
