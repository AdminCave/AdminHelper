# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
SMART disk health checker.

Evaluates SMART data from the agent report (push-only).
Supports ATA (HDD + SSD) and NVMe protocols.
Without disks the agent sends smart_absent with the reason instead of a smart key.
Three outcomes besides a rating (Kevin 2026-11-18): data that was not collected (no
smartctl, no disk, a VM) is info; data that could not be read (a failed query, a disk
without a SMART verdict) is unknown; neither is an error.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.checkers.agent import (
    NOT_COLLECTED,
    agent_number,
    cap_agent_text,
    capped_objects,
    entry_number,
    entry_text,
    exact_patterns,
    excluded_by,
    excluded_object,
    exclusions,
    join_capped,
    whole_list,
)
from app.core.time import iso_utc
from app.core.victoria import safe_metric_part

# NVMe critical_warning Bit-Feld laut NVMe Base Spec 1.4, Figure 94.
NVME_CRITICAL_BITS = {
    0x01: "spare_capacity_below_threshold",
    0x02: "temperature_above_threshold",
    0x04: "nvm_subsystem_reliability_degraded",
    0x08: "media_read_only",
    0x10: "volatile_memory_backup_failed",
    0x20: "persistent_memory_region_unreliable",
}


def _decode_nvme_critical_warning(bits: int) -> list[str]:
    """Translates the NVMe critical_warning bit field into readable reasons."""
    if not bits:
        return []
    return [name for mask, name in NVME_CRITICAL_BITS.items() if bits & mask]


_SEVERITY_RANK = {"ok": 0, "unknown": 1, "warning": 2, "critical": 3}


def _worse(a: str, b: str) -> str:
    """The more severe of two SMART categories (critical > warning > unknown > ok)."""
    return a if _SEVERITY_RANK[a] >= _SEVERITY_RANK[b] else b


# smart_absent.reason codes of the agent (R-0419). scan_failed also covers found
# devices of which none gave readable SMART data, hence "query", not "scan".
_ABSENT_MESSAGES = {
    "not_installed": ("info", "No SMART data: smartctl is not installed"),
    "scan_failed": ("unknown", "No SMART data: the SMART query failed"),
    "no_devices": ("info", "No SMART data: no SMART-capable devices found"),
}


def _absent_result(report: dict) -> tuple[str, str, dict | None]:
    # No disk: not collected (info) or not readable (unknown); smart_absent says which.
    absent = report.get("smart_absent")
    reason = absent.get("reason") if isinstance(absent, dict) else None
    # The str check keeps an unhashable reason (a list) out of the dict lookup.
    if isinstance(reason, str) and reason in _ABSENT_MESSAGES:
        status, message = _ABSENT_MESSAGES[reason]
        # Details, not None: the push path keeps stored details of a result
        # without any, and the desktop would go on showing the old disks.
        return status, message, {"_details": {"absent": reason}}
    # An agent before R-0419 or an unknown reason.
    return "info", "No SMART data (VM or smartctl not available)", None


def _smart_thresholds(config: dict) -> tuple[dict, dict]:
    """(attribute thresholds, (warn, crit) temperature per kind class)."""
    thresholds = {
        "reallocated_warn": config.get("reallocated_warn", 1),
        "reallocated_crit": config.get("reallocated_crit", 10),
        "pending_warn": config.get("pending_warn", 1),
        "pending_crit": config.get("pending_crit", 5),
        "nvme_spare_warn": config.get("nvme_spare_warn", 20),
        "nvme_spare_crit": config.get("nvme_spare_crit", 10),
        "nvme_used_warn": config.get("nvme_used_warn", 90),
        "nvme_used_crit": config.get("nvme_used_crit", 100),
    }
    temp_thresholds = {
        "HDD": (config.get("temp_hdd_warn", 55), config.get("temp_hdd_crit", 60)),
        "SATA-SSD": (config.get("temp_ssd_warn", 60), config.get("temp_ssd_crit", 70)),
        "NVMe": (config.get("temp_nvme_warn", 65), config.get("temp_nvme_crit", 75)),
    }
    return thresholds, temp_thresholds


def _check_common(
    disk: dict,
    label: str,
    passed: bool | None,
    ec: int,
    temp: int,
    temp_warn,
    temp_crit,
    base: dict | None = None,
) -> tuple[str, list[str], list[str]]:
    """Checks for every protocol: SMART verdict, uncorrectables, the smartctl exit
    code and the temperature. Returns (category, critical, warning) like _check_ata;
    without a verdict (passed None) the category is at least unknown."""
    crit, warn = [], []
    category = "ok"

    # Universal checks (ATA + NVMe)
    if passed is None:
        category = "unknown"
    elif not passed:
        crit.append(f"{label}: SMART FAILED")
        category = "critical"

    value, rise = _rise(disk, "reported_uncorrect", {} if base is None else base)
    if rise > 0:
        crit.append(_counted(label, value, rise, "reported uncorrectable"))
        category = "critical"

    uncorrectable = entry_number(disk, "uncorrectable", 0)
    if uncorrectable > 0:
        crit.append(f"{label}: {uncorrectable} offline uncorrectable")
        category = "critical"

    # Evaluate smartctl exit code (bit flags).
    # Bit 0x10 = prefail attribute below threshold → critical.
    # Bits 0x20 (past), 0x40 (error log), 0x80 (selftest fail) → warning.
    if ec & 0x10:
        crit.append(f"{label}: prefail attribute below threshold (smartctl 0x10)")
        category = "critical"
    if ec & 0x20:
        warn.append(f"{label}: threshold exceeded in the past (smartctl 0x20)")
        category = _worse(category, "warning")
    if ec & 0x40:
        warn.append(f"{label}: error log entries (smartctl 0x40)")
        category = _worse(category, "warning")
    if ec & 0x80:
        warn.append(f"{label}: self-test failed (smartctl 0x80)")
        category = _worse(category, "warning")

    # Temperature per kind class
    if temp >= temp_crit:
        crit.append(f"{label}: {temp}°C (>={temp_crit}°C)")
        category = "critical"
    elif temp >= temp_warn:
        warn.append(f"{label}: {temp}°C (>={temp_warn}°C)")
        category = _worse(category, "warning")
    return category, crit, warn


def _disk_metrics(smart: list[dict], ignore: list[tuple[str, str]]) -> dict:
    metrics = {}
    for disk in smart:
        device = entry_text(disk, "device", "?")
        # A sleeping disk sent no values: no series rather than zeros.
        if excluded_by(device, ignore) is not None or disk.get("standby") is True:
            continue
        safe_dev = safe_metric_part(device)
        temp_c = entry_number(disk, "temp_c", 0)
        if temp_c > 0:
            metrics[f"smart_temp_{safe_dev}"] = temp_c
        metrics[f"smart_reallocated_{safe_dev}"] = entry_number(disk, "reallocated_sectors", 0)
        metrics[f"smart_pending_{safe_dev}"] = entry_number(disk, "pending_sectors", 0)
    return metrics


def _smart_result(
    critical_problems: list[str],
    warning_problems: list[str],
    unreadable: list[str],
    ok_count: int,
    metrics: dict,
    asleep: int = 0,
) -> tuple[str, str, dict]:
    # A disk without a SMART verdict is named after the problems, never hidden by them.
    unread = "SMART not readable: " + join_capped(unreadable) if unreadable else ""
    sleeping = f", {asleep} asleep" if asleep else ""
    if critical_problems:
        msg = "SMART problems: " + join_capped(critical_problems)
        if warning_problems:
            msg += "; warnings: " + join_capped(warning_problems)
        return "critical", msg + (f"; {unread}" if unread else "") + sleeping, metrics

    if warning_problems:
        msg = "SMART warnings: " + join_capped(warning_problems)
        return "warning", msg + (f"; {unread}" if unread else "") + sleeping, metrics

    if unreadable:
        return "unknown", unread + sleeping, metrics

    return "ok", f"All {ok_count} disks SMART OK{sleeping}", metrics


def _now() -> datetime:
    """When the values of this report were read; whole seconds, as the desktop shows them."""
    return datetime.now(UTC).replace(microsecond=0)


def _prev_disks(prev_details: dict | None) -> dict[str, dict]:
    """The last _details entry of each disk, by its shown device name."""
    disks = prev_details.get("disks") if isinstance(prev_details, dict) else None
    if not isinstance(disks, list):
        return {}
    return {
        d["device"]: d for d in disks if isinstance(d, dict) and isinstance(d.get("device"), str)
    }


# The lifetime counters that rate any value above 0 (R-2145): they rate the rise over the
# baseline the user acknowledged, per disk, so an old error does not alarm for the life of
# the disk. Rebaseline (routers/checks.py) sets it to the values last read.
BASELINE_COUNTERS = ("reported_uncorrect", "udma_crc_errors", "media_errors")


def _prev_baseline(prev_details: dict | None) -> dict[str, dict]:
    """The baseline of the last result, by disk id; anything malformed counts as none."""
    baseline = prev_details.get("baseline") if isinstance(prev_details, dict) else None
    if not isinstance(baseline, dict):
        return {}
    return {
        disk_id: {c: v for c, v in counters.items() if c in BASELINE_COUNTERS and _is_count(v)}
        for disk_id, counters in baseline.items()
        if isinstance(disk_id, str) and isinstance(counters, dict)
    }


def _is_count(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value >= 0


def _rise(disk: dict, counter: str, base: dict) -> tuple[float, float]:
    """(value, rise over the baseline) of a lifetime counter; a counter that fell below its
    baseline (a reset or another disk under the same id) lowers it to the value."""
    value = entry_number(disk, counter, 0)
    start = base.get(counter, 0)
    if value < start:
        base[counter] = start = value
    return value, value - start


def _counted(label: str, value: float, rise: float, what: str) -> str:
    if rise == value:
        return f"{label}: {value} {what}"
    return f"{label}: {value} {what} (+{rise} since the baseline)"


def smart_baseline(disks: list) -> dict[str, dict]:
    """The baseline rebaseline takes from a result's disk details: each disk's lifetime
    counters as last read, by its id (a disk read before R-2145 has none yet)."""
    return {
        d["id"]: {c: d[c] for c in BASELINE_COUNTERS if _is_count(d.get(c))}
        for d in disks
        if isinstance(d, dict) and isinstance(d.get("id"), str)
    }


def _asleep_detail(device: str, prev: dict | None) -> tuple[str, list[str], list[str], dict]:
    """(category, critical, warning, _details entry) of a disk the agent left asleep (R-1569):
    its last read state with the time it was read; its problems go on counting until it is
    read again. Without one: ok, not unreadable, since sleeping is no failed query."""
    shown = cap_agent_text(device) or "?"
    if prev is None:
        return "ok", [], [], {"device": shown, "category": "ok", "standby": True}
    detail = {**prev, "standby": True}
    category = prev.get("category")
    if category not in _SEVERITY_RANK:
        category = "ok"
        detail["category"] = category
    label = f"{shown} ({cap_agent_text(prev.get('model')) or '?'})"
    problem = f"{label}: {category} when last read (asleep)"
    crit = [problem] if category == "critical" else []
    warn = [problem] if category == "warning" else []
    return category, crit, warn, detail


def _level(value: float, warn: float, crit: float) -> str:
    """The level of a measure the checker rates upward, as _check_common, _check_ata and
    _check_nvme compare it."""
    if value >= crit:
        return "critical"
    return "warning" if value >= warn else "ok"


def _disk_metrics_shown(disk: dict, rating: tuple[dict, dict] | None) -> list[dict]:
    """The metrics of a read disk (R-1560) with the thresholds it was rated against and their
    level; without a rating (an excluded disk) the values alone. The agent sends every number
    of either protocol (smart.go): an ATA disk shows its sectors, an NVMe disk its wear, and a
    temperature or a power-on time of 0 is one smartctl did not report."""
    protocol = disk.get("protocol", "ATA")
    kind = entry_text(disk, "kind", "") or ("NVMe" if protocol == "NVMe" else "HDD")
    thresholds, temp_thresholds = rating or ({}, {})
    temp_bounds = temp_thresholds.get(kind, temp_thresholds.get("HDD"))
    # (key, field, unit, (warn, crit) or None, shown only above 0)
    shown: list[tuple[str, str, str | None, tuple | None, bool]] = [
        ("temp", "temp_c", "°C", temp_bounds, True)
    ]
    if protocol == "ATA":
        shown += [
            ("realloc", "reallocated_sectors", None, _bounds(thresholds, "reallocated"), False),
            ("pending", "pending_sectors", None, _bounds(thresholds, "pending"), False),
        ]
    elif protocol == "NVMe":
        shown.append(("wear", "percentage_used", "%", _bounds(thresholds, "nvme_used"), False))
    shown.append(("hours", "power_on_hours", "h", None, True))

    metrics = []
    for key, field, unit, bounds, positive in shown:
        value = agent_number(disk.get(field))
        if value is None or (positive and value <= 0):
            continue
        metric: dict = {"key": key, "value": value}
        if unit:
            metric["unit"] = unit
        if rating is not None and bounds is not None:
            warn, crit = bounds
            # _check_common rates the temperature as a whole number.
            rated = int(value) if key == "temp" else value
            metric.update(warn=warn, crit=crit, status=_level(rated, warn, crit))
        metrics.append(metric)
    return metrics


def _bounds(thresholds: dict, name: str) -> tuple | None:
    if not thresholds:
        return None
    return thresholds[f"{name}_warn"], thresholds[f"{name}_crit"]


def _disk_attributes(disk: dict, shown_device: str) -> list[dict]:
    """Model, serial and device of a disk, as far as the agent reports them; it sends no
    capacity."""
    attributes = []
    for key, value in (
        ("model", cap_agent_text(disk.get("model"))),
        ("serial", cap_agent_text(disk.get("serial"))),
        ("device", shown_device),
    ):
        if value:
            attributes.append({"key": key, "value": value})
    return attributes


def _disk_ident(disk: dict, device: str) -> tuple[str, bool]:
    """(id, stable) of a disk: its WWN, else model and serial; the device path, which a
    reboot may change, only without them."""
    model = cap_agent_text(disk.get("model"))
    serial = cap_agent_text(disk.get("serial"))
    ident = cap_agent_text(disk.get("wwn"))
    if ident is not None:
        return ident, True
    if model and serial:
        return f"{model}/{serial}", True
    return cap_agent_text(device) or "?", False


def _disk_object(
    disk: dict,
    device: str,
    category: str,
    problems: list[str],
    rating: tuple[dict, dict] | None = None,
) -> dict:
    """The object of a disk that was read (R-1559): keyed by its WWN, else by model and
    serial; by the device path, which a reboot may change, only without them. rating, the
    thresholds the disk was rated against, None for an excluded disk."""
    shown = cap_agent_text(device) or "?"
    model = cap_agent_text(disk.get("model"))
    ident, stable = _disk_ident(disk, device)
    label = f"{shown} ({model or '?'})"
    if problems:
        reason = problems[0].removeprefix(f"{label}: ")
    else:
        reason = "SMART not readable" if category == "unknown" else "SMART OK"
    return {
        "kind": "disk",
        "id": ident,
        "name": label,
        "status": category,
        "reason": reason,
        "stable": stable,
        "metrics": _disk_metrics_shown(disk, rating),
        "attributes": _disk_attributes(disk, shown),
    }


class SmartHealthChecker:
    """Checks the SMART health of all disks.

    Config example:
    {
        "reallocated_warn": 1,
        "reallocated_crit": 10,
        "pending_warn": 1,
        "pending_crit": 5,
        "nvme_spare_warn": 20,
        "nvme_spare_crit": 10,
        "nvme_used_warn": 90,
        "nvme_used_crit": 100,
        "temp_hdd_warn": 55,
        "temp_hdd_crit": 60,
        "temp_ssd_warn": 60,
        "temp_ssd_crit": 70,
        "temp_nvme_warn": 65,
        "temp_nvme_crit": 75,
        "ignore_devices": []
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        smart = capped_objects(report.get("smart"))
        if not smart:
            return _absent_result(report)

        # Patterns with their source (R-1637): the device paths of the list, masked, and the
        # no_rating exceptions of the check.
        ignore = exclusions(config, "ignore_devices", exact_patterns(config.get("ignore_devices")))
        thresholds, temp_thresholds = _smart_thresholds(config)
        prev_disks = _prev_disks(prev_details)
        baseline = _prev_baseline(prev_details)
        read_at = iso_utc(_now())
        asleep = 0

        critical_problems = []
        warning_problems = []
        unreadable = []
        ok_count = 0
        # Disks by category: a disk with several messages counts once.
        category_counts = {"warning": 0, "critical": 0}
        disk_details = []
        objects = []
        # The disks asleep whose objects go on showing what the status counts of them.
        kept = []
        complete = whole_list(report["smart"])

        for disk in smart:
            device = entry_text(disk, "device", "?")
            source = excluded_by(device, ignore)
            if source is not None:
                # Asleep the agent sends the device path alone (smart.go), no key of the disk:
                # then it is no object, rather than a second one under the path, and the
                # result is incomplete, so the object it named awake does not turn gone.
                if disk.get("standby") is True:
                    complete = False
                else:
                    unrated = _disk_object(disk, device, NOT_COLLECTED, [])
                    objects.append(excluded_object(unrated, source))
                continue
            if disk.get("standby") is True:
                asleep += 1
                shown = cap_agent_text(device) or "?"
                prev = prev_disks.get(shown)
                category, crit, warn, detail = _asleep_detail(device, prev)
                if prev is not None and "smart_passed" in prev:
                    # Asleep it sends no model or serial to key its object by: the object
                    # keeps its last read state, and the result marks nothing gone.
                    complete = False
                    if isinstance(prev.get("id"), str):
                        kept.append({"kind": "disk", "id": prev["id"]})
                else:
                    objects.append(
                        {
                            "kind": "disk",
                            "id": shown,
                            "name": shown,
                            "status": NOT_COLLECTED,
                            "reason": "Asleep, not read yet",
                            "stable": False,
                        }
                    )
            else:
                disk_id = _disk_ident(disk, device)[0]
                base = baseline.get(disk_id, {})
                category, crit, warn, detail = self._grade_disk(
                    disk, device, thresholds, temp_thresholds, base
                )
                detail["id"] = disk_id
                if base:
                    baseline[disk_id] = base
                detail["read_at"] = read_at
                rating = (thresholds, temp_thresholds)
                objects.append(_disk_object(disk, device, category, crit + warn, rating))
            critical_problems.extend(crit)
            warning_problems.extend(warn)
            # A sleeping disk last read without a verdict stays not readable; one never read has
            # no smart_passed and is no failed query.
            if detail.get("smart_passed", False) is None:
                unreadable.append(f"{detail['device']} ({detail['model']})")
            if category == "ok":
                ok_count += 1
            elif category in category_counts:
                category_counts[category] += 1
            disk_details.append(detail)

        metrics = {
            "smart_disks_ok": ok_count,
            "smart_disks_warning": category_counts["warning"],
            "smart_disks_critical": category_counts["critical"],
        }

        # Per-disk metrics
        metrics.update(_disk_metrics(smart, ignore))

        metrics["_details"] = {"disks": disk_details}
        if baseline:
            metrics["_details"]["baseline"] = baseline
        metrics["_objects"] = {"complete": complete, "items": objects}
        if kept:
            metrics["_objects"]["kept"] = kept
        return _smart_result(
            critical_problems, warning_problems, unreadable, ok_count, metrics, asleep
        )

    def _grade_disk(
        self,
        disk: dict,
        device: str,
        thresholds: dict,
        temp_thresholds: dict,
        base: dict | None = None,
    ) -> tuple[str, list[str], list[str], dict]:
        """(category, critical, warning, _details entry) of one disk."""
        # The ignore list, the rating and the metric names read the full values; label and
        # _details, which the desktop reads with every other check in one answer, only get a
        # capped string on one line.
        shown_device = cap_agent_text(device) or "?"
        model = cap_agent_text(disk.get("model")) or "?"
        label = f"{shown_device} ({model})"
        protocol = disk.get("protocol", "ATA")
        kind = entry_text(disk, "kind", "") or ("NVMe" if protocol == "NVMe" else "HDD")
        # A missing (or null) smart_passed is no verdict: smartctl gave no smart_status (R-0518).
        raw_passed = disk.get("smart_passed")
        passed = None if raw_passed is None else bool(raw_passed)
        ec = int(entry_number(disk, "smartctl_status", 0))
        temp_c = entry_number(disk, "temp_c", 0)
        temp_warn, temp_crit = temp_thresholds.get(kind, temp_thresholds["HDD"])
        base = {} if base is None else base
        category, crit, warn = _check_common(
            disk, label, passed, ec, int(temp_c), temp_warn, temp_crit, base
        )

        # Protocol-specific attributes (ATA: HDD + SSD; NVMe)
        if protocol == "ATA":
            cat, p_crit, p_warn = self._check_ata(disk, label, thresholds, base)
        elif protocol == "NVMe":
            cat, p_crit, p_warn = self._check_nvme(disk, label, thresholds, base)
        else:
            cat, p_crit, p_warn = "ok", [], []
        crit.extend(p_crit)
        warn.extend(p_warn)
        category = _worse(category, cat)

        critical_warning = entry_number(disk, "critical_warning", 0)
        detail = {
            "device": shown_device,
            "model": model,
            "protocol": cap_agent_text(protocol) or "ATA",
            "kind": cap_agent_text(kind),
            "category": category,
            "smart_passed": passed,
            "temp_c": temp_c,
            "temp_warn": temp_warn,
            "temp_crit": temp_crit,
            "power_on_hours": entry_number(disk, "power_on_hours", 0),
            "reallocated_sectors": entry_number(disk, "reallocated_sectors", 0),
            "pending_sectors": entry_number(disk, "pending_sectors", 0),
            "reported_uncorrect": entry_number(disk, "reported_uncorrect", 0),
            "udma_crc_errors": entry_number(disk, "udma_crc_errors", 0),
            "available_spare_pct": agent_number(disk.get("available_spare_pct")),
            "percentage_used": agent_number(disk.get("percentage_used")),
            "media_errors": entry_number(disk, "media_errors", 0),
            "critical_warning": critical_warning,
            "critical_warning_bits": _decode_nvme_critical_warning(int(critical_warning)),
            "smartctl_status": ec,
        }
        return category, crit, warn, detail

    @staticmethod
    def _check_ata(
        disk, label, th: dict, base: dict | None = None
    ) -> tuple[str, list[str], list[str]]:
        """Checks ATA-specific SMART attributes (HDD + SSD). Returns
        (category, critical, warning); evaluate collects the lists and merges the
        category instead of this method mutating shared state (2.32)."""
        crit, warn = [], []

        # Spin Retry Count — always critical (mechanical failure on HDDs)
        spin_retry_count = entry_number(disk, "spin_retry_count", 0)
        if spin_retry_count > 0:
            crit.append(f"{label}: spin_retry_count={spin_retry_count}")

        # Reallocated Sectors
        reallocated = entry_number(disk, "reallocated_sectors", 0)
        if reallocated >= th["reallocated_crit"]:
            crit.append(f"{label}: {reallocated} reallocated sectors")
        elif reallocated >= th["reallocated_warn"]:
            warn.append(f"{label}: {reallocated} reallocated sectors")

        # Reallocation Events
        realloc_events = entry_number(disk, "reallocation_events", 0)
        if realloc_events >= th["reallocated_crit"]:
            crit.append(f"{label}: {realloc_events} reallocation events")
        elif realloc_events >= th["reallocated_warn"]:
            warn.append(f"{label}: {realloc_events} reallocation events")

        # Pending Sectors
        pending = entry_number(disk, "pending_sectors", 0)
        if pending >= th["pending_crit"]:
            crit.append(f"{label}: {pending} pending sectors")
        elif pending >= th["pending_warn"]:
            warn.append(f"{label}: {pending} pending sectors")

        # UDMA CRC Errors
        value, rise = _rise(disk, "udma_crc_errors", {} if base is None else base)
        if rise > 0:
            warn.append(_counted(label, value, rise, "UDMA CRC errors"))

        category = "critical" if crit else ("warning" if warn else "ok")
        return category, crit, warn

    @staticmethod
    def _check_nvme(
        disk, label, th: dict, base: dict | None = None
    ) -> tuple[str, list[str], list[str]]:
        """Checks NVMe-specific SMART attributes. Returns (category, critical,
        warning); evaluate collects the lists and merges the category (2.32)."""
        crit, warn = [], []

        cw = int(entry_number(disk, "critical_warning", 0))
        if cw != 0:
            reasons = _decode_nvme_critical_warning(cw)
            detail = ", ".join(reasons) if reasons else f"0x{cw:02x}"
            crit.append(f"{label}: NVMe critical_warning ({detail})")

        value, rise = _rise(disk, "media_errors", {} if base is None else base)
        if rise > 0:
            crit.append(_counted(label, value, rise, "media errors"))

        spare = entry_number(disk, "available_spare_pct", 100)
        if spare < th["nvme_spare_crit"]:
            crit.append(f"{label}: available_spare {spare}% (<{th['nvme_spare_crit']}%)")
        elif spare < th["nvme_spare_warn"]:
            warn.append(f"{label}: available_spare {spare}% (<{th['nvme_spare_warn']}%)")

        used = entry_number(disk, "percentage_used", 0)
        if used >= th["nvme_used_crit"]:
            crit.append(f"{label}: {used}% used (>={th['nvme_used_crit']}%)")
        elif used >= th["nvme_used_warn"]:
            warn.append(f"{label}: {used}% used (>={th['nvme_used_warn']}%)")

        category = "critical" if crit else ("warning" if warn else "ok")
        return category, crit, warn
