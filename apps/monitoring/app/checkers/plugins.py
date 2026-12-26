# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Plugin-based checkers.

Evaluate agent push data from automatically detected plugins
(Proxmox, ZFS, Docker). The data comes from the adminhelper-agent,
which activates the plugins based on installed binaries.
"""

from __future__ import annotations

import re
import time

from app.checkers.agent import (
    NOT_COLLECTED,
    agent_number,
    cap_agent_text,
    capped_objects,
    exact_patterns,
    excluded_by,
    excluded_object,
    exclusions,
    join_capped,
    whole_list,
)
from app.core.victoria import safe_metric_part
from app.exception_scope import mask

# The codes the agent sends for a block it could not read (dockerUnavailable,
# zfsUnavailable and proxmoxUnavailable in apps/agent/internal/monitor/plugins.go).
_ZFS_ERRORS = frozenset({"timeout", "cli_failed"})
_DOCKER_ERRORS = frozenset({"daemon_unreachable", "timeout", "cli_failed", "parse_failed"})
_PROXMOX_ERRORS = frozenset({"timeout", "cli_failed", "parse_failed", "backup_index_incomplete"})


def _whole_number(value: object) -> int | None:
    """A VM ID, exit code or restart count from the report: an int that agent_number accepts
    (the agent sends Go ints); anything else, a fraction too, counts as missing (R-0517)."""
    number = agent_number(value)
    return number if isinstance(number, int) else None


def _outage_message(label: str, block: dict, codes: frozenset[str]) -> tuple[str, str | None]:
    """(message, code) of a block the agent could not read. The message goes unchanged into
    MonitorState.message, webhook and mail, so only a known code and a capped error_message
    get in; any other error is still an outage, just without the agent's text (R-0472)."""
    error = block.get("error")
    code = error if isinstance(error, str) and error in codes else None
    msg = f"{label} unavailable ({code})" if code else f"{label} unavailable"
    text = cap_agent_text(block.get("error_message"))
    if text:
        msg += f": {text}"
    return msg, code


def _positive(value: object) -> int | None:
    """A time or size from the report: a whole number from 1, else None."""
    number = _whole_number(value)
    return number if number is not None and number > 0 else None


# The agent's limit on the jobs per guest and the form of a verification state
# (putBackupDetails and reVerifyState in apps/agent/internal/monitor/plugins.go).
_MAX_BACKUP_JOBS = 64
_BACKUP_JOB_KEYS = ("id", "schedule", "storage")
_VERIFY_STATE = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def _backup_details(vm: dict) -> dict:
    """The backup details of a guest, for _details only and each only when usable: storage and
    error as cap_agent_text gives them, size and error time as whole numbers from 1 (the time only
    with an error), the verification state in the agent's form, and of the jobs among the first
    _MAX_BACKUP_JOBS objects only id, schedule and storage. A job list without one stays [], the
    agent's word that no job covers the guest."""
    details: dict = {}
    storage = cap_agent_text(vm.get("backup_storage"))
    if storage:
        details["backupStorage"] = storage
    size = _positive(vm.get("backup_size"))
    if size is not None:
        details["backupSize"] = size
    verify = vm.get("backup_verify")
    if isinstance(verify, str) and _VERIFY_STATE.fullmatch(verify):
        details["backupVerify"] = verify
    jobs = vm.get("backup_jobs")
    if isinstance(jobs, list):
        details["backupJobs"] = [
            {key: text for key in _BACKUP_JOB_KEYS if (text := cap_agent_text(job.get(key)))}
            for job in capped_objects(jobs, _MAX_BACKUP_JOBS)
        ]
    error = cap_agent_text(vm.get("backup_error"))
    if error:
        details["backupError"] = error
        error_ts = _positive(vm.get("backup_error_ts"))
        if error_ts is not None:
            details["backupErrorTs"] = error_ts
    return details


def _guest_object(
    vmid: int | None,
    label: str,
    status: str,
    reason: str,
    cluster: str | None,
    age: dict | None = None,
) -> dict | None:
    """The object of a guest's backup (R-1559); None for a guest without a VMID, which has no
    key. A VMID is unique only within its cluster (ADR 0004 §4): with the agent's cluster name
    the key is cluster and VMID and holds when the guest moves to another node; without it the
    key is the VMID alone and not stable. Its metric is the age of the last backup
    (_backup_age), its attributes VMID and cluster: the agent names no node per guest."""
    if vmid is None:
        return None
    attributes = [{"key": "vmid", "value": str(vmid)}]
    shown_cluster = cap_agent_text(cluster)
    if shown_cluster:
        attributes.append({"key": "cluster", "value": shown_cluster})
    return {
        "kind": "guest-backup",
        "id": f"{cluster}/{vmid}" if cluster else str(vmid),
        "name": label,
        "status": status,
        "reason": reason,
        "stable": cluster is not None,
        "metrics": [] if age is None else [age],
        "attributes": attributes,
    }


def _backup_age(
    last_ts: float | None,
    now: float,
    limit_hours: float | None = None,
    status: str | None = None,
) -> dict | None:
    """The age of a guest's last backup in whole hours, as the message names it, 0 for a time
    ahead of the server's clock; the check's limit and the guest's status only where the age was
    rated (R-1560). None without a backup."""
    if last_ts is None:
        return None
    metric = {"key": "age", "value": max(0, round((now - last_ts) / 3600)), "unit": "h"}
    if status is not None:
        metric["warn"] = limit_hours
        metric["status"] = status
    return metric


def _key_text(value: object) -> str | None:
    """A text of the report that goes into an object key: a non-empty string, else None. The
    key is not shown and object_key bounds its length, so it is taken uncut: a capped copy
    would give two long names with the same start one key."""
    return value if isinstance(value, str) and value else None


def _vmid_patterns(entries: object) -> list[str]:
    """The VMIDs of exclude_vmids as masked patterns of the decimal VMID (R-1637). Only a
    number names a guest: a string the config accepts matched no VMID before and does not now."""
    if not isinstance(entries, list):
        return []
    return [mask(str(v)) for v in entries if isinstance(v, int) and not isinstance(v, bool)]


class ProxmoxBackupChecker:
    """Checks whether VMs/CTs have up-to-date backups.

    Config example:
    {
        "max_backup_age_hours": 26,
        "exclude_vmids": [999],
        "exclude_stopped": true,
        "alert_on_unavailable": true
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        proxmox = report.get("proxmox")
        if not isinstance(proxmox, dict) or not proxmox:
            # An empty list, not None: the push path keeps the stored details of a
            # result without any, and the desktop would go on showing the old VMs.
            return "unknown", "No Proxmox data in report", {"_details": {"vms": []}}

        # Only a JSON false is an outage: null, 0 or "false" let the VMs decide.
        if proxmox.get("available", True) is False or proxmox.get("error"):
            msg, code = _outage_message("Proxmox", proxmox, _PROXMOX_ERRORS)
            # Only a real False switches the alert off; anything else keeps the default.
            alert = config.get("alert_on_unavailable", True) is not False
            details = {"available": False, "error": code, "vms": []}
            return ("warning" if alert else "unknown"), msg, {"_details": details}

        vms = capped_objects(proxmox.get("vms"))
        cluster = _key_text(proxmox.get("cluster_name"))
        if not vms:
            return (
                "ok",
                "No VMs/CTs found",
                {
                    "_details": {"available": True, "error": None, "vms": []},
                    "_objects": {"complete": whole_list(proxmox.get("vms")), "items": []},
                },
            )

        max_age_hours = config.get("max_backup_age_hours", 26)
        exclude_vmids = exclusions(
            config, "exclude_vmids", _vmid_patterns(config.get("exclude_vmids"))
        )
        # Only a real False includes stopped VMs: a non-bool stored before the strict
        # boundary is the default, as the check editor shows it.
        exclude_stopped = config.get("exclude_stopped", True) is not False
        max_age_seconds = max_age_hours * 3600
        now = time.time()

        no_backup = []
        outdated = []
        ok_count = 0
        vm_details = []
        # The guests an exclusion or exclude_stopped leaves out (R-1534), in a list of their own:
        # a desktop up to 0.48.x reads a row in vms with an unknown state as "ok".
        unrated_details = []
        guests: list[dict | None] = []

        # One pass classifies each VM and builds the UI detail row, so the
        # exclude filters and age calculation live in a single place.
        for vm in vms:
            # A field of the wrong JSON type (a broken agent) counts as missing (R-0517); an
            # unreadable backup time is no backup.
            vmid = _whole_number(vm.get("vmid"))
            # Type and name go into the message and into _details, which the desktop reads with
            # every other check in one answer: only a string, capped and on one line.
            vm_type = cap_agent_text(vm.get("type")) or "vm"
            name = cap_agent_text(vm.get("name")) or "?"
            label = f"{vm_type.upper()} {vmid} ({name})"
            # A guest without a VMID has no name a pattern could match, "*" included.
            source = None if vmid is None else excluded_by(str(vmid), exclude_vmids)
            last_ts = agent_number(vm.get("last_backup_ts"))
            detail = {
                "vmid": vmid,
                "name": name,
                "type": vm_type,
                "lastBackupTs": last_ts,
                **_backup_details(vm),
            }
            if source is not None:
                age = _backup_age(last_ts, now)
                unrated = _guest_object(vmid, label, NOT_COLLECTED, "", cluster, age)
                guests.append(excluded_object(unrated, source))
                unrated_details.append({**detail, "reason": "excluded"})
                continue
            if exclude_stopped and vm.get("status") != "running":
                # A rule, not an exception (ADR 0004 §10): the guest is there, its backup is
                # not rated.
                reason = "Not running, backup not rated"
                age = _backup_age(last_ts, now)
                guests.append(_guest_object(vmid, label, NOT_COLLECTED, reason, cluster, age))
                unrated_details.append({**detail, "reason": "stopped"})
                continue

            vm_status = "ok"
            age_hours = None

            if last_ts is None:
                vm_status = "missing"
                no_backup.append(label)
                guests.append(_guest_object(vmid, label, "critical", "No backup", cluster))
            elif (now - last_ts) > max_age_seconds:
                vm_status = "outdated"
                age_hours = round((now - last_ts) / 3600)
                outdated.append(f"{label}: {age_hours}h old")
                age = _backup_age(last_ts, now, max_age_hours, "warning")
                guests.append(
                    _guest_object(vmid, label, "warning", f"{age_hours}h old", cluster, age)
                )
            else:
                ok_count += 1
                age = _backup_age(last_ts, now, max_age_hours, "ok")
                guests.append(_guest_object(vmid, label, "ok", "Backup up to date", cluster, age))

            vm_details.append({**detail, "backupStatus": vm_status, "ageHours": age_hours})

        reasons = [row["reason"] for row in unrated_details]
        metrics = {
            "proxmox_backup_ok": ok_count,
            "proxmox_backup_missing": len(no_backup),
            "proxmox_backup_outdated": len(outdated),
            "proxmox_backup_excluded": reasons.count("excluded"),
            "proxmox_backup_stopped": reasons.count("stopped"),
            "_details": {
                "available": True,
                "error": None,
                "vms": vm_details,
                "unrated": unrated_details,
            },
            "_objects": {
                "complete": whole_list(proxmox.get("vms")) and None not in guests,
                "items": [guest for guest in guests if guest is not None],
            },
        }

        if no_backup:
            msg = "No backup: " + join_capped(no_backup)
            if outdated:
                msg += "; Outdated: " + join_capped(outdated)
            return "critical", msg, metrics

        if outdated:
            return "warning", "Outdated backups: " + join_capped(outdated), metrics

        return "ok", f"All {ok_count} VMs/CTs have up-to-date backups", metrics


def _pool_capacity(pool: dict) -> int | float:
    """capacity_percent of a pool; anything but a JSON number counts as missing, i.e. 0
    (R-0517). The health still counts."""
    cap = agent_number(pool.get("capacity_percent"))
    return 0 if cap is None else cap


def _pool_name(pool: dict) -> str:
    """name of a pool as message and _details show it: only a string, capped and on one line
    by cap_agent_text, else "?". The metric name still reads the raw value."""
    return cap_agent_text(pool.get("name")) or "?"


# The scrub states and the vdev limit of the agent (parseZpoolStatus, maxZpoolVdevErrors).
_SCRUB_STATES = frozenset({"SCANNING", "PAUSED", "FINISHED", "CANCELED"})
_MAX_VDEV_ERRORS = 32
_VDEV_COUNTERS = ("read", "write", "checksum")

# Default days after the end of the last finished scrub (R-1230): OpenZFS and the distributions
# scrub monthly (zfsutils-linux cron, zfs-scrub-monthly timers), so 35 days is one missed run.
# A check config overrides them (scrub_warn_days, scrub_crit_days, R-1570).
_SCRUB_WARN_DAYS = 35
_SCRUB_CRIT_DAYS = 60
# Pool states of zpoolprops(7) health that mean lost redundancy or lost data access.
_BAD_POOL_HEALTH = ("FAULTED", "OFFLINE", "UNAVAIL", "DEGRADED", "SUSPENDED", "REMOVED")
_POOL_STATUS = ("ok", "warning", "critical")


def _counter(value: object) -> int | None:
    """An error counter from the report: a whole number from 0, else None."""
    number = _whole_number(value)
    return number if number is not None and number >= 0 else None


def _zfs_details(pool: dict) -> dict:
    """The details of a pool, for _details only and each only when usable: the fragmentation as a
    whole number 0-100; the last scrub with a known state, its errors as a counter and its end as
    a whole number from 1; of the first _MAX_VDEV_ERRORS vdev objects those whose three counters
    are counters, the name as cap_agent_text gives it or "?"."""
    details: dict = {}
    fragmentation = _whole_number(pool.get("fragmentation_percent"))
    if fragmentation is not None and 0 <= fragmentation <= 100:
        details["fragmentationPercent"] = fragmentation
    scrub = pool.get("scrub")
    if isinstance(scrub, dict):
        state = scrub.get("state")
        errors = _counter(scrub.get("errors"))
        if isinstance(state, str) and state in _SCRUB_STATES and errors is not None:
            details["scrub"] = {"state": state, "errors": errors}
            end = _positive(scrub.get("end"))
            if end is not None:
                details["scrub"]["end"] = end
    vdevs = []
    for vdev in capped_objects(pool.get("vdev_errors"), _MAX_VDEV_ERRORS):
        counts = {key: _counter(vdev.get(key)) for key in _VDEV_COUNTERS}
        if None not in counts.values():
            vdevs.append({"name": cap_agent_text(vdev.get("name")) or "?", **counts})
    if vdevs:
        details["vdevErrors"] = vdevs
    return details


def _pool_metrics(
    pool: dict, details: dict, faulty: bool, cap_warn: float, cap_crit: float
) -> list[dict]:
    """Fill level and vdev errors of a pool as the check rated them (R-1560). The level only when
    the agent sent a number (it is rated as 0 otherwise); the errors, the read, write and checksum
    counts of the vdevs the agent names, only when zpool status gave the pool's details: the agent
    sends a pool without a scrub and without vdev errors like one it could not read."""
    metrics = []
    used = agent_number(pool.get("capacity_percent"))
    if used is not None:
        level = "critical" if used >= cap_crit else "warning" if used >= cap_warn else "ok"
        metrics.append(
            {
                "key": "used",
                "value": used,
                "unit": "%",
                "warn": cap_warn,
                "crit": cap_crit,
                "status": level,
            }
        )
    if "scrub" in details or "vdevErrors" in details:
        errors = sum(v[k] for v in details.get("vdevErrors", []) for k in _VDEV_COUNTERS)
        status = "warning" if faulty else "ok"
        metrics.append({"key": "errors", "value": errors, "warn": 1, "status": status})
    return metrics


def _pool_attributes(pool: dict) -> list[dict]:
    """Health and size of a pool as zpool list prints them."""
    return [
        {"key": key, "value": value}
        for key, value in (
            ("health", cap_agent_text(pool.get("health"))),
            ("size", cap_agent_text(pool.get("size"))),
        )
        if value
    ]


class ZfsHealthChecker:
    """Checks ZFS pool health, capacity, the age of the last scrub and vdev errors.

    Config example:
    {
        "capacity_warn": 80,
        "capacity_crit": 90,
        "scrub_warn_days": 35,
        "scrub_crit_days": 60,
        "alert_on_unavailable": true
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        zfs = report.get("zfs")
        if not isinstance(zfs, dict) or not zfs:
            # An empty list, not None: the push path keeps the stored details of a
            # result without any, and the desktop would go on showing the old pools.
            return "unknown", "No ZFS data in report", {"_details": {"pools": []}}

        # Only a JSON false is an outage: null, 0 or "false" let the pools decide.
        if zfs.get("available", True) is False or zfs.get("error"):
            msg, code = _outage_message("ZFS", zfs, _ZFS_ERRORS)
            # Only a real False switches the alert off; anything else keeps the default.
            alert = config.get("alert_on_unavailable", True) is not False
            details = {"available": False, "error": code, "pools": []}
            return ("warning" if alert else "unknown"), msg, {"_details": details}

        pools = capped_objects(zfs.get("pools"))
        if not pools:
            return (
                "ok",
                "No ZFS pools found",
                {
                    "_details": {"available": True, "error": None, "pools": []},
                    "_objects": {"complete": whole_list(zfs.get("pools")), "items": []},
                },
            )

        cap_warn = config.get("capacity_warn", 80)
        cap_crit = config.get("capacity_crit", 90)
        scrub_warn = config.get("scrub_warn_days", _SCRUB_WARN_DAYS)
        scrub_crit = config.get("scrub_crit_days", _SCRUB_CRIT_DAYS)
        now = time.time()

        status = "ok"
        problems = []
        metrics = {}
        objects = []

        for pool in pools:
            name = pool.get("name", "?")
            shown_name = _pool_name(pool)
            health = pool.get("health", "UNKNOWN")
            cap = _pool_capacity(pool)
            metrics[f"zfs_capacity_{safe_metric_part(name)}"] = cap
            pool_status = "ok"
            first_problem = len(problems)

            if health in _BAD_POOL_HEALTH:
                problems.append(f"{shown_name}: {health}")
                pool_status = "critical"

            if cap >= cap_crit:
                problems.append(f"{shown_name}: {cap}% full (>={cap_crit}%)")
                pool_status = "critical"
            elif cap >= cap_warn:
                problems.append(f"{shown_name}: {cap}% full (>={cap_warn}%)")
                if pool_status != "critical":
                    pool_status = "warning"

            # Rated from the details as the desktop shows them, so a field it leaves out is not
            # rated either. Only a finished scrub has an age: a running or paused one, a canceled
            # one and a resilver (the agent sends no scrub for it) are not rated.
            details = _zfs_details(pool)
            scrub = details.get("scrub", {})
            if scrub.get("state") == "FINISHED" and "end" in scrub:
                days = int((now - scrub["end"]) // 86400)
                if days >= scrub_crit:
                    problems.append(f"{shown_name}: last scrub {days} days ago (>={scrub_crit})")
                    pool_status = "critical"
                elif days >= scrub_warn:
                    problems.append(f"{shown_name}: last scrub {days} days ago (>={scrub_warn})")
                    if pool_status != "critical":
                        pool_status = "warning"
            if scrub.get("errors", 0) > 0:
                problems.append(f"{shown_name}: scrub found {scrub['errors']} error(s)")
                if pool_status != "critical":
                    pool_status = "warning"
            faulty = [v for v in details.get("vdevErrors", []) if any(v[k] for k in _VDEV_COUNTERS)]
            if faulty:
                problems.append(f"{shown_name}: errors on {len(faulty)} vdev(s)")
                if pool_status != "critical":
                    pool_status = "warning"

            status = max(status, pool_status, key=_POOL_STATUS.index)
            if len(problems) > first_problem:
                reason = problems[first_problem].removeprefix(f"{shown_name}: ")
            else:
                reason = cap_agent_text(health) or "UNKNOWN"
            objects.append(
                {
                    "kind": "pool",
                    "id": shown_name,
                    "name": shown_name,
                    "status": pool_status,
                    "reason": reason,
                    "metrics": _pool_metrics(pool, details, bool(faulty), cap_warn, cap_crit),
                    "attributes": _pool_attributes(pool),
                }
            )

        metrics["_details"] = {
            "available": True,
            "error": None,
            "pools": [
                {
                    "name": _pool_name(p),
                    # The rating above reads the raw health; _details only gets a capped string.
                    "health": cap_agent_text(p.get("health")) or "UNKNOWN",
                    "capacityPercent": _pool_capacity(p),
                    **_zfs_details(p),
                }
                for p in pools
            ],
        }
        metrics["_objects"] = {"complete": whole_list(zfs.get("pools")), "items": objects}

        if problems:
            return status, join_capped(problems, "; "), metrics

        pool_summary = join_capped([f"{_pool_name(p)} {_pool_capacity(p)}%" for p in pools])
        return "ok", f"All pools ONLINE: {pool_summary}", metrics


# docker ps prints the exit code into the status text: "Exited (3) 2 minutes ago". No exit
# code has more than 10 digits; a longer one (a broken agent) does not match and counts as
# missing, instead of failing the evaluation in int() (R-0517).
_PS_EXITED = re.compile(r"exited \((-?\d{1,10})\)", re.IGNORECASE)

# 128+SIGTERM and 128+SIGKILL: how docker stop ends an app that does not exit 0 on
# TERM, or ignores it until the stop timeout kills it. A stop, not a crash (Kevin
# 2026-10-17); an OOM kill also ends in 137 and is caught by oom_killed first.
_STOP_SIGNAL_EXITS = (137, 143)


def _ps_status(c: dict) -> str:
    """The docker ps status text; anything but a string counts as none (R-0507)."""
    status = c.get("status")
    return status if isinstance(status, str) else ""


def _container_exit_code(c: dict) -> int | None:
    exit_code = _whole_number(c.get("exit_code"))
    if exit_code is not None:
        return exit_code
    # Agents before R-0419 send no exit_code; their ps status text carries it. An exit_code
    # that is no whole JSON number counts as missing (R-0517).
    m = _PS_EXITED.match(_ps_status(c))
    return int(m.group(1)) if m else None


def _rate_container(c: dict, state: str, prev_restart_count: int | None) -> tuple[str, str | None]:
    """(category, reason code) of one container, after the table "Bewertung je
    Container" of docs/features/monitoring-silent-outages.md: the end decides, the
    restart policy only tells a deliberate stop from a crash."""
    if state == "running":
        if "health" in c:
            unhealthy = c["health"] == "unhealthy"
        else:  # agent before R-0419: only the ps status text carries it
            unhealthy = "unhealthy" in _ps_status(c).lower()
        if unhealthy:
            return "warning", "unhealthy"
        # A restart between two pushes raises the count; a manual start resets it to 0.
        count = _whole_number(c.get("restart_count"))
        if count is not None and isinstance(prev_restart_count, int) and count > prev_restart_count:
            return "warning", "restarted"
        return "ok", None
    if state in ("restarting", "dead"):
        return "critical", state
    if state == "paused":
        return "warning", "paused"
    if state == "created":
        # A failed first start leaves the container created, with the runtime's exit
        # code (127 for a missing command, Docker 29.8.1); never started is exit 0.
        if _container_exit_code(c):
            return "critical", "start_failed"
        return "stopped", "created"
    if state == "removing":
        return "stopped", "stopped"
    if state == "exited":
        if c.get("oom_killed"):
            return "critical", "oom"
        # always/unless-stopped restart a crashed container, so exited there means
        # stopped by hand (Docker ignores the policy until the next manual start).
        if c.get("restart_policy") in ("always", "unless-stopped"):
            return "stopped", "stopped"
        exit_code = _container_exit_code(c)
        if exit_code and exit_code not in _STOP_SIGNAL_EXITS:
            return "critical", f"exit:{exit_code}"
        return "stopped", "stopped"
    return "warning", "unknown_state"


def _problem_text(name: str, reason: str, state: str) -> str:
    return f"{name}: {_problem_reason(reason, state)}"


def _problem_reason(reason: str, state: str) -> str:
    if reason.startswith("exit:"):
        return f"exited with code {reason[5:]}"
    if reason == "oom":
        return "OOM-killed"
    if reason == "start_failed":
        return "failed to start"
    if reason == "unknown_state":
        return f"unknown state {state!r}"
    return reason


def _compose_ident(c: dict) -> str | None:
    """`<project>/<service>/<number>` of a compose container (ADR 0004 §4), which a recreation
    keeps; None unless the agent sent all three (the number since R-1639, from 1)."""
    project = _key_text(c.get("compose_project"))
    service = _key_text(c.get("compose_service"))
    number = _whole_number(c.get("compose_number"))
    if project is None or service is None or number is None or number < 1:
        return None
    if "/" in project or "/" in service:  # the key would no longer split back (R-1663)
        return None
    return f"{project}/{service}/{number}"


def _container_object(
    name: str, category: str, reason: str | None, state: str, ident: str | None, c: dict
) -> dict:
    """The object of a rated container (R-1559). A compose container is keyed by its compose
    identity (stable); any other by its name, which a recreated container may change.
    A container stopped on purpose is ok (ADR 0004 §6.3); an ok reason stays fixed. Its values
    are those of _container_values."""
    if category in ("critical", "warning"):
        status, text = category, _problem_reason(reason or "", state)
    elif category == "stopped":
        status, text = "ok", "Not started" if reason == "created" else "Stopped"
    else:
        status, text = "ok", "Running"
    return {
        "kind": "container",
        "id": ident or name,
        "name": name,
        "status": status,
        "reason": text,
        "stable": ident is not None,
        **_container_values(c),
    }


def _container_values(c: dict) -> dict:
    """State and restart count of a container as the agent reports them, image and compose
    project as attributes (R-1560). No limit and no status: the state is rated together with
    exit code, policy and health, a restart by a rising count, neither by a value over a limit."""
    metrics = []
    state = c.get("state")
    shown_state = cap_agent_text(state.lower()) if isinstance(state, str) else None
    if shown_state:
        metrics.append({"key": "state", "value": shown_state})
    restarts = _counter(c.get("restart_count"))
    if restarts is not None:
        metrics.append({"key": "restarts", "value": restarts})
    attributes = [
        {"key": key, "value": value}
        for key, value in (
            ("image", cap_agent_text(c.get("image"))),
            ("compose_project", cap_agent_text(c.get("compose_project"))),
        )
        if value
    ]
    return {"metrics": metrics, "attributes": attributes}


# The agent's limit on the published ports per container (maxDockerPorts).
_MAX_DOCKER_PORTS = 64


def _docker_details(c: dict) -> dict:
    """The details of a container, for _details only and each only when usable: compose project
    and service as cap_agent_text gives them, of the first _MAX_DOCKER_PORTS ports the strings
    likewise, the start time as a whole number from 1."""
    details: dict = {}
    for key in ("compose_project", "compose_service"):
        text = cap_agent_text(c.get(key))
        if text:
            details[key] = text
    ports = c.get("ports")
    if isinstance(ports, list):
        shown = [text for port in ports[:_MAX_DOCKER_PORTS] if (text := cap_agent_text(port))]
        if shown:
            details["ports"] = shown
    started_at = _positive(c.get("started_at"))
    if started_at is not None:
        details["started_at"] = started_at
    return details


class DockerHealthChecker:
    """Checks Docker container status.

    Config example:
    {
        "ignore_containers": ["watchtower"],
        "alert_on_unavailable": true
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        """`prev_details` is this check's previous `_details` blob (state.details): a
        container whose restart_count rose since then restarted between two pushes."""
        docker = report.get("docker")
        if not isinstance(docker, dict) or not docker:
            # An empty list, not None: the push path keeps the stored details of a
            # result without any, and the desktop would go on showing the old list.
            return "unknown", "No Docker data in report", {"_details": {"containers": []}}

        # Only a JSON false is an outage: null, 0 or "false" let the containers decide.
        if docker.get("available", True) is False or docker.get("error"):
            msg, code = _outage_message("Docker", docker, _DOCKER_ERRORS)
            # Only a real False switches the alert off; anything else keeps the default.
            alert = config.get("alert_on_unavailable", True) is not False
            details = {"available": False, "error": code, "containers": []}
            return ("warning" if alert else "unknown"), msg, {"_details": details}

        containers = capped_objects(docker.get("containers"))
        if not containers:
            return (
                "ok",
                "No containers found",
                {
                    "_details": {"available": True, "error": None, "containers": []},
                    "_objects": {"complete": whole_list(docker.get("containers")), "items": []},
                },
            )

        ignore = exclusions(
            config, "ignore_containers", exact_patterns(config.get("ignore_containers"))
        )
        # The agent sends the 12-char short ID as a string; any other entry or ID (a list is
        # not even hashable) has no previous value instead of failing the whole evaluation.
        prev = (prev_details or {}).get("containers")
        prev_restarts = {
            p["id"]: p.get("restart_count")
            for p in (prev if isinstance(prev, list) else [])
            if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]
        }

        critical_problems = []
        warning_problems = []
        ok_count = 0
        running = 0
        stopped = 0
        container_details = []
        objects = []

        for c in containers:
            cid = c.get("id")
            # A name or state that is no string (a broken agent, R-0507) counts as missing.
            name = c.get("name")
            if not isinstance(name, str):
                name = cid if isinstance(cid, str) else "?"
            source = excluded_by(name, ignore)
            if source is not None:
                unrated = _container_object(
                    cap_agent_text(name) or "?", "ok", None, "", _compose_ident(c), c
                )
                objects.append(excluded_object(unrated, source))
                continue

            state = c.get("state")
            state = state.lower() if isinstance(state, str) else ""
            # _details stores the ID capped like the name, and the previous details are the
            # stored ones: the lookup goes by the capped ID, so an ID the cap changes keeps its
            # previous value.
            shown_id = cap_agent_text(cid)
            prev_count = prev_restarts.get(shown_id) if shown_id else None
            category, reason = _rate_container(c, state, prev_count)
            # The ignore list and the rating read the full name and state; message and details
            # only get a capped copy, the message goes unchanged into webhook and mail (R-0508).
            shown_name = cap_agent_text(name) or ""
            shown_state = cap_agent_text(state) or ""
            if state == "running":
                running += 1
            if category == "critical":
                critical_problems.append(_problem_text(shown_name, reason, shown_state))
            elif category == "warning":
                warning_problems.append(_problem_text(shown_name, reason, shown_state))
            elif category == "stopped":
                stopped += 1
            else:
                ok_count += 1

            container_details.append(
                {
                    "id": shown_id,
                    "name": shown_name,
                    "image": cap_agent_text(c.get("image")) or "",
                    "state": shown_state,
                    "category": category,
                    "reason": reason,
                    "exit_code": _container_exit_code(c),
                    "restart_count": _whole_number(c.get("restart_count")),
                    **_docker_details(c),
                }
            )
            objects.append(
                _container_object(
                    shown_name or "?", category, reason, shown_state, _compose_ident(c), c
                )
            )

        metrics = {
            "docker_ok": ok_count,
            "docker_critical": len(critical_problems),
            "docker_warning": len(warning_problems),
        }
        metrics["_details"] = {"available": True, "error": None, "containers": container_details}
        metrics["_objects"] = {"complete": whole_list(docker.get("containers")), "items": objects}

        counts = f"{running} running, {stopped} stopped"
        if critical_problems:
            msg = "Container problems: " + join_capped(critical_problems)
            if warning_problems:
                msg += "; warnings: " + join_capped(warning_problems)
            return "critical", f"{msg} ({counts})", metrics

        if warning_problems:
            return (
                "warning",
                f"Container warnings: {join_capped(warning_problems)} ({counts})",
                metrics,
            )

        if stopped or not running:
            return "ok", counts, metrics
        return "ok", f"All {running} containers running", metrics
