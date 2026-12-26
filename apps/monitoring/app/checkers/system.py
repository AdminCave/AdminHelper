# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
System-state checker.

Rates the system_state block of the agent report (Linux, report version 3): reboot
required, clock not synchronized, pending security updates, OOM kills since the last
report. The agent sends each field only when it could determine it.
"""

from __future__ import annotations

from app.checkers.agent import (
    NOT_COLLECTED,
    agent_number,
    cap_agent_text,
    capped_objects,
    join_capped,
)

# The NTP client needs a while after boot until the kernel reports the clock as
# synchronized; rating it earlier would turn every reboot into a short alert
# (Kevin 2026-10-19: from 15 min of uptime on).
_TIME_SYNC_GRACE_SECONDS = 900


def _flag(value: object) -> bool | None:
    """A yes/no field of the block: only a JSON bool; anything else counts as missing."""
    return value if isinstance(value, bool) else None


def _count(value: object) -> int | None:
    """A counter of the block: an int that agent_number accepts (the agent sends Go ints);
    a fraction, a bool or a string counts as missing (R-0517)."""
    number = agent_number(value)
    return number if isinstance(number, int) else None


def _on(config: dict, key: str) -> bool:
    """Only a real False switches a point off; anything else keeps the default."""
    return config.get(key, True) is not False


# The agent names at most 100 packages per list and 10 OOM-killed processes (updates.go
# maxPackageNames, system_linux.go maxOOMProcesses); the same caps here, so a broken or
# hijacked agent cannot grow the stored details beyond them.
_MAX_PACKAGE_NAMES = 100
_MAX_OOM_PROCESSES = 10


def _names(value: object) -> list[str] | None:
    """A name list of the block (security_packages, reboot_packages): the non-empty strings
    among the first _MAX_PACKAGE_NAMES, each cut by cap_agent_text; None for anything but a
    list, or a list without one."""
    if not isinstance(value, list):
        return None
    names = [name for entry in value[:_MAX_PACKAGE_NAMES] if (name := cap_agent_text(entry))]
    return names or None


def _oom_processes(value: object) -> list[dict] | None:
    """oom_processes of the block: the first _MAX_OOM_PROCESSES objects with a pid from 1 and
    a name, the name cut by cap_agent_text; an unusable entry takes no place. None without
    one."""
    processes = []
    for entry in capped_objects(value):
        pid = _count(entry.get("pid"))
        name = cap_agent_text(entry.get("name"))
        if pid is not None and pid > 0 and name:
            processes.append({"pid": pid, "name": name})
            if len(processes) == _MAX_OOM_PROCESSES:
                break
    return processes or None


def _named(block: dict) -> dict:
    """The names behind the counts, for the details only: the message (and with it mail and
    webhook) never carries them. A field only when the agent sent a usable one, so the details
    of an older agent stay as they were."""
    named = {
        "security_packages": _names(block.get("security_packages")),
        "reboot_packages": _names(block.get("reboot_packages")),
        "oom_processes": _oom_processes(block.get("oom_processes")),
    }
    return {key: value for key, value in named.items() if value is not None}


# The reason of a point the check's config turns off: the host has it, the check does not rate
# it (a rule, ADR 0004 §10).
_TURNED_OFF = "Not rated, turned off in the check"
# Pending security updates from this count on are a warning; the object shows it as the
# threshold of its count (R-1560).
_SECURITY_UPDATES_WARN = 1


def _point_metric(key: str, value: bool | int, status: str | None) -> dict:
    """The metric of a system_state object (R-1560): the count of security updates, else yes
    or no. Its threshold and status only when the check rates the point."""
    metric: dict = {
        "key": key,
        "value": ("yes" if value else "no") if isinstance(value, bool) else value,
    }
    if status is not None:
        if key == "security":
            metric["warn"] = _SECURITY_UPDATES_WARN
        metric["status"] = status
    return metric


def _system_objects(config: dict, reboot, synced, updates, problems: list[str]) -> dict:
    """The object result of system_state (R-1559): reboot, updates and clock, each only when
    the agent read it, bad as the rating's problems say; the OOM count is an event, no object
    (the result's `rest`). Complete only with all three: the agent leaves a field out when it
    cannot read it, which must not mark the object gone. Each shows the value it was rated by
    (R-1560); the agent reports no clock offset and no count of all updates."""
    points = (
        (
            "reboot",
            "Reboot",
            "check_reboot",
            "reboot",
            reboot,
            "Reboot required",
            "No reboot required",
            "required",
        ),
        (
            "updates",
            "Security updates",
            "check_security_updates",
            "security_updates",
            updates,
            f"{updates} security updates pending",
            "No security updates pending",
            "security",
        ),
        (
            "clock",
            "Clock",
            "check_time_sync",
            "time_sync",
            synced,
            "Clock not synchronized",
            "Synchronized" if synced else "Not synchronized yet after boot",
            "synced",
        ),
    )
    items = []
    for kind, name, switch, rated, value, problem, fine, key in points:
        if value is None:
            continue
        if not _on(config, switch):
            status, reason = NOT_COLLECTED, _TURNED_OFF
        elif rated in problems:
            status, reason = "warning", problem
        else:
            status, reason = "ok", fine
        metric = _point_metric(key, value, None if status == NOT_COLLECTED else status)
        items.append(
            {
                "kind": kind,
                "id": None,
                "name": name,
                "status": status,
                "reason": reason,
                "metrics": [metric],
                "attributes": [],
            }
        )
    return {"complete": len(items) == len(points), "items": items}


class SystemStateChecker:
    """Checks the system state the agent reports. Never critical: each point is a
    maintenance task, not an outage.

    Config example (every point is on unless set to false):
    {
        "check_reboot": true,
        "check_time_sync": true,
        "check_security_updates": true,
        "check_oom": true
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        block = report.get("system_state")
        if not isinstance(block, dict):
            block = {}

        reboot = _flag(block.get("reboot_required"))
        synced = _flag(block.get("time_synchronized"))
        updates = _count(block.get("security_updates"))
        ooms = _count(block.get("oom_kills"))
        if reboot is None and synced is None and updates is None and ooms is None:
            # No block, or one without a single usable field (empty, only wrong types or
            # unknown keys): there is nothing to rate, so "System state OK" would claim too
            # much. Details with every value null, not None: the push path keeps the stored
            # details of a result without any, and the desktop would go on showing the
            # values of an older report.
            details = {
                "reboot_required": None,
                "time_synchronized": None,
                "security_updates": None,
                "oom_kills": None,
                "problems": [],
            }
            # Unread, not gone: the objects keep their state.
            metrics = {"_details": details, "_objects": {"complete": False, "items": []}}
            return "ok", "Not evaluated: no system state in report", metrics

        uptime = agent_number(report.get("uptime_seconds"))

        problems: list[str] = []
        messages: list[str] = []
        if _on(config, "check_reboot") and reboot is True:
            problems.append("reboot")
            messages.append("Reboot required")
        if (
            _on(config, "check_time_sync")
            and synced is False
            and (uptime is None or uptime >= _TIME_SYNC_GRACE_SECONDS)
        ):
            problems.append("time_sync")
            messages.append("Clock not synchronized")
        if (
            _on(config, "check_security_updates")
            and updates is not None
            and updates >= _SECURITY_UPDATES_WARN
        ):
            problems.append("security_updates")
            messages.append(f"{updates} security updates pending")
        objects = _system_objects(config, reboot, synced, updates, problems)
        if _on(config, "check_oom") and ooms is not None and ooms > 0:
            problems.append("oom")
            messages.append(f"{ooms} OOM kills since last report")
            objects["rest"] = messages[-1]

        details = {
            "reboot_required": reboot,
            "time_synchronized": synced,
            "security_updates": updates,
            "oom_kills": ooms,
            "problems": problems,
            **_named(block),
        }
        metrics = {
            "_details": details,
            "_objects": objects,
        }
        if problems:
            return "warning", join_capped(messages, "; "), metrics
        return "ok", "System state OK", metrics
