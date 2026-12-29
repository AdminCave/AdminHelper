# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Agent push endpoint — receives metrics from remote servers."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta
from itertools import islice

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy import exists
from sqlalchemy.orm import Session

from app import web_proxy
from app.check_engine import (
    Reporting,
    apply_result,
    dispatch_alert_bg,
    lock_state,
    log_transition,
    with_skip_note,
)
from app.check_types import PUSH_ONLY_TYPES
from app.checkers import get_checker
from app.checkers.agent import (
    EXCLUDED_FSTYPES,
    NO_MOUNT,
    NO_RATING,
    agent_number,
    cap_agent_text,
    capped_objects,
    entry_text,
    load_shed_block,
    load_shed_since,
    record_agent_report,
)
from app.checkers.probe import AGENT_RUN_S, EXCEPTED_RULES, FINGERPRINTS
from app.core.auth import require_agent, require_internal
from app.core.bounds import find_unstorable
from app.core.database import get_db
from app.core.time import iso_utc, utcnow_naive
from app.core.victoria import format_line, victoria
from app.discovery import apply_credentials, apply_discovery
from app.exception_scope import (
    OBJECT_KINDS,
    broken_binding,
    from_unread_list,
    load_part_exceptions,
    running_now,
    runs,
)
from app.models import (
    MonitorAgentLiveness,
    MonitorCheck,
    MonitorException,
    MonitorHostFacts,
    MonitorObjectState,
    MonitorState,
)
from app.module_plan import build_plan
from app.objects import NOT_COLLECTED, cut_value, read_objects
from app.schemas import AgentPlanOut, AgentStateOut
from app.service_inventory import store_service_report
from app.template_suggestions import store_host_facts

logger = logging.getLogger(__name__)

router = APIRouter()

# The collector a push check lives on. A collector the agent's self-throttle or its load
# gate skipped in this run sent no data: its checks keep their state instead of turning
# unknown. The probe phase only skips for the load gate.
_COLLECTOR_OF_CHECK = {
    "docker_health": "docker",
    "proxmox_backup": "proxmox",
    "zfs_health": "zfs",
    "smart_health": "smart",
    "probe": "probes",
}
# The agent reports every 5 minutes (defaultInterval, apps/agent/cmd/adminhelper-agent) and
# runs a throttled collector at least every 8th time (maxThrottleFactor). A check whose
# collector sent nothing for longer than that is rated again: the collector stopped.
_THROTTLE_SPARES_AT_MOST = timedelta(minutes=5 * 9)
_MAX_COLLECTORS = 32
_COLLECTOR_NAME = re.compile(r"[a-z0-9_]{1,32}")
_COLLECTOR_NUMBERS = ("duration_ms", "cpu_ms", "timeouts", "factor")
# The reason of a collector the agent's load gate held back (shedReason, apps/agent) and the
# note its checks carry meanwhile.
_LOAD_SHED_REASON = "load"
_LOAD_SHED_NOTE = "skipped: load shedding"
# How long from the gate's begin a check it holds back keeps its last status; after that it is
# rated unknown until it is measured again (R-1400).
_LOAD_SHED_KEEPS_AT_MOST = timedelta(minutes=15)


def _require_own_server(auth_server_id: str, server_id: str) -> None:
    if auth_server_id != "__internal__" and auth_server_id != server_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="API key does not belong to this server"
        )


@router.get("/agent/{server_id}/plan", response_model=AgentPlanOut)
def agent_plan(
    server_id: str,
    db: Session = Depends(get_db),
    auth_server_id: str = Depends(require_agent),
):
    """The agent's next run: its probe checks, the markers to look for and whether to scan."""
    _require_own_server(auth_server_id, server_id)
    return build_plan(db, server_id)


@router.get(
    "/agent/{server_id}/state",
    response_model=AgentStateOut,
    dependencies=[Depends(require_internal)],
)
def agent_state(server_id: str, db: Session = Depends(get_db)):
    """The agent's last report and the host facts it carried, for the provisioning progress
    of the server. A server without a report answers with nulls rather than 404: the
    caller cannot tell an unknown server from one whose agent has not reported yet."""
    liveness = db.get(MonitorAgentLiveness, server_id)
    facts = db.get(MonitorHostFacts, server_id)
    return {
        "lastReportAt": iso_utc(liveness.last_report_at) if liveness else None,
        "hostFacts": (
            {"os": facts.os, "platform": facts.platform, "platformVersion": facts.platform_version}
            if facts
            else None
        ),
    }


@router.post("/agent/{server_id}/report")
def agent_report(
    server_id: str,
    report: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    auth_server_id: str = Depends(require_agent),
):
    """Agent pushes metrics directly to the monitoring service."""
    _require_own_server(auth_server_id, server_id)

    record_agent_report(server_id)
    _record_liveness(db, server_id)
    _refuse_unstorable_report(server_id, report)
    received = utcnow_naive()
    # What each check of this report was rated against, filled while the checks are rated below.
    prevs: dict[str, dict | None] = {}
    _last_reports[server_id] = (received, report, prevs)
    _forget_stale_reports(received)

    _store_host_facts(db, server_id, report)
    _store_discovery(db, server_id, report)
    _store_services(db, server_id, report)
    collectors = _collectors(report)
    lines = (
        _report_lines(server_id, report)
        + _collector_lines(server_id, collectors)
        + _load_shed_lines(server_id, report)
    )
    throttled = {name for name, entry in collectors.items() if entry.get("throttled") is True}
    shed, shed_since = _load_shed(report, collectors)
    if lines:
        victoria.write(lines)

    checks_updated = 0
    noted = 0
    # (check_id, old_status, new_status) for each sent-state discrepancy; dispatched in
    # the background after the response so webhook/SMTP never block the request.
    pending_alerts: list[tuple[str, str, str]] = []
    transitions: list[tuple[str, str, str, str]] = []
    # Collect all per-check result metrics and flush them in one write after the loop, instead of one
    # victoria POST per check — the usual ~6 checks per report would otherwise be up to 6 extra HTTP
    # roundtrips (each with a 10s timeout) on the report path (5.20).
    check_lines: list[str] = []
    now = utcnow_naive()
    for check in _in_rating_order(_push_checks(db, server_id, now)):
        # Before the throttle: a collector the load gate held back is throttled too.
        unmeasured = _unmeasured(check, shed, shed_since, now)
        if shed_since is None or now - shed_since < _LOAD_SHED_KEEPS_AT_MOST:
            try:
                spared = _spared_by_load_shed(db, check, shed)
            except Exception:
                logger.exception("Load shedding note of check '%s' failed", check.name)
                continue
            if spared:
                noted += 1
                continue
        if unmeasured is None and _spared_by_throttle(db, check, throttled, now):
            continue
        # Isolate each check: a single broken check.config (or a checker raising)
        # must not abort the evaluation of all other checks for this server
        # (same isolation as the scheduler path in check_engine.execute_check).
        try:
            result_lines, transition, alert = _evaluate_push_check(
                db, check, server_id, report, now, unmeasured, prevs=prevs
            )
        except Exception as exc:
            logger.exception("Auswertung von Check '%s' fehlgeschlagen", check.name)
            # Without a result the state would keep claiming the last one: rate the check
            # unknown instead, through the same savepoint and pipeline. The message names
            # only the type, the text may carry report data.
            try:
                result_lines, transition, alert = _evaluate_push_check(
                    db,
                    check,
                    server_id,
                    report,
                    now,
                    f"Evaluation failed: {type(exc).__name__}",
                    prevs=prevs,
                )
            except Exception:
                logger.exception("Check '%s' could not be rated unknown either", check.name)
                continue
        check_lines.extend(result_lines)
        if transition is not None:
            transitions.append(transition)
        if alert is not None:
            pending_alerts.append(alert)
        checks_updated += 1

    if checks_updated or noted:
        _commit_evaluation(db, transitions)
    # Flush all collected per-check metrics in a single write (5.20).
    if check_lines:
        victoria.write(check_lines)
    # Only after the state is durably committed: dispatch alerts off-request.
    for check_id, old_s, new_s in pending_alerts:
        background_tasks.add_task(dispatch_alert_bg, check_id, old_s, new_s)

    return {"status": "ok", "metricsWritten": len(lines), "checksUpdated": checks_updated}


def _load_shed(report: dict, collectors: dict[str, dict]) -> tuple[set[str], datetime | None]:
    """The collectors the report's load gate held back, and since when it does."""
    shed = _shed_collectors(report, collectors)
    return shed, load_shed_since(report) if shed else None


def _unmeasured(
    check: MonitorCheck, shed: set[str], shed_since: datetime | None, now: datetime
) -> str | None:
    """The message a check is rated unknown with when the load gate has held back its
    collector for too long, None otherwise."""
    if shed_since is None or now - shed_since < _LOAD_SHED_KEEPS_AT_MOST:
        return None
    if _COLLECTOR_OF_CHECK.get(check.check_type) not in shed:
        return None
    return f"Not measured: load shedding since {shed_since:%Y-%m-%d %H:%M} UTC"


def _shed_collectors(report: dict, collectors: dict[str, dict]) -> set[str]:
    """The collectors the agent's load gate held back in this run. Only while the report's
    self.load_shed says the gate is active: the spare without a time limit and the warning
    of agent_resources after a long shedding stand on the same block."""
    if load_shed_since(report) is None:
        return set()
    return {
        name
        for name, entry in collectors.items()
        if entry.get("throttled") is True and entry.get("reason") == _LOAD_SHED_REASON
    }


def _spared_by_load_shed(db: Session, check: MonitorCheck, shed: set[str]) -> bool:
    """Whether the check keeps its state because the agent's load gate held its collector
    back: as long as the gate lasts, for a check with a rating, whose message then says
    it went unmeasured. In a SAVEPOINT like an evaluation (R-0635)."""
    if _COLLECTOR_OF_CHECK.get(check.check_type) not in shed:
        return False
    with db.begin_nested():
        state = _locked_state(db, check.id)
        if state is None or state.last_check is None:
            return False
        state.message = with_skip_note(state.message, _LOAD_SHED_NOTE)
    return True


def _spared_by_throttle(
    db: Session, check: MonitorCheck, throttled: set[str], now: datetime
) -> bool:
    """Whether the check keeps its state because the agent throttled its collector:
    only while its last rating is recent, never for a check without one."""
    if _COLLECTOR_OF_CHECK.get(check.check_type) not in throttled:
        return False
    state = db.query(MonitorState).filter(MonitorState.check_id == check.id).first()
    if state is None or state.last_check is None:
        return False
    return now - state.last_check < _THROTTLE_SPARES_AT_MOST


def _record_liveness(db: Session, server_id: str) -> None:
    # Persist liveness so agent_ping survives service restarts. Own commit: the
    # shared commit of the evaluation only happens when agent checks exist, and a
    # failed persist must only cost the hydration, never the report.
    try:
        db.merge(MonitorAgentLiveness(server_id=server_id, last_report_at=utcnow_naive()))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Persistieren der Agent-Liveness fehlgeschlagen (%s)", server_id)


def _refuse_unstorable_report(server_id: str, report: dict) -> None:
    # A NUL anywhere in the report would die in a text column further down, a lone
    # surrogate in a tag value would fail to encode in VictoriaClient._send and take
    # the whole batch with it, lines of other servers included. A value nested past
    # MAX_DEPTH is refused the same way. Refused AFTER the liveness and not on the
    # parameter: liveness is not report content, and a refused report must not turn
    # into a "server down" alarm.
    found = find_unstorable(report)
    if found is None:
        return
    loc, value, reason = found
    logger.warning("Agent report from %s refused: %s at %s", server_id, reason, list(loc))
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


def _store_host_facts(db: Session, server_id: str, report: dict) -> None:
    # No host block (an agent before R-0421) or not an object: stored facts stay.
    # Before the check loop: on failure store_host_facts rolls back the request's
    # session, which would drop check states not yet committed.
    host = report.get("host")
    if isinstance(host, dict):
        store_host_facts(db, server_id, host)


def _store_discovery(db: Session, server_id: str, report: dict) -> None:
    # Before the check loop like the host facts: each store commits or rolls back the
    # request's session on its own, which must not drop check states not yet committed.
    # Each block on its own: a broken one costs only itself, never the report.
    for key, store in (("discovery", apply_discovery), ("credentials", apply_credentials)):
        if key not in report:
            continue
        try:
            store(db, server_id, report[key])
        except Exception as exc:
            db.rollback()
            logger.error(
                "Agent report block %s of %s dropped: %s", key, server_id, type(exc).__name__
            )


def _store_services(db: Session, server_id: str, report: dict) -> None:
    # Before the check loop for the same reason as the discovery; a broken systemd block
    # costs only the inventory and the error lines, the checks still rate it.
    try:
        store_service_report(db, server_id, report.get("systemd"))
    except Exception as exc:
        db.rollback()
        logger.error("Agent report block systemd of %s dropped: %s", server_id, type(exc).__name__)


def _collectors(report: dict) -> dict[str, dict]:
    own = report.get("self")
    collectors = own.get("collectors") if isinstance(own, dict) else None
    if not isinstance(collectors, dict):
        return {}
    return {
        name: entry
        for name, entry in islice(collectors.items(), _MAX_COLLECTORS)
        if isinstance(name, str) and _COLLECTOR_NAME.fullmatch(name) and isinstance(entry, dict)
    }


def _collector_lines(server_id: str, collectors: dict[str, dict]) -> list[str]:
    ts = int(time.time())
    lines = []
    for name, entry in collectors.items():
        tags = {"server_id": server_id, "collector": name}
        for key in _COLLECTOR_NUMBERS:
            value = agent_number(entry.get(key))
            if value is not None and value >= 0:
                lines.append(format_line(f"monitor_agent_collector_{key}", tags, value, ts))
        throttled = entry.get("throttled")
        if isinstance(throttled, bool):
            lines.append(format_line("monitor_agent_collector_throttled", tags, int(throttled), ts))
    return lines


def _load_shed_lines(server_id: str, report: dict) -> list[str]:
    active = load_shed_block(report).get("active")
    if not isinstance(active, bool):
        return []
    tags = {"server_id": server_id}
    return [format_line("monitor_agent_load_shed", tags, int(active), int(time.time()))]


# The names a server's report puts into the mount and sensor tags of the push series. Each new
# name is a new series in VictoriaMetrics: a name longer than MAX_TAG_CHARS is not written (cut
# short, two names would share one series), and each server writes at most MAX_SERIES_NAMES of
# them per kind within _SERIES_WINDOW_S; a name already written keeps writing. In memory, like
# _last_reports: after a restart the window starts empty. Only the series, the checkers rate
# every entry as before.
MAX_TAG_CHARS = 256
MAX_SERIES_NAMES = 100
_SERIES_WINDOW_S = 24 * 3600
_DROP_LOG_S = 3600
_series_names: dict[tuple[str, str], dict[str, float]] = {}
_drops_logged: dict[tuple[str, str], float] = {}
# Reports run in the threadpool.
_series_lock = threading.Lock()


def _now() -> float:
    return time.monotonic()


def _series_name_written(server_id: str, kind: str, name: str) -> bool:
    """Whether the push series of `server_id` may carry `name` in its `kind` tag (above)."""
    now = _now()
    key = (server_id, kind)
    with _series_lock:
        names = _series_names.setdefault(key, {})
        if len(name) <= MAX_TAG_CHARS:
            if name in names:
                names[name] = now
                return True
            for old in [n for n, seen in names.items() if now - seen > _SERIES_WINDOW_S]:
                del names[old]
            if len(names) < MAX_SERIES_NAMES:
                names[name] = now
                return True
        logged = _drops_logged.get(key)
        if logged is not None and now - logged < _DROP_LOG_S:
            return False
        _drops_logged[key] = now
    logger.warning(
        "Agent report of %s: %s series dropped (name over %d characters or over %d names in %d h)",
        server_id,
        kind,
        MAX_TAG_CHARS,
        MAX_SERIES_NAMES,
        _SERIES_WINDOW_S // 3600,
    )
    return False


def _report_lines(server_id: str, report: dict) -> list[str]:
    ts = int(time.time())
    base_tags = {"server_id": server_id}
    lines = []

    # Values and entries are read as the checkers read them (agent_number, capped_objects,
    # entry_text): a value no check rates is no series either, and a broken list entry
    # costs only itself instead of every metric of the report (R-0632).
    try:
        resources = report.get("resources", {})
        if isinstance(resources, dict):
            for key in (
                "cpu_percent",
                "memory_percent",
                "swap_percent",
                "load_1m",
                "load_5m",
                "load_15m",
            ):
                val = agent_number(resources.get(key))
                if val is not None:
                    lines.append(format_line(f"monitor_agent_{key}", base_tags, val, ts))
            # Same rule as the load grading (_grade_load): the history divides by this
            # series, so a count that is no positive integer is no series.
            cpu_count = agent_number(resources.get("cpu_count"))
            if isinstance(cpu_count, int) and cpu_count >= 1:
                lines.append(format_line("monitor_agent_cpu_count", base_tags, cpu_count, ts))
            # Byte counters since boot (R-1105); the history takes their rate. A counter is
            # a non-negative integer, anything else would read as a reset.
            for key in ("net_rx_bytes_total", "net_tx_bytes_total"):
                count = agent_number(resources.get(key))
                if isinstance(count, int) and count >= 0:
                    lines.append(format_line(f"monitor_agent_{key}", base_tags, count, ts))

            for disk in capped_objects(resources.get("disks")):
                if entry_text(disk, "fstype", "_real_") in EXCLUDED_FSTYPES:
                    continue
                mount = entry_text(disk, "mount", NO_MOUNT)
                pct = agent_number(disk.get("percent"))
                if pct is not None and _series_name_written(server_id, "mount", mount):
                    disk_tags = {**base_tags, "mount": mount}
                    lines.append(format_line("monitor_agent_disk_percent", disk_tags, pct, ts))

            for sensor in capped_objects(resources.get("temperatures")):
                temp_c = agent_number(sensor.get("temp_c"))
                name = entry_text(sensor, "sensor", "unknown")
                if (
                    temp_c is not None
                    and temp_c > 0
                    and _series_name_written(server_id, "sensor", name)
                ):
                    sensor_tags = {**base_tags, "sensor": name}
                    lines.append(format_line("monitor_agent_temp", sensor_tags, temp_c, ts))

        uptime = agent_number(report.get("uptime_seconds"))
        if uptime is not None:
            lines.append(format_line("monitor_agent_uptime_seconds", base_tags, uptime, ts))

        # No SMART lines here: the smart_health checker writes monitor_smart_* with its check
        # labels, and GET /checks/{id}/metrics reads them by check_id. A copy with only
        # server_id/device was a second series nobody read (R-0633).

    except Exception:
        # Last safety net: the helpers above skip what is malformed, anything they miss
        # must only cost the metrics, not the whole request — the check evaluation is
        # already per-check isolated (4.47).
        logger.exception("Metrik-Extraktion aus Agent-Report fehlgeschlagen (%s)", server_id)
        return []
    return lines


# The last report of each server, when it came and the stored details each of its checks
# was rated against, so an exception that changes how a check rates rates it again at once
# instead of with the agent's next report (R-1917), against the same details: a checker that
# compares with the previous report (docker_health's restarts) rates as the report did. In
# memory: the service runs one process (docker-entrypoint.sh), and after a restart the next
# report fills it.
_last_reports: dict[str, tuple[datetime, dict, dict[str, dict | None]]] = {}
# A report older than this is no longer what the host looks like (central/diagnose.py's
# PARTNER_FRESH): the agent's next report rates the check instead.
_RERATE_FRESH = timedelta(seconds=3 * AGENT_RUN_S)


def _forget_stale_reports(now: datetime) -> None:
    """Drops the reports too old to rate again, a deleted server's too (R-1930)."""
    # Reports run in the threadpool: a copy, so a parallel report changing the dict is no error.
    stale = [s for s, (at, _, _) in list(_last_reports.items()) if now - at > _RERATE_FRESH]
    for server_id in stale:
        _last_reports.pop(server_id, None)


def rerate_push_check(db: Session, check: MonitorCheck) -> tuple[bool, tuple[str, str, str] | None]:
    """Rates a push check again from its server's last report, quietly (apply_result) and
    committed: whether it was rated, and the alert to send. Not rated without a fresh report
    or when that report did not rate the check (its collector was throttled or shed): the
    agent's next report rates it. A check the report rated unmeasured (load shedding) is rated
    so again."""
    stored = _last_reports.get(check.server_id) if check.server_id else None
    if stored is None:
        return False, None
    received, report, prevs = stored
    now = utcnow_naive()
    state = db.get(MonitorState, check.id)
    if (
        now - received > _RERATE_FRESH
        or state is None
        or state.last_check is None
        or state.last_check < received
    ):
        return False, None
    shed, shed_since = _load_shed(report, _collectors(report))
    unmeasured = _unmeasured(check, shed, shed_since, now)
    _, transition, alert = _evaluate_push_check(
        db, check, check.server_id, report, now, unmeasured, quiet=True, prevs=prevs
    )
    _commit_evaluation(db, [transition] if transition is not None else [])
    return True, alert


def _push_checks(db: Session, server_id: str, now: datetime) -> list[MonitorCheck]:
    checks = (
        db.query(MonitorCheck)
        .filter(
            MonitorCheck.server_id == server_id,
            runs,
            # PUSH_ONLY_TYPES is exactly the push-evaluated set. agent_ping is
            # deliberately NOT in it: this endpoint calls record_agent_report()
            # first, so the staleness age would always be ~0 ("ok") — the scheduler
            # is the single source for agent_ping.
            MonitorCheck.check_type.in_(sorted(PUSH_ONLY_TYPES)),
        )
        # Deterministic order so two concurrent pushes for this server lock the per-check state
        # rows in the same sequence — no cross-push deadlock (4.46).
        .order_by(MonitorCheck.id)
        .all()
    )
    running = running_now(db, checks, now)
    return [check for check in checks if check.id in running]


# The check types whose objects a no_rating exception excludes (R-1637).
_OBJECT_CHECK_TYPES = frozenset(kind.check_type for kind in OBJECT_KINDS.values())


def _in_rating_order(checks: list[MonitorCheck]) -> list[MonitorCheck]:
    """The checks by ID, those whose `when` names a sibling after all others: a sibling's result
    of this report counts whatever the IDs (R-1825). Stable, and by the stored configs only, so
    two concurrent pushes still lock the state rows in the same sequence (4.46)."""
    return sorted(checks, key=_names_a_sibling)


def _names_a_sibling(check: MonitorCheck) -> bool:
    if check.check_type != "probe" or not check.config:
        return False
    try:
        config = json.loads(check.config)
    except (ValueError, RecursionError):
        # Rated with the first group: the evaluation reports the broken config as before,
        # inside the isolation of each check, which a raise here would bypass.
        return False
    return bool(_sibling_names(config))


def _evaluate_push_check(
    db: Session,
    check: MonitorCheck,
    server_id: str,
    report: dict,
    now: datetime,
    unmeasured: str | None = None,
    quiet: bool = False,
    prevs: dict[str, dict | None] | None = None,
) -> tuple[list[str], tuple[str, str, str, str] | None, tuple[str, str, str] | None]:
    """Result lines, the transition to log and the alert to send of one check; with
    `unmeasured` the check is rated unknown with that message instead of by its checker,
    `quiet` as in apply_result. `prevs` holds the stored details each check of the report
    was rated against: a report's rating records them, a quiet one rates against them.

    The SAVEPOINT carries the isolation over to a database error (a deadlock, an
    abort at FOR UPDATE, a failed flush): it would otherwise leave the shared
    transaction needing a rollback, so every following check and the commit
    failed and the whole report was lost (R-0635). The release flushes too, so
    nothing of a check is returned before its block has ended."""
    with db.begin_nested():
        # Reuse the checker registry instead of a hand-written if/elif that
        # duplicated the push-checker list across imports, the in_-filter and
        # the dispatch. The filter guarantees check_type is a push type,
        # so get_checker always resolves; each push checker implements evaluate().
        checker = get_checker(check.check_type)
        state = _locked_state(db, check.id)
        excepted: list[MonitorException] = []
        muted: list[MonitorException] = []
        if check.check_type in _OBJECT_CHECK_TYPES or check.check_type == "probe":
            parts = load_part_exceptions(db, check.id, now, _cluster(check, report))
            excepted = [e for e in parts if e.effect != "no_notify"]
            muted = [e for e in parts if e.effect == "no_notify"]
        reporting = None
        if unmeasured is None:
            # Only a rating reads the config: an unknown in its place must not fail on
            # what failed the rating (R-1958).
            config = json.loads(check.config) if check.config else {}
            if check.check_type == "probe":
                # A probe's result sits under its check id in the report; the config, stored
                # as written, cannot carry the id of its own row.
                config["_check_id"] = check.id
                siblings = _probe_siblings(db, check, config)
                if siblings is not None:
                    config["_siblings"] = siblings
                # Set for every run, as EXCEPTED_RULES: a key of that name in the stored config
                # counts for nothing.
                config[FINGERPRINTS] = web_proxy.fingerprints(db, check, report)
            if check.check_type in _OBJECT_CHECK_TYPES:
                excepted = [e for e in excepted if not from_unread_list(e, config)]
            # Set for every run, so a key of that name in the stored config counts for nothing.
            config.update(_excluding(check, excepted))

            if quiet and prevs is not None and check.id in prevs:
                prev = prevs[check.id]
            else:
                prev = _prev_details(state)
                if prevs is not None:
                    prevs[check.id] = prev
            result_status, message, metrics = checker.evaluate(config, report, prev)
            if _end_broken_bindings(db, excepted, metrics, server_id, now):
                # The objects the ended ones took out are rated again in this run (ADR 0004 §6.5).
                excepted = [e for e in excepted if e.ended_at is None]
                config.update(_excluding(check, excepted))
                result_status, message, metrics = checker.evaluate(config, report, prev)
            if muted:
                # The same report once more without what they mute (R-1903). Of its objects
                # and details only the marks count.
                config.update(_excluding(check, [*excepted, *muted]))
                reporting, muted_rules = _reporting(
                    db, check, state, muted, checker.evaluate(config, report, prev), server_id
                )
                if muted_rules and metrics and "_details" in metrics:
                    metrics["_details"]["muted"] = muted_rules
        else:
            result_status, message, metrics = "unknown", unmeasured, {}
            reporting, _ = _reporting(
                db, check, state, muted, (result_status, message, metrics), server_id
            )

        # Extract structured details and objects (not sent to VictoriaMetrics)
        details = metrics.pop("_details", None) if metrics else None
        objects = metrics.pop("_objects", None) if metrics else None
        excluding = unmeasured is None and _newly_excluded(
            db, state, excepted, details, objects, server_id
        )

        result_lines = _result_lines(check, server_id, result_status, metrics)

        # Same transition pipeline as the scheduler path — one implementation
        # in check_engine, not a copy (B3). A report without a 'resources'
        # block carries no details; keeping the stored ones preserves the
        # per-metric hysteresis memory ('problems') across one degenerate
        # push (T38). notify is collected here and dispatched only after the
        # batch commit: a blocking webhook/SMTP must not stall this request.
        had_state = state is not None
        old_status, eff_status, decision = apply_result(
            db,
            check,
            state,
            result_status,
            message,
            details,
            now,
            keep_previous_details_when_absent=True,
            objects=objects,
            quiet=quiet,
            excluding=excluding,
            reporting=reporting,
        )

    transition = None
    if had_state and eff_status != old_status:
        transition = (check.name, old_status, eff_status, state.message)
    alert = (check.id, old_status, eff_status) if decision == "notify" else None
    return result_lines, transition, alert


def _cluster(check: MonitorCheck, report: dict) -> str | None:
    """The cluster whose exceptions take in the check's objects (R-1535), as the attribute
    cluster of a guest backup shows it; None for another check type or without a name."""
    if check.check_type != OBJECT_KINDS["guest-backup"].check_type:
        return None
    proxmox = report.get("proxmox")
    name = cap_agent_text(proxmox.get("cluster_name")) if isinstance(proxmox, dict) else None
    return cut_value(name) if name else None


def _excluding(check: MonitorCheck, excepted: list[MonitorException]) -> dict:
    """The config entries that keep what `excepted` names out of the rating: the rules of a
    probe by key, the patterns of objects and guests in their order, each with the id of its
    exception."""
    if check.check_type == "probe":
        # The first of a rule counts, as of an object.
        rules = [e for e in excepted if e.scope_kind == "rule"]
        return {EXCEPTED_RULES: {e.rule_key: e.id for e in reversed(rules)}}
    if check.check_type not in _OBJECT_CHECK_TYPES:
        return {}
    patterns = [e for e in excepted if e.scope_kind in ("object", "cluster")]
    return {NO_RATING: [(e.object_pattern, e.id) for e in patterns]}


def _reporting(
    db: Session,
    check: MonitorCheck,
    state: MonitorState | None,
    muted: list[MonitorException],
    result: tuple[str, str, dict | None],
    server_id: str,
) -> tuple[Reporting | None, list[dict]]:
    """What a result rated without what `muted` names is to report, None as long as that is
    nothing of the check, and the rules of a probe among it, as its details name the excepted
    ones. What the result does not tell stays muted as it was. Once it mutes something the
    report stands on its own until the exceptions end, also while all of it is well: the
    check may still be held at what the muted ones made of it."""
    if not muted:
        return None, []
    status, message, metrics = result
    metrics = metrics or {}
    details = metrics.get("_details")
    ids = {e.id for e in muted}
    before = _muted_before(state)
    rules = [e for e in (details or {}).get("excepted", []) if e["exception"] in ids]
    if check.check_type != "probe":
        told, items = read_objects(metrics.get("_objects"), server_id)
        taken = {key for key, item in items.items() if item.get("excluded") in ids}
        well = ("ok", NOT_COLLECTED)
        bad = {k for k, i in items.items() if not i.get("excluded") and i["status"] not in well}
        if not told:
            taken |= _still_there(db, check, before - items.keys())
    elif details is None:
        taken, bad = before, set()
    else:
        # A run that rated nothing keeps the firing rules of the one before: one excepted
        # since then is only taken out by the next that rates.
        bad = set(details["firing"])
        taken = {e["key"] for e in rules} - (bad - before)
    if not taken and (state is None or state.reporting is None):
        return None, rules
    began = _took_a_problem(db, state, taken - before)
    gives_back = bool(before & bad - taken)
    return Reporting(status, message, sorted(taken), began, gives_back), rules


def _still_there(db: Session, check: MonitorCheck, keys: set[str]) -> set[str]:
    """Those of `keys` the check has an object for that is not gone. An agent may name others
    with every report: what is kept of them ends with their rows (objects.MAX_ROWS)."""
    if not keys:
        return set()
    row = MonitorObjectState
    found = db.query(row.object_key).filter(
        row.check_id == check.id, row.gone_at.is_(None), row.object_key.in_(keys)
    )
    return {key for (key,) in found}


def _muted_before(state: MonitorState | None) -> set[str]:
    """The objects and rules an exception muted at the check's last result."""
    if state is None or state.reporting is None:
        return set()
    return set(json.loads(state.reporting)["muted"])


def _end_broken_bindings(
    db: Session,
    excepted: list[MonitorException],
    metrics: dict | None,
    server_id: str,
    now: datetime,
) -> bool:
    """End each bound exception whose object the result shows at another value or none
    (ADR 0004 §6.5): for good, by the system. Whether one ended."""
    bound = [e for e in excepted if e.scope_kind == "object" and e.bound_metric]
    if not bound or not metrics:
        return False
    _, items = read_objects(metrics.get("_objects"), server_id)
    ended = False
    for exc in bound:
        reason = broken_binding(exc, items.values())
        if reason is not None:
            # Only an exception still open: one a user ended since it was loaded keeps
            # that end and who set it. The refresh reads either end back.
            db.query(MonitorException).filter(
                MonitorException.id == exc.id, MonitorException.ended_at.is_(None)
            ).update(
                {
                    MonitorException.ended_at: now,
                    MonitorException.ended_by: "system",
                    MonitorException.ended_by_id: None,
                    MonitorException.ended_reason: reason,
                },
                synchronize_session=False,
            )
            db.refresh(exc)
            ended = True
    return ended


def _newly_excluded(
    db: Session,
    state: MonitorState | None,
    excepted: list[MonitorException],
    details: dict | None,
    objects: dict | None,
    server_id: str,
) -> bool:
    """Whether an exception takes out an object or a rule with this result that the result
    before still rated as a problem, told by the marks that one left. One that was healthy
    ends no problem: what gets better with it is a real recovery. Only asked while a problem
    is reported: without one there is no recovery to keep quiet."""
    if not excepted:
        return False
    ids = {e.id for e in excepted}
    _, items = read_objects(objects, server_id)
    taken = {key for key, item in items.items() if item.get("excluded") in ids}
    # A rule in every run: one that rates no longer names an excepted one as firing.
    taken.update(e["key"] for e in (details or {}).get("excepted", []))
    return _took_a_problem(db, state, taken)


def _took_a_problem(db: Session, state: MonitorState | None, taken: set[str]) -> bool:
    """Whether the result before rated one of the rules or objects `taken` out by this one,
    all by their keys, as a problem, while one is reported."""
    if not taken or state is None or state.notified_status not in ("warning", "critical"):
        return False
    if taken.intersection((_prev_details(state) or {}).get("firing") or ()):
        return True
    row = MonitorObjectState
    bad = row.status.not_in(("ok", NOT_COLLECTED))
    return db.query(
        exists().where(
            row.check_id == state.check_id, row.object_key.in_(taken), row.excluded.is_(None), bad
        )
    ).scalar()


def _result_lines(
    check: MonitorCheck, server_id: str, result_status: str, metrics: dict | None
) -> list[str]:
    # The status point for every evaluated check, also one without measured
    # values (system_state; Docker, ZFS or Proxmox without readable data): the
    # status timeline reads only monitor_check_status. The duration (always 0
    # here) only comes with measured values, so such a check gets no flat 0 ms
    # series.
    return victoria.build_check_result_lines(
        check_id=check.id,
        check_type=check.check_type,
        server_id=server_id,
        name=check.name,
        status=result_status,
        duration_ms=0 if metrics else None,
        extra_metrics=metrics,
    )


def _sibling_names(config: object) -> list[str]:
    """The catalog check keys the check's or a rule's `when` names, sorted."""
    if not isinstance(config, dict):
        return []
    rules = config.get("rules")
    whens = [
        rule.get("when")
        for rule in (rules if isinstance(rules, list) else [])
        if isinstance(rule, dict)
    ]
    whens.append(config.get("when"))
    return sorted(
        {
            when["check"]
            for when in whens
            if isinstance(when, dict) and isinstance(when.get("check"), str)
        }
    )


def _probe_siblings(db: Session, check: MonitorCheck, config: object) -> dict | None:
    """The stored results of the module's other probe checks at the check's instance that the
    check's or a rule's `when` names, by catalog check key; None, without a query, when no
    `when` names one.

    Read without a lock, after the checks that name no sibling (_in_rating_order): such a
    sibling counts with its result of this report. One that names a sibling itself is rated
    in the same group by ID, so a later one counts with its result of the report before. The
    checker ignores a result older than the sibling's freshness bound (R-1638)."""
    names = _sibling_names(config)
    if not names or check.module_id is None:
        return None
    instance = (
        MonitorCheck.module_instance.is_(None)
        if check.module_instance is None
        else MonitorCheck.module_instance == check.module_instance
    )
    rows = (
        db.query(MonitorCheck, MonitorState)
        .outerjoin(MonitorState, MonitorState.check_id == MonitorCheck.id)
        .filter(
            MonitorCheck.server_id == check.server_id,
            MonitorCheck.module_id == check.module_id,
            instance,
            MonitorCheck.check_type == "probe",
            MonitorCheck.module_check_key.in_(names),
            MonitorCheck.id != check.id,
        )
        .order_by(MonitorCheck.id)
        .all()
    )
    siblings: dict[str, dict] = {}
    for sibling, state in rows:
        details = _prev_details(state) or {}
        try:
            config = json.loads(sibling.config) if sibling.config else {}
        except json.JSONDecodeError:
            config = {}
        siblings.setdefault(
            sibling.module_check_key,
            {
                "values": details.get("values"),
                "measured_ts": details.get("measured_ts"),
                "interval_s": config.get("interval_s") if isinstance(config, dict) else None,
            },
        )
    return siblings


def _locked_state(db: Session, check_id: str) -> MonitorState | None:
    # Lock the state row BEFORE evaluating: agent_resources needs the
    # previous _details for per-metric hysteresis (T6), service_process
    # for the list mode on a push without the inventory, docker_health for
    # the restart counter per container, and the lock has to cover the
    # read-modify-write anyway — two near-simultaneous pushes must not
    # clobber fail_count or double-alert (4.46).
    # Evaluate is pure CPU, so holding the lock across it is harmless.
    # with_for_update is a no-op on sqlite (tests).
    return lock_state(db, check_id)


def _prev_details(state: MonitorState | None) -> dict | None:
    try:
        prev_details = json.loads(state.details) if state and state.details else None
    except (json.JSONDecodeError, TypeError):
        return None
    # Valid-but-non-dict JSON ("[]") must degrade the same way —
    # evaluate expects a mapping and the loop-except would otherwise
    # freeze this check on every push.
    return prev_details if isinstance(prev_details, dict) else None


def _commit_evaluation(db: Session, transitions: list[tuple[str, str, str, str]]) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Commit der Agent-Report-Auswertung fehlgeschlagen")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save the check evaluation",
        )
    # Logged only once saved: a transition of a check whose savepoint or the shared
    # commit failed did not happen.
    for transition in transitions:
        log_transition(*transition)
