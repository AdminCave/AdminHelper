# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Agent-based checkers.

Evaluate agent push data against configurable thresholds.
The data comes from the adminhelper-agent via POST /agent/{server_id}/report.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Iterable
from datetime import datetime, timedelta
from fnmatch import fnmatchcase

from app.core.time import utcnow_naive
from app.exception_scope import OBJECT_KINDS, mask

logger = logging.getLogger("monitor.agent")

# Pseudo filesystems ignored during disk evaluation
EXCLUDED_FSTYPES = {"", "squashfs", "tmpfs", "devtmpfs", "overlay"}

# Name of a disk reported without a mount. Grading (disk:<mount>), ignore_mounts and
# _details must share it, or the desktop rates the disk under another key; the push
# handler (routers/agent.py) writes it as the mount tag, so disk_forecast keeps the disk's
# series apart (R-0753). No path, so it never collides with "/".
NO_MOUNT = "?"

# The virtualization systems the host facts report with the role guest for a container:
# the agent's containerSystems (hostfacts.go: gopsutil v4.26.5 on Linux, no Podman, and the
# FreeBSD jail, which shares the host's kernel and load), kept equal by
# test_agent_resources_checker.py. A tuple, because `in` on it compares instead of
# hashing, so a system that is a list or an object cannot raise.
_CONTAINER_SYSTEMS = ("lxc", "docker", "openvz", "rkt", "jail")

# In-memory map: server_id -> last report time (naive UTC wall clock). Process-
# local (single-worker invariant, see main.py lifespan); hydrated at startup
# from monitor_agent_liveness so a restart no longer makes agent_ping fall back
# to 'unknown' until the next push. Wall clock instead of time.monotonic on
# purpose — a monotonic value cannot be persisted across processes.
_last_report: dict[str, datetime] = {}
# Monotonic companion to _last_report, same key. Only the wall-clock value can be
# persisted across processes, but comparing BOTH deltas reveals a clock jump:
# wall time can leap (NTP step, VM suspend/resume), monotonic time cannot. Absent
# for a server hydrated from the DB after a restart — then the wall clock decides,
# minus the downtime of this service (_down_from/_down_until).
_last_report_mono: dict[str, float] = {}
# The downtime of this service before the last start: from the last check run before
# the stop to the hydration. No push could arrive meanwhile, so a hydrated stamp does
# not age during it; the silence BEFORE the stop still counts (R-1607).
_down_from: datetime | None = None
_down_until: datetime | None = None

# A wall/monotonic divergence above this counts as "the clock jumped", not as
# elapsed time. Both clocks are read a few statements apart, so only measurement
# noise and a concurrent push landing between the two reads can diverge them at
# all — 60 s is far above either. Correcting is safe in both directions, so the
# constant only decides WHEN to prefer monotonic, never whether to alert.
_CLOCK_JUMP_TOLERANCE_SECONDS = 60.0

# Longest text from the report a checker copies into its message. The message goes into
# MonitorState.message (cut only at check_engine.MAX_MESSAGE, 2000 characters) and from there
# into webhook and mail, so a broken or hijacked agent must not push an unbounded text
# through it (R-0437).
MAX_AGENT_TEXT = 500

# Every control character (Unicode category Cc: C0, DEL, C1) and the line and paragraph
# separators become a space, one for one: a line break in a container name would otherwise
# start a forged line of its own in the dashboard, the bell, mail and webhook.
_AGENT_TEXT_TO_SPACE = str.maketrans(
    dict.fromkeys([*range(0x20), *range(0x7F, 0xA0), 0x2028, 0x2029], " ")
)


def cap_agent_text(value: object) -> str | None:
    """A text from the report as it may go into a message: a non-empty string on one line,
    every control character a space, cut to MAX_AGENT_TEXT characters including the trailing
    "…"; None for anything else.

    Cut first, then translate: the table maps one character to one, so the result is the
    same, and the work stays bounded by MAX_AGENT_TEXT however long the report text is."""
    if not isinstance(value, str) or not value:
        return None
    if len(value) <= MAX_AGENT_TEXT:
        return value.translate(_AGENT_TEXT_TO_SPACE)
    return value[: MAX_AGENT_TEXT - 1].translate(_AGENT_TEXT_TO_SPACE) + "…"


# A list a checker joins into its message names at most this many entries and characters
# (entries and separators); the full list is in _details (R-0517).
_MAX_LIST_ENTRIES = 10
_MAX_LIST_TEXT = 1000


def join_capped(entries: list[str], sep: str = ", ") -> str:
    """entries joined with sep as they may go into a message: each entry on one line and cut
    by cap_agent_text, appended in order as long as the joined text keeps to _MAX_LIST_ENTRIES
    entries and _MAX_LIST_TEXT characters (the first always fits), the rest counted as
    " (+N more)". Up to ten short one-line entries give sep.join(entries)."""
    named: list[str] = []
    length = 0
    for entry in entries[:_MAX_LIST_ENTRIES]:
        text = cap_agent_text(entry) or ""  # None for an empty entry
        added = len(text) + (len(sep) if named else 0)
        if length + added > _MAX_LIST_TEXT:
            break
        named.append(text)
        length += added
    joined = sep.join(named)
    rest = len(entries) - len(named)
    return f"{joined} (+{rest} more)" if rest else joined


def agent_number(value: object) -> int | float | None:
    """A number from the report as a checker may rate it: an int or float (no bool) that
    converts to a finite float, unchanged; None for anything else, a numeric string too.
    None means the field counts as missing (R-0517)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an int beyond float range, e.g. 400 digits
        return None
    return value if finite else None


# The one cap on a report list for the checkers, the push handler (routers/agent.py) and the
# service inventory it stores (service_inventory), applied through capped_objects for lists of
# objects and ServiceProcessChecker._capped for the unit lists. A compromised or misconfigured
# agent must not flood the service with a huge list (3.76, R-0632).
MAX_REPORT_ENTRIES = 500


def capped_objects(value: object, limit: int = MAX_REPORT_ENTRIES) -> list[dict]:
    """The entries of a report list that a checker rates: the objects among the first
    `limit` (at most MAX_REPORT_ENTRIES), [] for anything but a list. Capping first bounds
    the work on a flooded list and lets an entry that is no object take its place in a
    smaller limit; any other entry is skipped instead of failing the evaluation (R-0486)."""
    if not isinstance(value, list):
        return []
    return [entry for entry in value[: min(limit, MAX_REPORT_ENTRIES)] if isinstance(entry, dict)]


# The object status of something a rule leaves unrated (app.check_engine.NOT_COLLECTED);
# imported from there, it would close an import cycle through the checker registry.
NOT_COLLECTED = "not_collected"


# The key under which the config of a run carries the no_rating exceptions in force on the
# check's objects, as (pattern, exception id) (R-1637); routers/agent.py puts them in.
NO_RATING = "_no_rating"

# The settings an object can be excluded by; any other source is an exception's id.
_SETTINGS = frozenset(kind.list_key for kind in OBJECT_KINDS.values())


def exact_patterns(entries: object) -> list[str]:
    """A setting's list of exact names as patterns that match only the name itself (R-1637)."""
    return [mask(e) for e in entries if isinstance(e, str)] if isinstance(entries, list) else []


def exclusions(config: dict, setting: str, patterns: Iterable[str]) -> list[tuple[str, str]]:
    """The patterns that exclude an object of the check, with their source: those of the
    setting first, so an object both exclude names the one that keeps it out after the
    exception ends, then the no_rating exceptions in force."""
    return [(p, setting) for p in patterns] + list(config.get(NO_RATING, []))


def excluded_by(name: str, patterns: list[tuple[str, str]]) -> str | None:
    """The source of the first pattern that matches `name` (fnmatch, case-sensitive)."""
    return next((source for pattern, source in patterns if fnmatchcase(name, pattern)), None)


def excluded_object(item: dict | None, source: str) -> dict | None:
    """The object of an entry a setting of the check or a no_rating exception excludes
    (R-1636, R-1637): not rated, its reason and mark name the source (the setting, or the
    exception's id), so the object list shows it last instead of losing it. None, an entry
    without a key, stays None."""
    if item is None:
        return None
    reason = f"Excluded by setting {source}" if source in _SETTINGS else "Excluded by exception"
    return {**item, "status": NOT_COLLECTED, "reason": reason, "excluded": source}


def whole_list(value: object) -> bool:
    """Whether capped_objects(value) keeps every entry of a report list. Object results
    (R-1559) built from a list it cut short are incomplete: what it left out is not gone."""
    return (
        isinstance(value, list)
        and len(value) <= MAX_REPORT_ENTRIES
        and all(isinstance(entry, dict) for entry in value)
    )


def entry_text(entry: dict, key: str, default: str) -> str:
    """A text field of a report entry; anything but a string counts as missing (R-0517)."""
    value = entry.get(key)
    return value if isinstance(value, str) else default


def entry_number(entry: dict, key: str, default: float) -> float:
    """A number field of a report entry; anything but a JSON number counts as missing."""
    value = agent_number(entry.get(key))
    return default if value is None else value


def record_agent_report(server_id: str) -> None:
    """Called on agent push to store the timestamp."""
    _last_report[server_id] = utcnow_naive()
    _last_report_mono[server_id] = time.monotonic()


def hydrate_agent_liveness(
    entries: dict[str, datetime], stopped_at: datetime | None = None
) -> None:
    """Seed _last_report from the persisted monitor_agent_liveness rows at
    startup. setdefault: a push that arrived before hydration must not be
    overwritten by an older persisted value. stopped_at is the last check run
    before the stop (None on a fresh database)."""
    global _down_from, _down_until
    _down_from, _down_until = stopped_at, utcnow_naive()
    for server_id, last_report_at in entries.items():
        _last_report.setdefault(server_id, last_report_at)
        # Deliberately NO monotonic companion: the persisted value predates this
        # process, so there is nothing to compare against. The guard stays off
        # for that server until its next push; AgentPingChecker takes the downtime
        # of this service off its age instead.


class AgentPingChecker:
    """Checks whether the agent has reported within a time window.

    Config example:
    {
        "stale_minutes": 15
    }

    This check is run by the scheduler (not on push).
    It checks the last report timestamp from the in-memory map.
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        server_id = config.get("server_id", "")
        # Default 15 = three missed 5-minute push intervals. The old default of
        # 5 equalled the agent's push cadence and flagged a single late report
        # as critical.
        stale_minutes = config.get("stale_minutes", 15)

        if not server_id:
            return "unknown", "No server_id configured", None

        last = _last_report.get(server_id)
        if last is None:
            return "unknown", "No agent report received yet", None

        now = utcnow_naive()
        age_seconds = (now - last).total_seconds()

        # Clock-jump correction. Both stamps are taken in THIS process, so a
        # divergence means the MONITORING host's clock moved (NTP step, resumed
        # VM) — not the monitored server's. Monotonic time is then the truth:
        # re-anchor the stored wall stamp to it and grade on the real age.
        #
        # Deliberately a CORRECTION, not a bail-out: returning 'unknown' here
        # would (a) declare a genuinely dead agent fresh and fire a recovery,
        # and (b) drop agent_ping out of the host-down inhibition (which matches
        # status == 'critical'), releasing every suppressed check of that host
        # at once. Correcting keeps the verdict truthful in both directions —
        # a fresh agent stays ok, a dead one stays critical.
        last_mono = _last_report_mono.get(server_id)
        if last_mono is not None:
            mono_age = time.monotonic() - last_mono
            if abs(age_seconds - mono_age) > _CLOCK_JUMP_TOLERANCE_SECONDS:
                logger.info(
                    "Clock jump on the monitoring host (%s): wall age %.0fs vs monotonic %.0fs "
                    "— heartbeat anchor corrected by %.0fs, verdict unchanged",
                    server_id,
                    age_seconds,
                    mono_age,
                    age_seconds - mono_age,
                )
                age_seconds = mono_age
                _last_report[server_id] = now - timedelta(seconds=mono_age)
        else:
            # No monotonic companion: hydrated from the DB after a restart. The
            # downtime of this service after the stamp is no silence of the
            # agent (R-1607).
            if _down_from is not None and _down_until is not None:
                down = (_down_until - max(last, _down_from)).total_seconds()
                age_seconds -= max(down, 0.0)
            if age_seconds < 0:
                # The stored stamp lies in the future: the clock moved backwards
                # before this process started. Treat it as "just seen" rather than
                # reporting a negative age.
                logger.info("Future heartbeat stamp for %s — clamped to 0s", server_id)
                age_seconds = 0.0

        age_minutes = age_seconds / 60

        if age_minutes > stale_minutes:
            return (
                "critical",
                f"Agent unreachable for {age_minutes:.0f} min (limit: {stale_minutes} min)",
                {"agent_last_seen_seconds": round(age_seconds)},
            )

        return (
            "ok",
            f"Agent active (last report {age_seconds:.0f}s ago)",
            {"agent_last_seen_seconds": round(age_seconds)},
        )


def _grade(
    value: float,
    warn: float,
    crit: float,
    label: str,
    unit: str,
    problems: list[str],
    status: str,
    warn_release: float = 0.0,
    crit_release: float = 0.0,
) -> tuple[str, str | None]:
    """Escalate `status` for one threshold measurement: >= crit -> critical, >= warn
    -> warning (never downgrading an already-critical status). Appends the breached
    `label` plus the crossed threshold to `problems`. Shared by every metric of
    agent_resources so the escalation rule lives in one place (2.31).

    Hysteresis (T6): `warn_release`/`crit_release` lower the respective threshold
    for a metric that already sat at that level last round — a value hovering at
    the edge stays in its band until it clears entry − hysteresis_pp
    (Netdata-style entry/release). Returns (status, level): level is this
    metric's own grade (None/"warning"/"critical"), remembered for next round."""
    if value >= crit - crit_release:
        problems.append(f"{label} (>={crit}{unit})")
        return "critical", "critical"
    if value >= warn - warn_release:
        problems.append(f"{label} (>={warn}{unit})")
        return ("critical" if status == "critical" else "warning"), "warning"
    return status, None


def _in_container(report: dict) -> bool:
    """Whether the host facts of this push report a container. Without them (no host
    block, or a virtualization the agent could not read) it is none."""
    host = report.get("host")
    virt = host.get("virtualization") if isinstance(host, dict) else None
    return (
        isinstance(virt, dict)
        and virt.get("role") == "guest"
        and virt.get("system") in _CONTAINER_SYSTEMS
    )


class _Grader:
    """Problems, worst status and per-metric levels of one agent_resources round.

    Hysteresis memory is per METRIC (not per check) on purpose: a shared
    flag would let an alerting CPU lower the disk thresholds and create a
    self-sustaining warning for a metric that never crossed entry."""

    def __init__(self, config: dict, prev_details: dict | None) -> None:
        self.hysteresis_pp = config.get("hysteresis_pp", 10)
        prev_problems = (prev_details or {}).get("problems") or {}
        self.prev_problems = prev_problems if isinstance(prev_problems, dict) else {}
        self.problems: list[str] = []
        self.status = "ok"
        self.problem_levels: dict[str, str] = {}
        # Every crossing under its key, for the host objects (R-1559): two sensors may share
        # a name, and problem_levels keeps only the last.
        self.problem_marks: dict[str, list[tuple[str, str]]] = {}
        # The reading of each rated measure under its key, for the metrics of the host objects
        # (R-1560): the thresholds as set, not as the hysteresis moved them.
        self.readings: dict[str, dict] = {}

    def grade(
        self,
        key: str,
        value: float,
        warn: float,
        crit: float,
        label: str,
        unit: str,
        hysteresis: bool = True,
        measured: bool = True,
    ) -> None:
        """measured=False: the agent left the value out and it is rated as its default, which
        is no reading to show."""
        prev_level = self.prev_problems.get(key) if hysteresis else None
        warn_rel = self.hysteresis_pp if prev_level in ("warning", "critical") else 0.0
        crit_rel = self.hysteresis_pp if prev_level == "critical" else 0.0
        self.status, level = _grade(
            value, warn, crit, label, unit, self.problems, self.status, warn_rel, crit_rel
        )
        if level:
            self.problem_levels[key] = level
            self.problem_marks.setdefault(key, []).append((level, self.problems[-1]))
        if measured:
            reading = {"value": value, "warn": warn, "crit": crit, "status": level or "ok"}
            # A key rated twice (two sensors of one name) shows the worse reading, at the same
            # level the higher value: every measure here is worse the higher it is.
            kept = self.readings.get(key)
            if kept is None or _reading_rank(reading) > _reading_rank(kept):
                self.readings[key] = reading


def _reading_rank(reading: dict) -> tuple[int, float]:
    return ("ok", "warning", "critical").index(reading["status"]), reading["value"]


def _grade_usage(grader: _Grader, config: dict, resources: dict) -> tuple:
    """CPU, RAM and swap: (cpu, memory, swap, swap_total_mb) as read."""
    # CPU and memory: no metric here, as with disks and temperatures below. The agent
    # router already writes monitor_agent_cpu_percent/monitor_agent_memory_percent per
    # server; a copy with this check's labels was a second series of the same name
    # (R-0633). Still graded below.
    cpu = agent_number(resources.get("cpu_percent"))
    if cpu is not None:
        cpu_crit = config.get("cpu_crit", 95)
        cpu_warn = config.get("cpu_warn", 80)
        grader.grade("cpu", cpu, cpu_warn, cpu_crit, f"CPU {cpu}%", "%")

    # Memory
    mem = agent_number(resources.get("memory_percent"))
    if mem is not None:
        mem_crit = config.get("memory_crit", 95)
        mem_warn = config.get("memory_warn", 80)
        grader.grade("memory", mem, mem_warn, mem_crit, f"RAM {mem}%", "%")

    # Swap (agent v3, Linux and FreeBSD): a host without a swap device sends swap_total_mb 0.
    swap = agent_number(resources.get("swap_percent"))
    swap_total = agent_number(resources.get("swap_total_mb"))
    if swap is not None and swap_total is not None and swap_total > 0:
        swap_crit = config.get("swap_crit", 95)
        swap_warn = config.get("swap_warn", 80)
        grader.grade("swap", swap, swap_warn, swap_crit, f"Swap {swap}%", "%")
    return cpu, mem, swap, swap_total


def _grade_load(
    grader: _Grader, config: dict, resources: dict, load_rated: bool
) -> tuple[int | None, float | None]:
    """Load per CPU: (cpu_count, load_per_cpu) as read."""
    # Load per CPU (agent v3, Linux and FreeBSD): older agents send load_5m without cpu_count.
    # No hysteresis: hysteresis_pp is in percentage points, and load_5m is the
    # kernel's own 5-minute average, already smoothed whatever the push interval.
    # Not rated in a container, only shown: load_5m is the host's there (unless
    # lxcfs virtualizes /proc/loadavg), while cpu_count may be cut to the
    # container's cores, so the quotient says nothing about the container.
    cpu_count = agent_number(resources.get("cpu_count"))
    if not isinstance(cpu_count, int) or cpu_count < 1:
        cpu_count = None
    load_5m = agent_number(resources.get("load_5m"))
    load_per_cpu = None
    if cpu_count is not None and load_5m is not None:
        # Rounded before grading, so the label shows the value that was graded.
        load_per_cpu = round(load_5m / cpu_count, 2)
        if load_rated:
            load_crit = config.get("load_crit", 3.0)
            load_warn = config.get("load_warn", 1.5)
            grader.grade(
                "load",
                load_per_cpu,
                load_warn,
                load_crit,
                f"Load {load_per_cpu}/CPU",
                "/CPU",
                hysteresis=False,
            )
    return cpu_count, load_per_cpu


def _grade_disks(
    grader: _Grader, config: dict, resources: dict
) -> tuple[list[dict], dict[str, str]]:
    """Usage and inodes per disk: (the disks after the fstype filter, the source of each
    excluded mount)."""
    # Disks — filter pseudo filesystems server-side
    # Old agents send no fstype → default "_real_" passes the filter, as does a non-string
    raw_disks = capped_objects(resources.get("disks"))
    disks = [d for d in raw_disks if entry_text(d, "fstype", "_real_") not in EXCLUDED_FSTYPES]

    disk_crit = config.get("disk_crit", 95)
    disk_warn = config.get("disk_warn", 85)
    disk_min_free_gb = config.get("disk_min_free_gb", 20)
    patterns = exclusions(config, "ignore_mounts", exact_patterns(config.get("ignore_mounts")))
    excluded: dict[str, str] = {}
    disk_overrides = config.get("disk_overrides", {})
    inode_crit = config.get("inode_crit", 90)
    inode_warn = config.get("inode_warn", 80)
    for disk in disks:
        pct = entry_number(disk, "percent", 0)
        mount = entry_text(disk, "mount", NO_MOUNT)
        source = excluded_by(mount, patterns)
        if source is not None:
            excluded[mount] = source
            continue
        # The schema takes null for an override key; it counts as unset, like a missing one.
        ov = {k: v for k, v in disk_overrides.get(mount, {}).items() if v is not None}
        d_warn = ov.get("warn", disk_warn)
        d_crit = ov.get("crit", disk_crit)
        min_free_gb = ov.get("min_free_gb", disk_min_free_gb)
        # Agent v3 sends free_gb: the percentage counts only below min_free_gb free, 0
        # turns the gate off. Without free_gb (older agent) it counts as before.
        free_gb = agent_number(disk.get("free_gb"))
        if free_gb is not None and min_free_gb:
            # Not rated itself, the gate of the percentage: the mount object shows it as the
            # lower bound of its free GB (R-1560).
            grader.readings[f"free:{mount}"] = {
                "value": free_gb,
                "warn": min_free_gb,
                "below": True,
            }
        if free_gb is None or min_free_gb == 0 or free_gb < min_free_gb:
            label = f"Disk {mount} {pct}%"
            if free_gb is not None:
                label += f", {free_gb} GB free"
            # No per-mount metric: the agent router already writes monitor_agent_disk_percent
            # dimensionally (mount tag). Encoding the mount into the metric NAME here was a
            # duplicate series in a second schema (1.18); the value is still graded below.
            grader.grade(
                f"disk:{mount}",
                pct,
                d_warn,
                d_crit,
                label,
                "%",
                measured=agent_number(disk.get("percent")) is not None,
            )
        # Agent v3 on Linux, and only for a filesystem that reports inodes.
        inodes = agent_number(disk.get("inodes_percent"))
        if inodes is not None:
            grader.grade(
                f"inode:{mount}",
                inodes,
                inode_warn,
                inode_crit,
                f"Inodes {mount} {inodes}%",
                "%",
            )
    return disks, excluded


def _grade_temperatures(grader: _Grader, config: dict, resources: dict) -> list[dict]:
    # Temperatures (optional — VMs provide no sensor data)
    temperatures = capped_objects(resources.get("temperatures"))
    if temperatures:
        temp_crit = config.get("temp_crit", 95)
        temp_warn = config.get("temp_warn", 80)
        temp_overrides = config.get("temp_overrides", {})
        for sensor in temperatures:
            temp_c = entry_number(sensor, "temp_c", 0)
            sensor_name = entry_text(sensor, "sensor", "?")
            # Same as disks: the router writes monitor_agent_temp dimensionally (sensor
            # tag); the name-encoded copy here was the duplicate (1.18). Still graded below.
            # As for disks: null for an override key counts as unset.
            ov = {k: v for k, v in temp_overrides.get(sensor_name, {}).items() if v is not None}
            s_crit = ov.get("crit", temp_crit)
            s_warn = ov.get("warn", temp_warn)
            grader.grade(
                f"temp:{sensor_name}",
                temp_c,
                s_warn,
                s_crit,
                f"Temp {sensor_name} {temp_c}°C",
                "°C",
                measured=agent_number(sensor.get("temp_c")) is not None,
            )
    return temperatures


def load_shed_block(report: dict) -> dict:
    """The report's self.load_shed block; {} without one or for anything but an object."""
    own = report.get("self")
    block = own.get("load_shed") if isinstance(own, dict) else None
    return block if isinstance(block, dict) else {}


def load_shed_since(report: dict) -> datetime | None:
    """Since when the agent's load gate sheds, as naive UTC; None unless the block says
    active (a real true) and gives the begin as the agent writes it."""
    block = load_shed_block(report)
    since = block.get("since")
    if block.get("active") is not True or not isinstance(since, str):
        return None
    try:
        return datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _grade_load_shed(grader: _Grader, report: dict) -> str:
    """Grades the agent's load gate; what it says without the minutes, "" while it is open."""
    # A warning from the first run of it (R-1400): the checks of the collectors the gate holds
    # back go unmeasured meanwhile. Only a warning: the load itself is graded above, and a host
    # that sheds is still measured in its core. A begin in the future (the agent's clock ahead)
    # counts as now.
    since = load_shed_since(report)
    if since is None:
        return ""
    minutes = max(0, int((utcnow_naive() - since).total_seconds() // 60))
    problem = f"Load shedding since {since:%Y-%m-%d %H:%M} UTC"
    grader.problems.append(f"{problem} ({minutes} min)")
    grader.problem_levels["load_shed"] = "warning"
    if grader.status != "critical":
        grader.status = "warning"
    return problem


# The reason of a host object within its limits: fixed, so an ok object costs no write while
# its values move. A problem names the value and the limit it crossed.
_WITHIN_LIMITS = "Within limits"


def _host_object(
    grader: _Grader,
    kind: str,
    ident: str | None,
    name: str,
    keys: tuple[str, ...],
    metrics: tuple[dict | None, ...] = (),
    attributes: list[dict] | None = None,
) -> dict:
    """One host object of agent_resources (R-1559), as bad as the worst measure in keys, with
    the metrics the agent reported for it (R-1560)."""
    marks = [mark for key in keys for mark in grader.problem_marks.get(key, [])]
    levels = {level for level, _text in marks}
    return {
        "kind": kind,
        "id": ident,
        "name": name,
        "status": "critical" if "critical" in levels else "warning" if levels else "ok",
        "reason": "; ".join(text for _level, text in marks) or _WITHIN_LIMITS,
        "metrics": [metric for metric in metrics if metric is not None],
        "attributes": attributes or [],
    }


def _metric(grader: _Grader, key: str, rated: str, value: object, unit: str | None) -> dict | None:
    """A metric of a host object (R-1560): the reading of the measure rated under `rated`, with
    the thresholds it was rated against and its status; without one the value the agent
    reported, unrated; None without either."""
    reading = grader.readings.get(rated)
    if reading is None:
        number = agent_number(value)
        if number is None:
            return None
        reading = {"value": number}
    metric = {"key": key, **reading}
    if unit:
        metric["unit"] = unit
    return metric


def _mount_attributes(disk: dict) -> list[dict]:
    """Filesystem and size of a mount, as far as the agent reports them."""
    attributes = []
    fstype = entry_text(disk, "fstype", "")
    if fstype:
        attributes.append({"key": "fstype", "value": fstype})
    total_gb = agent_number(disk.get("total_gb"))
    if total_gb is not None:
        attributes.append({"key": "size", "value": f"{total_gb} GB"})
    return attributes


def _resource_objects(
    grader: _Grader,
    resources: dict,
    cpu: float | None,
    mem: float | None,
    load_per_cpu: float | None,
    disks: list[dict],
    excluded: dict[str, str],
    temperatures: list[dict],
) -> dict:
    """The object result of agent_resources (R-1559): cpu with the load, memory with the swap,
    a mount per path, one ignore_mounts or an exception matches excluded (R-1636, R-1637), a
    sensor per name. Load shedding is part of none: an object the gate leaves unmeasured is
    never a problem (ADR 0004 §2).

    Complete only with CPU, RAM and the whole disk list: the agent leaves the list out when
    it cannot read the partitions, and a reading that is missing must not mark an object gone.
    No sensor list is a host without sensors (every VM). A disk or sensor is keyed by the name
    it is rated under, so ignore_mounts and the overrides name the same object."""
    items = []
    if cpu is not None:
        usage = _metric(grader, "usage", "cpu", cpu, "%")
        # In a container the load is shown unrated, so without thresholds.
        load = _metric(grader, "load", "load", load_per_cpu, None)
        items.append(_host_object(grader, "cpu", None, "CPU", ("cpu", "load"), (usage, load)))
    if mem is not None:
        used = _metric(grader, "used", "memory", mem, "%")
        # Only rated swap: a host without a swap device reports 0 %.
        swap = _metric(grader, "swap", "swap", None, "%")
        items.append(
            _host_object(grader, "memory", None, "Memory", ("memory", "swap"), (used, swap))
        )
    mounts: dict[str, dict] = {}
    for disk in disks:
        mount = entry_text(disk, "mount", NO_MOUNT)
        # Above its free-GB gate the percentage is not rated and shows without thresholds;
        # an excluded mount shows its values without any.
        values = (
            _metric(grader, "used", f"disk:{mount}", disk.get("percent"), "%"),
            _metric(grader, "free", f"free:{mount}", disk.get("free_gb"), "GB"),
            _metric(grader, "inodes", f"inode:{mount}", disk.get("inodes_percent"), "%"),
        )
        attributes = _mount_attributes(disk)
        if mount in excluded:
            unrated = _host_object(grader, "mount", mount, mount, (), values, attributes)
            mounts[mount] = excluded_object(unrated, excluded[mount])
        else:
            keys = (f"disk:{mount}", f"inode:{mount}")
            mounts[mount] = _host_object(grader, "mount", mount, mount, keys, values, attributes)
    sensors: dict[str, dict] = {}
    for sensor in temperatures:
        name = entry_text(sensor, "sensor", "?")
        temp = _metric(grader, "temp", f"temp:{name}", None, "°C")
        sensors[name] = _host_object(grader, "sensor", name, name, (f"temp:{name}",), (temp,))
    # Anything but a list counts as no list, as for the rating (R-0517).
    readings = resources.get("temperatures")
    complete = (
        cpu is not None
        and mem is not None
        and whole_list(resources.get("disks"))
        and (not isinstance(readings, list) or whole_list(readings))
    )
    return {"complete": complete, "items": [*items, *mounts.values(), *sensors.values()]}


def _resources_message(problems: list[str], cpu, mem) -> str:
    if problems:
        return join_capped(problems, "; ")
    parts = []
    if cpu is not None:
        parts.append(f"CPU {cpu}%")
    if mem is not None:
        parts.append(f"RAM {mem}%")
    return ", ".join(parts) if parts else "OK"


# At most five processes per list are shown.
_MAX_TOP_PROCESSES = 5


def _top_processes(value: object) -> dict | None:
    """top_processes of the report, for the details only: per list (cpu with cpu_pct, memory
    with rss) the first _MAX_TOP_PROCESSES objects with a pid from 1, a name and a number from
    0, the name cut by cap_agent_text; an unusable entry takes no place. A list without such
    an entry is left out, None without either list."""
    if not isinstance(value, dict):
        return None
    top = {}
    for key, number_key in (("cpu", "cpu_pct"), ("memory", "rss")):
        entries = []
        for entry in capped_objects(value.get(key)):
            pid = agent_number(entry.get("pid"))
            name = cap_agent_text(entry.get("name"))
            number = agent_number(entry.get(number_key))
            if isinstance(pid, int) and pid > 0 and name and number is not None and number >= 0:
                entries.append({"pid": pid, "name": name, number_key: number})
                if len(entries) == _MAX_TOP_PROCESSES:
                    break
        if entries:
            top[key] = entries
    return top or None


def _resources_details(
    resources: dict,
    *,
    cpu,
    mem,
    swap,
    swap_total,
    cpu_count: int | None,
    load_per_cpu: float | None,
    problem_levels: dict[str, str],
    disks: list[dict],
    excluded: dict[str, str],
    temperatures: list[dict],
) -> dict:
    details = {
        "cpu": cpu,
        "memory": mem,
        # Next round's hysteresis memory (see _Grader.grade).
        "problems": problem_levels,
        "memory_total_mb": agent_number(resources.get("memory_total_mb")),
        "memory_used_mb": agent_number(resources.get("memory_used_mb")),
        "swap": swap,
        "swap_total_mb": swap_total,
        "swap_used_mb": agent_number(resources.get("swap_used_mb")),
        "cpu_count": cpu_count,
        "load_per_cpu": load_per_cpu,
        "disks": [
            {
                "mount": entry_text(d, "mount", NO_MOUNT),
                "percent": entry_number(d, "percent", 0),
                "total_gb": agent_number(d.get("total_gb")),
                "used_gb": agent_number(d.get("used_gb")),
                "free_gb": agent_number(d.get("free_gb")),
                "inodes_percent": agent_number(d.get("inodes_percent")),
                # Still listed, so the desktop shows the usage without a rating.
                "ignored": entry_text(d, "mount", NO_MOUNT) in excluded,
            }
            for d in disks
        ],
        "temperatures": [
            {
                "sensor": entry_text(s, "sensor", "?"),
                "temp_c": entry_number(s, "temp_c", 0),
                "high": entry_number(s, "high", 0),
                "critical": entry_number(s, "critical", 0),
            }
            for s in temperatures
        ],
    }
    # Only when the agent sent it, so the details of an older agent stay as they were.
    top = _top_processes(resources.get("top_processes"))
    if top is not None:
        details["top_processes"] = top
    return details


class AgentResourcesChecker:
    """Evaluates agent resource metrics against thresholds.

    Config example:
    {
        "cpu_warn": 80,
        "cpu_crit": 95,
        "memory_warn": 80,
        "memory_crit": 95,
        "disk_warn": 85,
        "disk_crit": 95,
        "swap_warn": 80,
        "swap_crit": 95,
        "inode_warn": 80,
        "inode_crit": 90,
        "load_warn": 1.5,
        "load_crit": 3.0,
        "disk_min_free_gb": 20,
        "ignore_mounts": ["/boot/efi"],
        "disk_overrides": {"/data": {"warn": 90, "crit": 95, "min_free_gb": 100}}
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        # Not called by the scheduler, but directly on agent push
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        """Evaluates an agent report against thresholds.

        `prev_details` is this check's previous `_details` blob (state.details);
        its "problems" map {metric_key: level} drives the per-metric hysteresis."""
        resources = report.get("resources")
        # Anything but an object (a broken agent) counts as missing, as do the fields below.
        if not isinstance(resources, dict) or not resources:
            return "unknown", "No resource data", None

        grader = _Grader(config, prev_details)
        cpu, mem, swap, swap_total = _grade_usage(grader, config, resources)
        load_rated = not _in_container(report)
        cpu_count, load_per_cpu = _grade_load(grader, config, resources, load_rated)
        shedding = _grade_load_shed(grader, report)
        disks, excluded = _grade_disks(grader, config, resources)
        temperatures = _grade_temperatures(grader, config, resources)

        details = _resources_details(
            resources,
            cpu=cpu,
            mem=mem,
            swap=swap,
            swap_total=swap_total,
            cpu_count=cpu_count,
            load_per_cpu=load_per_cpu,
            problem_levels=grader.problem_levels,
            disks=disks,
            excluded=excluded,
            temperatures=temperatures,
        )
        # Only in a container, so the details of a host or VM stay as they were; the
        # desktop shows the load then without a rating.
        if not load_rated:
            details["load_rated"] = False

        message = _resources_message(grader.problems, cpu, mem)
        objects = _resource_objects(
            grader, resources, cpu, mem, load_per_cpu, disks, excluded, temperatures
        )
        # No object stands for the gate, so the check does, with the check's own status: next
        # to a critical measure that would call the gate critical, which it never is.
        # With consecutive_fails > 1 it shows only once the check itself turns: while the
        # damping holds the check at ok, it gets no object (objects._uncarried).
        if shedding and grader.status == "warning":
            objects["rest"] = shedding
        return grader.status, message, {"_details": details, "_objects": objects}


def _host_os(report: dict) -> object:
    """The OS the host facts of this push name; None without them (an agent before R-0421)."""
    host = report.get("host")
    return host.get("os") if isinstance(host, dict) else None


class ServiceProcessChecker:
    """Checks whether services are running (based on agent push).

    Two modes:
    - "auto": Automatically detects failed and enabled-but-inactive units
    - "list": Only checks explicitly named services (bare names mean <name>.service)

    Config example (auto; ignore entries are glob patterns):
    {
        "mode": "auto",
        "ignore": ["ModemManager.service", "drkonqi-coredump-processor@*"]
    }

    Config example (list):
    {
        "mode": "list",
        "services": ["nginx", "docker", "frpc"]
    }
    """

    def run(self, config: dict) -> tuple[str, str, dict | None]:
        return "unknown", "Waiting for agent data", None

    def evaluate(
        self, config: dict, report: dict, prev_details: dict | None = None
    ) -> tuple[str, str, dict | None]:
        """Evaluates the service data from the agent report.

        `prev_details` is this check's previous `_details` blob (state.details); only the
        list mode reads it, on a push without the inventory."""
        mode = config.get("mode", "list")

        if mode == "auto":
            return self._evaluate_auto(config, report)
        return self._evaluate_list(config, report, prev_details)

    @staticmethod
    def _parse_ignore(raw) -> set:
        """Normalizes the ignore list: accepts an array or a CSV string."""
        if isinstance(raw, str):
            return {s.strip() for s in raw.split(",") if s.strip()}
        if isinstance(raw, list):
            result = set()
            for item in raw:
                if isinstance(item, str) and "," in item:
                    result.update(s.strip() for s in item.split(",") if s.strip())
                elif isinstance(item, str) and item.strip():
                    result.add(item.strip())
            return result
        return set()

    # Unit type suffixes (systemd.unit(5)). A name with one of them is never read as
    # <name>.service, or "*.service" would also hide a failed data.mount.
    _UNIT_TYPES = (
        ".service",
        ".socket",
        ".device",
        ".mount",
        ".automount",
        ".swap",
        ".target",
        ".path",
        ".timer",
        ".slice",
        ".scope",
    )

    @staticmethod
    def _excluded_by(unit: str, patterns: list[tuple[str, str]]) -> str | None:
        """The source of the first pattern a unit matches (with/without .service suffix)."""
        # "nginx" should also match "nginx.service" and vice versa
        if unit.endswith(".service"):
            names = (unit, unit[:-8])
        elif unit.endswith(ServiceProcessChecker._UNIT_TYPES):
            names = (unit,)
        else:
            names = (unit, f"{unit}.service")
        return next(
            (s for p, s in patterns if any(fnmatchcase(n, p) for n in names)),
            None,
        )

    @staticmethod
    def _is_service(unit: str) -> bool:
        """A .service unit, or a name without a unit suffix (a Windows service)."""
        return unit.endswith(".service") or not unit.endswith(ServiceProcessChecker._UNIT_TYPES)

    @staticmethod
    def _unit_name(name: str) -> str:
        """The unit a name stands for: a bare "nginx" is "nginx.service". Applied to both sides
        of a lookup, so a Windows service (no suffix) still finds itself."""
        if name.endswith(ServiceProcessChecker._UNIT_TYPES):
            return name
        return f"{name}.service"

    @staticmethod
    def _service_id(unit: str, host_os: object) -> str:
        """The id of a service object (ADR 0004 §4): the full unit name. Windows and FreeBSD
        know no unit types, there it is the service's own name, on Windows lowercased: the
        service control manager compares names without case."""
        if host_os not in ("windows", "freebsd"):
            return unit
        name = unit.removesuffix(".service")
        return name.lower() if host_os == "windows" else name

    @classmethod
    def _service_object(
        cls, unit: str, name: str, host_os: object, status: str, reason: str
    ) -> dict:
        return {
            "kind": "service",
            "id": cls._service_id(unit, host_os),
            "name": cap_agent_text(name) or "",
            "status": status,
            "reason": reason,
        }

    # The reason of a unit auto mode does not hear of: the agent sends every failed and
    # every enabled but inactive unit, so a unit it leaves out has neither problem.
    _NO_PROBLEM = "No problem reported"

    def _auto_objects(
        self,
        systemd: dict,
        failed: list[str],
        enabled_inactive: list[str],
        ignored: list[tuple[str, str]],
        reasons: dict[str, str],
        host_os: object,
    ) -> dict:
        """The object result of auto mode (R-1559): a service object per failed or enabled
        but inactive unit, rated as in the message. The agent names no healthy unit, so the
        result is incomplete; with both lists whole and no error it says the stored units it
        does not name are ok (others_ok), so a unit that recovers turns ok. A unit of either
        list the ignore globs or an exception match is named excluded, with its source
        (R-1636, R-1637)."""
        items = []
        # An empty name, which _details keeps, is no key.
        for unit in filter(None, failed):
            status = "critical" if self._is_service(unit) else "warning"
            reason = f"Failed ({reasons[unit]})" if unit in reasons else "Failed"
            items.append(self._service_object(unit, unit, host_os, status, reason))
        for unit in filter(None, enabled_inactive):
            reason = "Inactive (autostart)"
            items.append(self._service_object(unit, unit, host_os, "warning", reason))
        for unit, source in ignored:
            if not unit:
                continue
            unrated = self._service_object(unit, unit, host_os, NOT_COLLECTED, "")
            items.append(excluded_object(unrated, source))
        objects: dict = {"complete": False, "items": items}
        # A list cut at the cap may hide a bad unit, and after a failed list-units the empty
        # lists prove nothing. An entry that is no name stands for no unit.
        whole = all(
            isinstance(systemd.get(key), list) and len(systemd[key]) <= MAX_REPORT_ENTRIES
            for key in ("failed", "enabled_inactive")
        )
        if whole and not systemd.get("error"):
            objects["others_ok"] = self._NO_PROBLEM
        return objects

    @staticmethod
    def _capped(raw) -> list:
        """Caps a unit list from the report so a huge/hostile array can't drive a DoS through
        the glob matching (3.76); a non-list value is treated as empty."""
        return raw[:MAX_REPORT_ENTRIES] if isinstance(raw, list) else []

    @staticmethod
    def _parse_counts(raw) -> tuple[int, int] | None:
        """The agent's (active, total) service counts, or None unless both are integers that
        agent_number takes, with 0 <= active <= total. Old agents send none; a failed
        list-units/sc query leaves them out."""
        if not isinstance(raw, dict):
            return None
        # agent_number drops a bool (JSON true is no count) and an int beyond float range.
        active, total = agent_number(raw.get("active")), agent_number(raw.get("total"))
        if not all(isinstance(n, int) for n in (active, total)):
            return None
        return (active, total) if 0 <= active <= total else None

    @staticmethod
    def _not_queryable(error) -> str:
        """Message part for a failed list-units/sc query. The raw error already decided that
        listing failed; the agent's reason goes in only as a capped string."""
        reason = cap_agent_text(error)
        return f"Services not queryable: {reason}" if reason else "Services not queryable"

    @staticmethod
    def _reasons(raw) -> dict[str, str]:
        """Per unit of systemd.failed_details the reason the message names: its result and exit,
        each on one line and cut ("exit-code, status=1"); the first entry of a unit counts. A
        unit without either has none. Restarts and since stay out: the text must not change
        while the same failure lasts, or every push would rewrite the state message."""
        reasons: dict[str, str] = {}
        for entry in capped_objects(raw):
            unit = entry.get("unit")
            parts = [cap_agent_text(entry.get(key)) for key in ("result", "exit")]
            reason = ", ".join(p for p in parts if p)
            if isinstance(unit, str) and reason and unit not in reasons:
                reasons[unit] = reason
        return reasons

    def _evaluate_auto(self, config: dict, report: dict) -> tuple[str, str, dict | None]:
        """Auto mode: checks systemd health from the report.

        failed is always sent; enabled_inactive too, unless the agent could not list the unit
        files. It is taken as the agent sends it: only the agent re-checks its candidates
        (oneshot units that finished, Condition skips, Timer/Socket activation) with properties
        the inventory lacks, so the server must not re-derive the list from all_services.

        all_services, the large, mostly-static inventory, is throttled: v2 agents OMIT the
        key on most pushes. It only adds failed services systemd.failed lacks, after
        systemd.failed, so a full and a throttled push of the same state give the same
        result. The push handler keeps the inventory for the desktop (service_inventory);
        the rating never reads it, so a throttled push loses nothing.

        failed_details, sent with every push, gives the reason a failed unit names in the
        message; the error lines (failed_logs) stay out of message and _details.
        """
        systemd = report.get("systemd")
        if not isinstance(systemd, dict) or not systemd:
            return "unknown", "No service data in report", None

        ignore = sorted(self._parse_ignore(config.get("ignore", [])))
        patterns = exclusions(config, "ignore", ignore)

        # Only a string is a unit name. Any other entry is skipped after the cap, so it still
        # counts toward it and the work on a flooded list stays bounded (R-0552).
        failed_raw = [u for u in self._capped(systemd.get("failed")) if isinstance(u, str)]
        for s in capped_objects(systemd.get("all_services")):
            unit = s.get("unit")
            if (
                isinstance(unit, str)
                and s.get("active_state") == "failed"
                and unit not in failed_raw
            ):
                failed_raw.append(unit)
        enabled_inactive_raw = [
            u for u in self._capped(systemd.get("enabled_inactive")) if isinstance(u, str)
        ]

        source = {u: self._excluded_by(u, patterns) for u in (*failed_raw, *enabled_inactive_raw)}
        failed = [u for u in failed_raw if source[u] is None]
        enabled_inactive = [u for u in enabled_inactive_raw if source[u] is None]
        ignored = [
            (u, source[u]) for u in (*failed_raw, *enabled_inactive_raw) if source[u] is not None
        ]

        metrics = {
            "services_failed": len(failed),
            "services_enabled_inactive": len(enabled_inactive),
        }

        # Every name on one line and cut, as in the message; the ignore list above compared the
        # full name. An empty name stays "" (cap_agent_text gives None for it).
        metrics["_details"] = {
            "mode": "auto",
            "failed": [cap_agent_text(u) or "" for u in failed],
            "enabled_inactive": [cap_agent_text(u) or "" for u in enabled_inactive],
        }
        counts = self._parse_counts(systemd.get("counts"))
        if counts is not None:
            metrics["_details"]["active_count"], metrics["_details"]["total"] = counts

        # Only a failed service is critical; a failed mount, timer, socket or other unit is
        # warning, like an enabled but inactive unit (Kevin 2026-10-19).
        failed_services = [u for u in failed if self._is_service(u)]
        failed_units = [u for u in failed if not self._is_service(u)]
        reasons = self._reasons(systemd.get("failed_details"))
        metrics["_objects"] = self._auto_objects(
            systemd, failed, enabled_inactive, ignored, reasons, _host_os(report)
        )

        def named(units: list[str]) -> list[str]:
            return [f"{u} ({reasons[u]})" if u in reasons else u for u in units]

        parts = []
        if failed_services:
            parts.append(f"Failed: {join_capped(named(failed_services))}")
        if failed_units:
            parts.append(f"Failed units: {join_capped(named(failed_units))}")
        if enabled_inactive:
            parts.append(f"Inactive (autostart): {join_capped(enabled_inactive)}")

        if failed_services:
            return "critical", "; ".join(parts), metrics

        if parts:
            return "warning", "; ".join(parts), metrics

        # The agent could not list the services (systemctl list-units / sc query failed): its
        # empty lists prove nothing. On Linux failed comes from a call of its own (list-units
        # --state=failed), so a failed unit still rates the check above.
        error = systemd.get("error")
        if error:
            return "unknown", self._not_queryable(error), metrics

        return "ok", "All services OK", metrics

    @staticmethod
    def _resolve_alias(entry: dict, inventory: dict, key) -> dict | None:
        """The all_services entry that holds a name's facts: its own, or for an alias its
        target's. list-units knows a unit by its own name only, so an alias has the state of
        its target, and without alias_of (the agent could not resolve it) none at all. key
        builds the inventory's keys, so the target is found the way the entries were keyed."""
        if entry.get("enabled_state") != "alias":
            return entry
        target = entry.get("alias_of")
        if not isinstance(target, str):
            return None
        return inventory.get(key(target))

    @staticmethod
    def _inventory_state(entry: dict, error) -> str | None:
        """running or down from an all_services entry, None if the entry says nothing."""
        active = entry.get("active_state")
        if active == "active":
            return "running"
        # unknown: a unit file list-units does not list. Normally that unit is not loaded, so not
        # running; after a failed list-units every state is unknown and proves nothing.
        if active == "unknown" and error:
            return None
        return "down"

    @staticmethod
    def _inventory_reason(entry: dict) -> str | None:
        """The reason a down service names in list mode, from its inventory facts: result and
        exit, each on one line and cut, as _reasons does. None for result success, a service
        stopped on purpose. Windows sends result only after a crash event (crashed) and exit
        only for a stop with an error code; both are in the inventory hash, so a throttled push
        carries the last reason over."""
        result = cap_agent_text(entry.get("result"))
        if result == "success":
            return None
        parts = [result, cap_agent_text(entry.get("exit"))]
        return ", ".join(p for p in parts if p) or None

    def _list_objects(
        self, watched: list[dict], excluded: dict[str, str], error, host_os: object
    ) -> dict:
        """The object result of list mode (R-1559): a service object per configured name,
        complete. Keyed by the name as configured, an alias not resolved: only the full
        inventory knows its target, and a key that changed with the throttled pushes would
        mark the object gone. A name without data was not collected (Kevin 2026-10-16: it is
        not down). A name of `excluded` is named excluded, with its source (R-1538)."""
        items = []
        for w in watched:
            if w["state"] == "running":
                status, reason = "ok", "Running"
            elif w["state"] == "down":
                status = "critical"
                reason = f"Not active ({w['reason']})" if "reason" in w else "Not active"
            else:
                status = NOT_COLLECTED
                reason = self._not_queryable(error) if error else "No data from the agent"
            unit = self._unit_name(w["name"])
            item = self._service_object(unit, w["name"], host_os, status, reason)
            source = excluded.get(w["name"])
            items.append(item if source is None else excluded_object(item, source))
        return {"complete": True, "items": items}

    def _evaluate_list(
        self, config: dict, report: dict, prev_details: dict | None
    ) -> tuple[str, str, dict | None]:
        """List mode: checks explicitly named services, evaluated here, not by the agent.

        Provisioned agents have no watch list of their own (monitor init --services), so per
        name the first source that knows it decides: the agent's watch list
        (report["services"]), then the inventory of this push (systemd.all_services, an alias
        through its alias_of), and on a push without the inventory the state of the last
        evaluation (prev_details): the agent leaves the inventory out only while its hash,
        which covers every state, is unchanged. A full inventory is the current truth, so its
        gaps are not filled from prev_details. A name no source knows is nodata (a typo, no
        such unit, added since the last full inventory) and not down (Kevin 2026-10-16); only
        without data for any name is the check unknown.

        A down name carries the reason of the same source (_inventory_reason, on a throttled
        push the stored one) in its watched entry and behind its name in the message, so the
        Windows exit code reaches the message too, without a new alarm (spec, Nicht-Ziele).

        A name a no_rating exception matches is not rated (R-1538); its watched entry keeps the
        state, so a throttled push after the exception ends rates it at once. The setting
        ignore belongs to auto mode: here a name is taken off the list.
        """
        expected = config.get("services", [])
        if not expected:
            # Complete: the services taken off the list are gone.
            return "ok", "No services configured", {"_objects": {"complete": True, "items": []}}

        systemd = report.get("systemd")
        if not isinstance(systemd, dict):
            systemd = {}
        error = systemd.get("error")
        # The service control manager compares service names without case (CreateServiceW,
        # lpServiceName), so on Windows "w32time" is "W32Time"; systemd units and rc.d scripts
        # differ by case and stay exact (R-0436).
        fold = _host_os(report) == "windows"

        def key(name: str) -> str:
            unit = self._unit_name(name)
            return unit.casefold() if fold else unit

        # Lowest precedence first, so each later source overwrites what it knows.
        states: dict[str, str] = {}
        reasons: dict[str, str] = {}
        if "all_services" in systemd:
            inventory = {
                key(s["unit"]): s
                for s in self._capped(systemd["all_services"])
                if isinstance(s, dict) and isinstance(s.get("unit"), str)
            }
            for unit, entry in inventory.items():
                target = self._resolve_alias(entry, inventory, key)
                state = self._inventory_state(target, error) if target is not None else None
                if state:
                    states[unit] = state
                    reason = self._inventory_reason(target) if state == "down" else None
                    if reason:
                        reasons[unit] = reason
        else:
            for w in self._capped((prev_details or {}).get("watched")):
                # Old details (running alone, no state) were written while a missing watch
                # list meant down for every name; carrying them over would keep that false alarm.
                if (
                    isinstance(w, dict)
                    and isinstance(w.get("name"), str)
                    and w.get("state") in ("running", "down")
                ):
                    states[key(w["name"])] = w["state"]
                    reason = cap_agent_text(w.get("reason"))
                    if reason:
                        reasons[key(w["name"])] = reason
        for s in self._capped(report.get("services")):
            if isinstance(s, dict) and isinstance(s.get("name"), str):
                states[key(s["name"])] = "running" if s.get("running") else "down"

        watched = []
        for name in expected:
            state = states.get(key(name), "nodata")
            # running beside state: desktops before state read running alone (Kevin 2026-10-16).
            entry = {"name": name, "state": state, "running": state == "running"}
            reason = reasons.get(key(name))
            if state == "down" and reason:
                entry["reason"] = reason
            watched.append(entry)

        patterns = exclusions(config, "ignore", ())
        sources = {n: self._excluded_by(self._unit_name(n), patterns) for n in expected}
        excluded = {n: source for n, source in sources.items() if source is not None}
        rated = [w for w in watched if w["name"] not in excluded]
        down = [
            f"{w['name']} ({w['reason']})" if "reason" in w else w["name"]
            for w in rated
            if w["state"] == "down"
        ]
        up = [w["name"] for w in rated if w["state"] == "running"]
        nodata = [w["name"] for w in rated if w["state"] == "nodata"]

        metrics = {"services_down": len(down), "services_up": len(up)}
        metrics["_details"] = {"mode": "list", "watched": watched}
        metrics["_objects"] = self._list_objects(watched, excluded, error, _host_os(report))
        no_data = f"; no data: {join_capped(nodata)}" if nodata else ""

        if down:
            return (
                "critical",
                f"Services not active: {join_capped(down)}{no_data}",
                metrics,
            )

        if not rated:
            return "ok", "All services excluded", metrics

        if not up:
            message = f"Services without data: {join_capped(nodata)}"
            if error:
                message += f"; {self._not_queryable(error)}"
            return "unknown", message, metrics

        if nodata:
            return "ok", f"{len(up)} services active{no_data}", metrics

        return (
            "ok",
            f"All {len(up)} services active",
            metrics,
        )
