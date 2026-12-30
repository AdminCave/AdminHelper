# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""When an exception applies and which one wins (ADR 0004 §7, R-1636; P2b R-1885).

Pure logic on MonitorException rows, like app.maintenance, and the queries the readers
share. The time logic of once and weekly is app.maintenance's, so a window taken over
from monitor_maintenance runs exactly when it ran before.

A check runs when its column is on and no skip is in force (R-1637): the column stays
the switch of the system (module and template sync), the skip is the admin's. A standing
skip on the check itself is its switch; a timed one and one on a wider scope hold the
check through the mark MonitorCheck.skipped_by (R-1903)."""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from fnmatch import fnmatchcase
from typing import NamedTuple

from sqlalchemy import ColumnElement, and_, exists, false, func, or_
from sqlalchemy.orm import Session

from app.check_types import PUSH_ONLY_TYPES
from app.maintenance import duration_active
from app.models import (
    MonitorAgentLiveness,
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
    loads_readable,
)

# Narrowest first (ADR 0004 §7: object > rule > check > check type > server > tag >
# cluster); all is the global window.
SCOPE_RANK = {
    "object": 0,
    "rule": 1,
    "check": 2,
    "check_type": 3,
    "server": 4,
    "tag": 5,
    "cluster": 6,
    "all": 7,
}


# The scopes that take in whole checks (covers), all aside. A no_rating of one leaves the
# state rated as ever and changes what is shown and reported of it (R-1903); of an object, a
# rule or a cluster it takes part in the rating itself (load_rating_exceptions).
CHECK_SCOPES = ("check", "check_type", "server", "tag")
# What a check and its objects say while such a no_rating is active.
NOT_RATED = "Not rated by exception"


class ObjectKind(NamedTuple):
    check_type: str
    list_key: str


# The kinds an object exception names: the check type whose objects they are and the
# config list the exceptions took over (ADR 0004 §10). exclude_vmids holds numbers.
OBJECT_KINDS = {
    "mount": ObjectKind("agent_resources", "ignore_mounts"),
    "disk": ObjectKind("smart_health", "ignore_devices"),
    "container": ObjectKind("docker_health", "ignore_containers"),
    "guest-backup": ObjectKind("proxmox_backup", "exclude_vmids"),
    "service": ObjectKind("service_process", "ignore"),
}
KIND_OF_TYPE = {k.check_type: kind for kind, k in OBJECT_KINDS.items()}

# The column object_pattern and ExceptionInput hold no longer pattern.
PATTERN_MAX = 255
# The kinds whose objects report their metrics while an exception excludes them, so a
# binding can tell their value (an excluded disk its sectors, smart.py): an excluded
# service reports none, a binding there would end with the first result (bound_missing).
BINDABLE_KINDS = ("mount", "disk", "container", "guest-backup")
# The VMIDs exclude_vmids takes as a number (check_configs, qm(1)).
_VMIDS = range(100, 1_000_000_000)

# The rows that apply for as long as they stand. A timed skip is not a check's switch
# (_SKIP), it holds the check through the mark skipped_by; a timed no_rating is not plain
# (_PLAIN_NO_RATING), the engine reads it with load_rating_exceptions.
_STANDING = (
    MonitorException.duration_kind == "permanent",
    MonitorException.enabled.is_(True),
    MonitorException.ended_at.is_(None),
)
_SKIP = (MonitorException.scope_kind == "check", MonitorException.effect == "skip", *_STANDING)
# The no_rating rows the lists of old desktops show and send back (composed_config,
# split_list): standing, without a binding or a condition. A timed, bound or conditional
# one is not in the list, so a list sent back without it does not end it.
_PLAIN_NO_RATING = (
    MonitorException.scope_kind == "object",
    MonitorException.effect == "no_rating",
    MonitorException.bound_metric.is_(None),
    MonitorException.cond_object_key.is_(None),
    *_STANDING,
)

# The SQL condition of a check a skip in force keeps from running, and the filter of the
# checks that run; check_runs answers the latter for one loaded row.
_switched_off = exists().where(MonitorException.check_id == MonitorCheck.id, *_SKIP)
skipped = or_(MonitorCheck.skipped_by.is_not(None), _switched_off)
runs = and_(MonitorCheck.enabled.is_(True), ~skipped)

# Each character fnmatch reads as a wildcard, in the bracket that matches it alone.
_MASKED = {"[[]": "[", "[*]": "*", "[?]": "?"}


def mask(name: str) -> str:
    """The fnmatch pattern that matches ``name`` and nothing else."""
    return "".join(f"[{c}]" if c in "[*?" else c for c in name)


def unmask(pattern: str) -> str | None:
    """The one name a pattern of ``mask`` matches; None for a pattern with a wildcard."""
    name = []
    i = 0
    while i < len(pattern):
        if pattern[i] == "[":
            char = _MASKED.get(pattern[i : i + 3])
            if char is None:
                return None
            name.append(char)
            i += 3
        elif pattern[i] in "*?":
            return None
        else:
            name.append(pattern[i])
            i += 1
    return "".join(name)


def match_name(kind: str, name: str, attributes: Mapping[str, str]) -> str | None:
    """The name of an object that an object exception's pattern is matched against, as
    its checker matches it: the device of a disk (its object name adds the model), the
    VMID of a guest's backup, else the object's name (a mount's path, a container's or a
    service's name). None for an object that does not carry it."""
    if kind == "disk":
        return attributes.get("device")
    if kind == "guest-backup":
        return attributes.get("vmid")
    return name


def in_force(exc: MonitorException, now_utc: datetime) -> bool:
    """Enabled, not ended, and its duration runs at ``now_utc`` (naive UTC)."""
    if not exc.enabled or exc.ended_at is not None:
        return False
    if exc.duration_kind == "permanent":
        return True
    return duration_active(exc, now_utc)


def covers(
    exc: MonitorException,
    check_id: str | None,
    check_type: str | None,
    server_id: str | None,
    obj: tuple[str, str] | None = None,
    tags: frozenset[str] = frozenset(),
) -> bool:
    """True when the scope of the exception takes in this check, or with ``obj`` (kind,
    name) this object of it; ``tags`` are those of the check's server. An object exception
    takes in no whole check. A rule and a cluster exception take in neither: the engine
    reads the rule or the guests they take out of the rating itself (load_rating_exceptions)."""
    if exc.scope_kind == "object":
        return (
            obj is not None
            and exc.check_id is not None
            and exc.check_id == check_id
            and exc.object_kind == obj[0]
            and exc.object_pattern is not None
            and fnmatchcase(obj[1], exc.object_pattern)
        )
    if exc.scope_kind == "check":
        return exc.check_id is not None and exc.check_id == check_id
    if exc.scope_kind == "check_type":
        return (
            exc.check_type is not None
            and exc.check_type == check_type
            and (exc.tag is None or exc.tag in tags)
        )
    if exc.scope_kind == "server":
        return exc.server_id is not None and exc.server_id == server_id
    if exc.scope_kind == "tag":
        return exc.tag is not None and exc.tag in tags
    return exc.scope_kind == "all"


def is_maintenance_shaped(exc: MonitorException) -> bool:
    """The rows the /maintenance facade shows: server (with one) or all, no_notify, once
    or weekly, without a condition, not ended. A server exception without a server is
    none: as a window it would read as one of all servers. A conditional one is none
    either: the facade and the history bands know no condition and would show it as
    muting all the window long."""
    return (
        (exc.scope_kind == "all" or (exc.scope_kind == "server" and exc.server_id is not None))
        and exc.effect == "no_notify"
        and exc.duration_kind in ("once", "weekly")
        and exc.cond_object_key is None
        and exc.ended_at is None
    )


# is_maintenance_shaped in SQL, so the /maintenance list can be paged and counted.
MAINTENANCE_SHAPED = and_(
    or_(
        MonitorException.scope_kind == "all",
        and_(MonitorException.scope_kind == "server", MonitorException.server_id.is_not(None)),
    ),
    MonitorException.effect == "no_notify",
    MonitorException.duration_kind.in_(("once", "weekly")),
    MonitorException.cond_object_key.is_(None),
    MonitorException.ended_at.is_(None),
)


class Observed(NamedTuple):
    """An object a condition reads, as the last run of its check saw it."""

    server_id: str | None
    status: str
    # Metric key -> value as text (value_text).
    metrics: dict[str, str]


def value_text(value: object) -> str | None:
    """A value as the desktop writes it into a condition (String() in JavaScript): text as
    it is, a whole number without a point. None for no value."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _js_number(value)
    return None


def _js_number(value: float) -> str:
    """A float as Number.prototype.toString writes it (ECMA-262, Number::toString): the
    shortest digits that read back as the value, as repr has them, a point for an exponent
    from -6 to 20, else ``d.ddde±x``. repr writes 1e-05 where JavaScript writes 0.00001."""
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    exact = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(map(str, exact.digits))
    # n: where the point stands after the digits (value = 0.digits * 10**n).
    n = len(digits) + int(exact.exponent)
    k = len(digits)
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * -n + digits
    e = n - 1
    tail = "." + digits[1:] if k > 1 else ""
    return f"{sign}{digits[0]}{tail}e{'+' if e >= 0 else '-'}{abs(e)}"


def condition_met(
    exc: MonitorException, observed: Mapping[tuple[str, str], Observed]
) -> bool | None:
    """Whether the object of the exception's condition reports its value in its field
    (status or a metric key); None without data: its check does not run or its last result
    is too old (load_observed), the object is gone or names no such field, or it lies on
    another server than the exception (ADR 0004 §15: a condition reads its own server
    only). An exception without a server (a check type, a tag, a central check) has no
    server of its own to read: None too."""
    seen = observed.get((exc.cond_check_id, exc.cond_object_key))
    if seen is None:
        return None
    if exc.server_id is None or seen.server_id != exc.server_id:
        return None
    value = seen.status if exc.cond_field == "status" else seen.metrics.get(exc.cond_field)
    if value is None:
        return None
    return value == exc.cond_value


def exception_state(
    exc: MonitorException,
    now_utc: datetime,
    observed: Mapping[tuple[str, str], Observed] | None = None,
) -> tuple[str, str | None]:
    """Whether the exception applies at ``now_utc`` (naive UTC), with the reason it does
    not (docs/features/arch-monitoring-neu-p2b.md):

    - ended, for good: ended (by a user), bound_changed or bound_missing (ended_reason, by
      the system), expired (once, past its end);
    - resting, it may apply again: disabled, not_started (once, before its start),
      outside_window (weekly), condition_unmet, condition_no_data;
    - active.

    ``observed`` holds the objects the conditions read (load_observed); a condition whose
    object it lacks rests, so without data, a value too old included, the object is rated
    and reported (ADR 0004 §6.4)."""
    if exc.ended_at is not None:
        return "ended", exc.ended_reason or "ended"
    once = exc.duration_kind == "once"
    if once and exc.ends_at is not None and now_utc >= exc.ends_at:
        return "ended", "expired"
    if not exc.enabled:
        return "resting", "disabled"
    if exc.duration_kind != "permanent" and not duration_active(exc, now_utc):
        return "resting", "not_started" if once else "outside_window"
    if exc.cond_object_key is not None:
        met = condition_met(exc, observed or {})
        if met is None:
            return "resting", "condition_no_data"
        if not met:
            return "resting", "condition_unmet"
    return "active", None


def _metric_texts(values: dict, object_key: str) -> dict[str, str]:
    entry = values.get(object_key)
    if not isinstance(entry, dict):
        return {}
    texts: dict[str, str] = {}
    for metric in entry.get("metrics") or []:
        text = value_text(metric.get("value"))
        if text is not None:
            texts.setdefault(metric["key"], text)
    return texts


def _stored_values(db: Session, check_ids: set[str]) -> dict[str, dict]:
    """MonitorState.object_values of each of ``check_ids`` that has a state, by check id;
    an unreadable one counts as none."""
    stored: dict[str, dict] = {}
    for check_id, text in db.query(MonitorState.check_id, MonitorState.object_values).filter(
        MonitorState.check_id.in_(check_ids)
    ):
        try:
            values = loads_readable(text) if text else {}
        except (ValueError, TypeError):
            values = {}
        stored[check_id] = values if isinstance(values, dict) else {}
    return stored


def _fresh(
    check_type: str,
    interval: str,
    last_check: datetime | None,
    last_report_at: datetime | None,
    now_utc: datetime,
) -> bool:
    """Whether a condition may read the last result of its check at ``now_utc`` (ADR 0004
    §6.4: a value too old counts as none). Fresh means two runs plus an agent run, as for a
    rule's condition (checkers.probe._stale_after). A scheduled check runs at its interval.
    A push check runs with each report of its agent: its agent must have reported within two
    of its runs plus one, and the check's result be no older than two runs of a collector the
    agent throttles at most (MAX_PROBE_FACTOR), plus one."""
    # Imported here: the scheduler (through check_engine) and checkers.agent, which
    # checkers.probe imports, import this module.
    from app.checkers.probe import AGENT_RUN_S, MAX_PROBE_FACTOR
    from app.scheduler import interval_timedelta

    if last_check is None:
        return False
    run = timedelta(seconds=AGENT_RUN_S)
    if check_type in PUSH_ONLY_TYPES:
        if last_report_at is None or now_utc - last_report_at > 3 * run:
            return False
        return now_utc - last_check <= 2 * run * MAX_PROBE_FACTOR + run
    return now_utc - last_check <= 2 * (interval_timedelta(interval) or run) + run


def _observed_rows(db: Session, exceptions: Iterable[MonitorException]) -> list:
    """The objects present that the conditions of ``exceptions`` read, of checks that run,
    fresh or not, with what _fresh weighs. No query while none has a condition."""
    wanted = {
        (e.cond_check_id, e.cond_object_key)
        for e in exceptions
        if e.cond_check_id is not None and e.cond_object_key is not None
    }
    if not wanted:
        return []
    return [
        row
        for row in db.query(
            MonitorObjectState.check_id,
            MonitorObjectState.object_key,
            MonitorObjectState.status,
            MonitorCheck.server_id,
            MonitorCheck.check_type,
            MonitorCheck.interval,
            MonitorState.last_check,
            MonitorAgentLiveness.last_report_at,
        )
        .join(MonitorCheck, MonitorCheck.id == MonitorObjectState.check_id)
        .outerjoin(MonitorState, MonitorState.check_id == MonitorObjectState.check_id)
        .outerjoin(MonitorAgentLiveness, MonitorAgentLiveness.server_id == MonitorCheck.server_id)
        .filter(
            MonitorObjectState.check_id.in_({check_id for check_id, _ in wanted}),
            MonitorObjectState.object_key.in_({key for _, key in wanted}),
            MonitorObjectState.gone_at.is_(None),
            runs,
        )
        if (row.check_id, row.object_key) in wanted
    ]


def _fresh_rows(rows: list, now_utc: datetime) -> list:
    return [
        row
        for row in rows
        if _fresh(row.check_type, row.interval, row.last_check, row.last_report_at, now_utc)
    ]


def _observed_of(rows: list, stored: dict[str, dict]) -> dict[tuple[str, str], Observed]:
    return {
        (row.check_id, row.object_key): Observed(
            row.server_id, row.status, _metric_texts(stored.get(row.check_id, {}), row.object_key)
        )
        for row in rows
    }


def load_observed(
    db: Session, exceptions: Iterable[MonitorException], now_utc: datetime
) -> dict[tuple[str, str], Observed]:
    """The objects the conditions of ``exceptions`` read, by (check id, object key): those
    present of a check that runs and whose last result is fresh at ``now_utc`` (_fresh),
    with the metrics that result named for them (MonitorState.object_values). No query
    while none has a condition."""
    rows = _fresh_rows(_observed_rows(db, exceptions), now_utc)
    if not rows:
        return {}
    return _observed_of(rows, _stored_values(db, {row.check_id for row in rows}))


def load_tags(db: Session, exceptions: Iterable[MonitorException]) -> dict[str, frozenset[str]]:
    """The tags ``exceptions`` name, by server that carries them (monitor_server_tags). No
    query while none names a tag. A server without a row carries none, so before the
    first tag sync an exception takes in too little rather than too much."""
    named = {e.tag for e in exceptions if e.tag is not None}
    if not named:
        return {}
    tags: dict[str, set[str]] = {}
    for server_id, tag in db.query(MonitorServerTag.server_id, MonitorServerTag.tag).filter(
        MonitorServerTag.tag.in_(named)
    ):
        tags.setdefault(server_id, set()).add(tag)
    return {server_id: frozenset(names) for server_id, names in tags.items()}


class Present(NamedTuple):
    """An object of a kind an object exception names, present on its check (not gone):
    the name the patterns match (match_name) and its entry of MonitorState.object_values
    (metrics, attributes; empty without one)."""

    object_key: str
    kind: str
    match: str | None
    entry: dict


def _attributes(entry: dict) -> dict[str, str]:
    return {
        a["key"]: a["value"]
        for a in entry.get("attributes") or []
        if isinstance(a, dict) and isinstance(a.get("key"), str) and isinstance(a.get("value"), str)
    }


def object_pattern(kind: str, name: str, entry: object) -> str | None:
    """The pattern that names this object alone to an object exception (mask of
    match_name), ``entry`` its entry of MonitorState.object_values; None for a kind no
    object exception names and for an object without the name its kind is matched by."""
    if kind not in OBJECT_KINDS:
        return None
    match = match_name(kind, name, _attributes(entry if isinstance(entry, dict) else {}))
    return None if match is None else mask(match)


def load_present(db: Session, check_ids: Iterable[str]) -> dict[str, list[Present]]:
    """The objects of the kinds in OBJECT_KINDS present on each of ``check_ids``, by check
    id, in key order. No query without a check id."""
    ids = set(check_ids)
    if not ids:
        return {}
    stored = _stored_values(db, ids)
    present: dict[str, list[Present]] = {}
    for row in (
        db.query(
            MonitorObjectState.check_id,
            MonitorObjectState.object_key,
            MonitorObjectState.kind,
            MonitorObjectState.name,
        )
        .filter(
            MonitorObjectState.check_id.in_(ids),
            MonitorObjectState.kind.in_(tuple(OBJECT_KINDS)),
            MonitorObjectState.gone_at.is_(None),
        )
        .order_by(MonitorObjectState.check_id, MonitorObjectState.object_key)
    ):
        entry = stored.get(row.check_id, {}).get(row.object_key)
        entry = entry if isinstance(entry, dict) else {}
        match = match_name(row.kind, row.name, _attributes(entry))
        present.setdefault(row.check_id, []).append(Present(row.object_key, row.kind, match, entry))
    return present


def _guests(db: Session) -> dict[str, dict[str, list[str]]]:
    """The VMIDs of the present guest backups, by cluster and check id. A guest whose report
    names no cluster is in none."""
    checks = db.query(MonitorCheck.id).filter(
        MonitorCheck.check_type == OBJECT_KINDS["guest-backup"].check_type
    )
    guests: dict[str, dict[str, list[str]]] = {}
    for check_id, objects in load_present(db, (c for (c,) in checks)).items():
        for obj in objects:
            cluster = _attributes(obj.entry).get("cluster")
            if cluster is not None and obj.match is not None:
                guests.setdefault(cluster, {}).setdefault(check_id, []).append(obj.match)
    return guests


def cluster_checks(db: Session, cluster: str) -> list[str]:
    """The ids of the checks with a present guest backup of ``cluster``, sorted."""
    return sorted(_guests(db).get(cluster, {}))


def count_affected(db: Session, exceptions: list[MonitorException]) -> dict[str, int]:
    """How many present objects (not gone) each of ``exceptions`` takes in by its scope,
    by id; a check without objects of its own counts as its one object (app.objects). An
    object exception: those of its check and kind whose name (match_name) its pattern
    matches; cluster: the guest backups of the cluster on every check, matched the same;
    rule and check: those of its check; check type: those of the checks of the type, with a
    tag only on servers carrying it; server: those on the server; tag: those on the servers
    carrying it; all: every one. Whether the exception applies now does not
    count: the number says what it is about."""
    if not exceptions:
        return {}
    tags = load_tags(db, exceptions)
    # Only the checks some exception takes in are counted: all of them only for one of all
    # servers (R-2135). One of an object or a cluster counts from load_present below.
    reach = None
    if not any(e.scope_kind == "all" for e in exceptions):
        check_ids = {e.check_id for e in exceptions if e.scope_kind in ("check", "rule")}
        types = {e.check_type for e in exceptions if e.scope_kind == "check_type"}
        servers = {e.server_id for e in exceptions if e.scope_kind == "server"}
        if any(e.scope_kind == "tag" for e in exceptions):
            servers |= tags.keys()
        reach = or_(
            MonitorCheck.id.in_(check_ids - {None}),
            MonitorCheck.check_type.in_(types - {None}),
            MonitorCheck.server_id.in_(servers - {None}),
        )
    by_check: dict[str, int] = {}
    by_type: dict[str, list[tuple[str | None, int]]] = {}
    by_server: dict[str, int] = {}
    total = 0
    query = (
        db.query(MonitorCheck.id, MonitorCheck.server_id, MonitorCheck.check_type, func.count())
        .join(MonitorObjectState, MonitorObjectState.check_id == MonitorCheck.id)
        .filter(MonitorObjectState.gone_at.is_(None))
    )
    if reach is not None:
        query = query.filter(reach)
    for check_id, server_id, check_type, count in query.group_by(
        MonitorCheck.id, MonitorCheck.server_id, MonitorCheck.check_type
    ):
        by_check[check_id] = count
        by_type.setdefault(check_type, []).append((server_id, count))
        if server_id is not None:
            by_server[server_id] = by_server.get(server_id, 0) + count
        total += count
    present = load_present(
        db, {e.check_id for e in exceptions if e.scope_kind == "object" and e.check_id}
    )
    guests = _guests(db) if any(e.scope_kind == "cluster" for e in exceptions) else {}

    def tagged(server_id: str | None, tag: str | None) -> bool:
        return server_id is not None and tag in tags.get(server_id, frozenset())

    counts: dict[str, int] = {}
    for e in exceptions:
        if e.scope_kind == "object":
            counts[e.id] = sum(
                1
                for p in present.get(e.check_id, [])
                if p.kind == e.object_kind
                and p.match is not None
                and e.object_pattern is not None
                and fnmatchcase(p.match, e.object_pattern)
            )
        elif e.scope_kind == "cluster":
            counts[e.id] = sum(
                e.object_pattern is not None and fnmatchcase(vmid, e.object_pattern)
                for vmids in guests.get(e.cluster, {}).values()
                for vmid in vmids
            )
        elif e.scope_kind in ("check", "rule"):
            counts[e.id] = by_check.get(e.check_id, 0) if e.check_id else 0
        elif e.scope_kind == "check_type":
            counts[e.id] = sum(
                n for s, n in by_type.get(e.check_type, []) if e.tag is None or tagged(s, e.tag)
            )
        elif e.scope_kind == "server":
            counts[e.id] = by_server.get(e.server_id, 0) if e.server_id else 0
        elif e.scope_kind == "tag":
            counts[e.id] = sum(n for s, n in by_server.items() if tagged(s, e.tag))
        else:
            counts[e.id] = total if e.scope_kind == "all" else 0
    return counts


# A permanent exception comes up for review this long after it was made or last reviewed.
REVIEW_AFTER = timedelta(days=90)


def conditions_gone(db: Session, exceptions: Iterable[MonitorException]) -> set[str]:
    """The ids of ``exceptions`` whose condition reads an object that is no longer there:
    its check was deleted, or the object is gone. Such an exception rests for good
    (condition_no_data), so the list puts it up for review (review_reason). A check that
    does not run or a value that is too old rests it only for a while: not gone."""
    wanted = {
        e.id: (e.cond_check_id, e.cond_object_key)
        for e in exceptions
        if e.cond_check_id is not None and e.cond_object_key is not None
    }
    if not wanted:
        return set()
    present = {
        (check_id, key)
        for check_id, key in db.query(MonitorObjectState.check_id, MonitorObjectState.object_key)
        .join(MonitorCheck, MonitorCheck.id == MonitorObjectState.check_id)
        .filter(
            MonitorObjectState.check_id.in_({check_id for check_id, _ in wanted.values()}),
            MonitorObjectState.object_key.in_({key for _, key in wanted.values()}),
            MonitorObjectState.gone_at.is_(None),
        )
    }
    return {eid for eid, pair in wanted.items() if pair not in present}


def review_reason(
    exc: MonitorException,
    state: str,
    affected: int,
    now_utc: datetime,
    condition_gone: bool = False,
) -> str | None:
    """Why the list of hidden things puts the exception up for review: condition_gone when
    the object its condition reads is no longer there (conditions_gone), no_object when it
    takes in no present object, migrated when it was taken over and nobody has reviewed
    it, permanent_old when it stands permanently and was made or last reviewed
    REVIEW_AFTER ago or longer. None for an ended one and within REVIEW_AFTER of a
    review: reviewing settles each reason for that long."""
    if state == "ended":
        return None
    if exc.reviewed_at is not None and now_utc - exc.reviewed_at < REVIEW_AFTER:
        return None
    if condition_gone:
        return "condition_gone"
    if affected == 0:
        return "no_object"
    if exc.origin == "migration" and exc.reviewed_at is None:
        return "migrated"
    since = exc.reviewed_at or exc.created_at
    if exc.duration_kind == "permanent" and since is not None and now_utc - since >= REVIEW_AFTER:
        return "permanent_old"
    return None


def narrowest(
    exceptions: Iterable[MonitorException],
    check_id: str | None,
    check_type: str | None,
    server_id: str | None,
    now_utc: datetime,
    obj: tuple[str, str] | None = None,
    tags: frozenset[str] = frozenset(),
) -> MonitorException | None:
    """The narrowest exception in force that covers the check, or with ``obj`` (kind,
    name) this object of it, or None; ``tags`` are those of the check's server.

    A no_rating goes before a no_notify whatever their scopes (R-1903): of what is not
    rated nothing is left to report. On the same scope a maintenance window wins over
    another exception, so the muted reason of a server in its window stays "maintenance
    window"; the id settles the rest, so the answer never depends on row order."""
    applying = [
        e
        for e in exceptions
        if e.scope_kind in SCOPE_RANK
        and covers(e, check_id, check_type, server_id, obj, tags)
        and in_force(e, now_utc)
    ]
    if not applying:
        return None
    return min(
        applying,
        key=lambda e: (
            e.effect != "no_rating",
            SCOPE_RANK[e.scope_kind],
            not is_maintenance_shaped(e),
            e.id,
        ),
    )


def load_no_notify(db: Session) -> list[MonitorException]:
    """The no_notify exceptions that can be in force: enabled and not ended. Whether
    they apply is the caller's question: the history draws the windows over time."""
    return _load_open(db, MonitorException.effect == "no_notify")


def _load_muting_rows(db: Session) -> list[MonitorException]:
    """load_no_notify and the no_rating exceptions of whole checks, which are not reported
    either (R-1903)."""
    unrated = and_(
        MonitorException.effect == "no_rating", MonitorException.scope_kind.in_(CHECK_SCOPES)
    )
    return _load_open(db, or_(MonitorException.effect == "no_notify", unrated))


def _load_open(db: Session, *conditions: ColumnElement[bool]) -> list[MonitorException]:
    return (
        db.query(MonitorException)
        .filter(
            *conditions, MonitorException.enabled.is_(True), MonitorException.ended_at.is_(None)
        )
        .all()
    )


class Muting(NamedTuple):
    """The exceptions over whole checks active at one time and, by server, the tags they
    name: those that mute a check (load_muting) or keep it from running (load_wide_skips)."""

    exceptions: list[MonitorException]
    tags: dict[str, frozenset[str]]

    def over(
        self,
        check_id: str | None,
        check_type: str | None,
        server_id: str | None,
        now_utc: datetime,
        obj: tuple[str, str] | None = None,
    ) -> MonitorException | None:
        """The narrowest of them that covers the check, or with ``obj`` this object of it, a
        no_rating before a no_notify: with one the check is not rated, its state only holds
        what it would be rated as."""
        tags = self.tags.get(server_id, frozenset()) if server_id else frozenset()
        return narrowest(self.exceptions, check_id, check_type, server_id, now_utc, obj, tags)

    def unrated(self) -> ColumnElement[bool]:
        """The checks one of the no_rating ones covers, in SQL (covers, scope for scope).
        Never NULL: a check without a server is in the rest a reader takes by negating it."""
        covered = [_covered(e) for e in self.exceptions if e.effect == "no_rating"]
        return func.coalesce(or_(false(), *covered), false())


def _covered(exc: MonitorException) -> ColumnElement[bool]:
    """covers for a scope of whole checks, as a condition on MonitorCheck."""
    tagged = exists().where(
        MonitorServerTag.server_id == MonitorCheck.server_id, MonitorServerTag.tag == exc.tag
    )
    if exc.scope_kind == "check":
        return MonitorCheck.id == exc.check_id
    if exc.scope_kind == "check_type":
        of_type = MonitorCheck.check_type == exc.check_type
        return of_type if exc.tag is None else and_(of_type, tagged)
    if exc.scope_kind == "server":
        return MonitorCheck.server_id == exc.server_id
    return tagged


def load_muting(db: Session, now_utc: datetime) -> Muting:
    """The exceptions that keep a check from being reported, no_notify and no_rating of whole
    checks, whose state at ``now_utc`` is active (exception_state), for the alerter and the
    readers that name what mutes a check. A condition reads its object as it is now, also
    for an earlier ``now_utc``: what the object reported then is not kept. Whether that is
    fresh counts from ``now_utc``."""
    rows = _load_muting_rows(db)
    observed = load_observed(db, rows, now_utc)
    active = [e for e in rows if exception_state(e, now_utc, observed)[0] == "active"]
    return Muting(active, load_tags(db, active))


def is_rated(db: Session, check: MonitorCheck, now_utc: datetime) -> bool:
    """Whether no no_rating of whole checks takes in the loaded check at ``now_utc``."""
    over = load_muting(db, now_utc).over(check.id, check.check_type, check.server_id, now_utc)
    return over is None or over.effect != "no_rating"


def load_mutings(db: Session, times: Iterable[datetime]) -> dict[datetime, Muting]:
    """load_muting at each of ``times``, by time, for a reader of many checks each
    weighed at a time of its own: the exceptions, the objects their conditions read and
    the tags they name load once for all times, not once per time (R-2138)."""
    times = set(times)
    if not times:
        return {}
    rows = _load_muting_rows(db)
    candidates = _observed_rows(db, rows)
    fresh = {now_utc: _fresh_rows(candidates, now_utc) for now_utc in times}
    read = {row.check_id for at in fresh.values() for row in at}
    stored = _stored_values(db, read) if read else {}
    # The tags of every exception loaded: Muting.over weighs only the active ones.
    tags = load_tags(db, rows)
    mutings = {}
    for now_utc in times:
        observed = _observed_of(fresh[now_utc], stored)
        active = [e for e in rows if exception_state(e, now_utc, observed)[0] == "active"]
        mutings[now_utc] = Muting(active, tags)
    return mutings


def check_runs(db: Session, check: MonitorCheck) -> bool:
    """``runs`` for one loaded check: its column on and no skip in force."""
    if check.enabled is not True:
        return False
    return not db.query(exists().where(MonitorCheck.id == check.id, skipped)).scalar()


def load_wide_skips(db: Session, now_utc: datetime) -> Muting:
    """The skips active at ``now_utc`` that hold a check through its mark (skipped_by):
    those of a check with a duration and those of a check type, a server or a tag."""
    rows = (
        db.query(MonitorException)
        .filter(
            MonitorException.effect == "skip",
            MonitorException.enabled.is_(True),
            MonitorException.ended_at.is_(None),
            or_(
                MonitorException.scope_kind.in_(("check_type", "server", "tag")),
                and_(
                    MonitorException.scope_kind == "check",
                    MonitorException.duration_kind != "permanent",
                ),
            ),
        )
        .all()
    )
    active = [e for e in rows if exception_state(e, now_utc)[0] == "active"]
    return Muting(active, load_tags(db, active))


def running_now(db: Session, checks: Iterable[MonitorCheck], now_utc: datetime) -> set[str]:
    """The ids of ``checks`` that run at ``now_utc`` by the exceptions themselves. The mark
    runs and check_runs read follows them within a minute (exception_sync); what starts a
    run, writes its result or reports it must not wait for it: a server goes down as its
    window opens, and a run under way then would raise an alarm (R-1903). Reads the switch
    from the database, not from the loaded checks."""
    checks = list(checks)
    if not checks:
        return set()
    off = {
        row.id
        for row in db.query(MonitorCheck.id)
        .filter(
            MonitorCheck.id.in_([c.id for c in checks]),
            or_(MonitorCheck.enabled.is_not(True), _switched_off),
        )
        .all()
    }
    skips = load_wide_skips(db, now_utc)
    return {
        c.id
        for c in checks
        if c.id not in off and skips.over(c.id, c.check_type, c.server_id, now_utc) is None
    }


def check_skips(db: Session, check_id: str) -> list[MonitorException]:
    """The skips one check is switched off with, by id; not those that hold it through
    its mark (skipped_by): its switch does not end them."""
    return (
        db.query(MonitorException)
        .filter(MonitorException.check_id == check_id, *_SKIP)
        .order_by(MonitorException.id)
        .all()
    )


def load_own_skips(db: Session) -> dict[str, MonitorException]:
    """The skip each check is switched off with, by check id. Of two on one check (the API
    refuses a second) the lower id answers."""
    skips: dict[str, MonitorException] = {}
    for row in db.query(MonitorException).filter(*_SKIP).order_by(MonitorException.id):
        skips.setdefault(row.check_id, row)
    return skips


def load_skips(db: Session) -> dict[str, MonitorException]:
    """The skip that keeps each skipped check from running, by check id, for readers of
    many checks: the one it is switched off with, else the one that holds it now
    (skipped_by)."""
    own: dict[str, MonitorException] = {}
    held: dict[str, MonitorException] = {}
    # One query for both: the template sync reads them once per server (R-2138).
    rows = (
        db.query(MonitorException, MonitorCheck.id)
        .outerjoin(MonitorCheck, MonitorCheck.skipped_by == MonitorException.id)
        .filter(or_(MonitorCheck.id.is_not(None), and_(*_SKIP)))
        .order_by(MonitorException.id)
    )
    for row, held_id in rows:
        if held_id is None:
            own.setdefault(row.check_id, row)
        else:
            held[held_id] = row
    return held | own


def load_no_rating(db: Session, check_id: str) -> list[MonitorException]:
    """The plain no_rating exceptions standing on the objects of a check, by id: permanent,
    without a binding or a condition. They are the ones the config lists show and take
    back (composed_config, split_list); the engine rates with load_rating_exceptions."""
    return (
        db.query(MonitorException)
        .filter(MonitorException.check_id == check_id, *_PLAIN_NO_RATING)
        .order_by(MonitorException.id)
        .all()
    )


def load_rating_exceptions(
    db: Session, check_id: str, now_utc: datetime, cluster: str | None = None
) -> list[MonitorException]:
    """The exceptions that keep a check's objects and rules, and the guests of ``cluster``,
    the one its report names, out of its rating: those of load_part_exceptions but the
    no_notify ones. The first whose pattern matches excludes an object: a skip before a
    no_rating (R-1903), those of the cluster last, else by id, and a bound one of the object
    must (see broken_binding)."""
    parts = load_part_exceptions(db, check_id, now_utc, cluster)
    return [e for e in parts if e.effect != "no_notify"]


def load_part_exceptions(
    db: Session, check_id: str, now_utc: datetime, cluster: str | None = None
) -> list[MonitorException]:
    """The exceptions over objects or rules of a check, and over the guests of ``cluster``,
    the one its report names, whose state at ``now_utc`` is active: timed, bound and
    conditional ones too, unlike load_no_rating."""
    scope = and_(
        MonitorException.check_id == check_id,
        MonitorException.scope_kind.in_(("object", "rule")),
    )
    if cluster is not None:
        scope = or_(
            scope,
            and_(MonitorException.scope_kind == "cluster", MonitorException.cluster == cluster),
        )
    rows = (
        db.query(MonitorException)
        .filter(
            scope,
            MonitorException.enabled.is_(True),
            MonitorException.ended_at.is_(None),
        )
        .order_by(
            MonitorException.effect != "skip",
            MonitorException.scope_kind == "cluster",
            MonitorException.id,
        )
        .all()
    )
    observed = load_observed(db, rows, now_utc)
    return [e for e in rows if exception_state(e, now_utc, observed)[0] == "active"]


def broken_binding(exc: MonitorException, items: Iterable[dict]) -> str | None:
    """Why a result ends the bound exception ``exc`` (ADR 0004 §6.5): bound_changed when an
    object it excluded reports another value of its metric, bound_missing when one reports
    none. ``items``: the result's objects as app.objects.read_objects reads them, so a value
    compares as object_values holds it. None while each holds the bound value, and when
    the result names no object the exception excluded (not reported, or a setting of the
    check or an exception with a lower id excluded it first): that tells nothing about the
    value."""
    try:
        bound = json.loads(exc.bound_value)
    except (TypeError, ValueError, RecursionError):
        bound = None
    if isinstance(bound, bool) or not isinstance(bound, int | float | str):
        # Unreadable or not a value object_values keeps: no value matches it.
        bound = None
    for item in items:
        if item.get("excluded") != exc.id:
            continue
        value = next((m["value"] for m in item["metrics"] if m["key"] == exc.bound_metric), None)
        if value is None:
            return "bound_missing"
        # A number compares by its value (an agent may send 90 or 90.0), a text exactly.
        if bound is None or value != bound:
            return "bound_changed"
    return None


def load_list_exceptions(db: Session, check_ids: list[str]) -> dict[str, list[MonitorException]]:
    """load_no_rating for many checks: the rows of each check that has one, by check id."""
    if not check_ids:
        return {}
    rows: dict[str, list[MonitorException]] = {}
    for row in (
        db.query(MonitorException)
        .filter(MonitorException.check_id.in_(check_ids), *_PLAIN_NO_RATING)
        .order_by(MonitorException.id)
    ):
        rows.setdefault(row.check_id, []).append(row)
    return rows


def list_entries(kind: str, raw: object) -> list:
    """The entries of a config list of ``kind``, each once, in order. ignore of the
    service checks is also a CSV string and an entry of it a CSV too, as the checker
    reads it (ServiceProcessChecker._parse_ignore)."""
    if kind == "service":
        items = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        raw = [
            part.strip()
            for item in items
            if isinstance(item, str)
            for part in item.split(",")
            if part.strip()
        ]
    if not isinstance(raw, list):
        return []
    return _once(raw)


def _once(raw: list) -> list:
    """Each entry of ``raw`` once, in order."""
    # A set for what hashes; a stored config may also carry a list or an object there.
    entries: list = []
    seen: set = set()
    unhashable: list = []
    for entry in raw:
        try:
            if entry in seen:
                continue
            seen.add(entry)
        except TypeError:
            if entry in unhashable:
                continue
            unhashable.append(entry)
        entries.append(entry)
    return entries


def list_pattern(kind: str, entry: object) -> str | None:
    """The pattern of the exception a list entry becomes (R-1637): a service entry
    stays the glob it is, any other matches the entry alone. None for an entry no
    exception takes (a VMID as a string, no name, a pattern too long): it stays in the
    config."""
    if kind == "guest-backup":
        if isinstance(entry, int) and not isinstance(entry, bool) and entry in _VMIDS:
            return mask(str(entry))
        return None
    if not isinstance(entry, str) or not entry:
        return None
    pattern = entry if kind == "service" else mask(entry)
    return pattern if len(pattern) <= PATTERN_MAX else None


def list_entry(kind: str, pattern: str) -> object:
    """The list entry an exception of ``kind`` reads as: the name a masked pattern
    stands for, a VMID as a number, any other pattern as it is."""
    if kind == "service":
        return pattern
    name = unmask(pattern)
    if name is None:
        return pattern
    if (
        kind == "guest-backup"
        and name.isascii()
        and name.isdigit()
        and str(int(name)) == name
        and int(name) in _VMIDS
    ):
        return int(name)
    return name


def _entry_order(entry: object) -> tuple:
    # Numbers first, by value; the rest by text (a list may mix both, exclude_vmids).
    if isinstance(entry, int) and not isinstance(entry, bool):
        return (0, entry, "")
    return (1, 0, str(entry))


def composed_config(
    check_type: str, config: object, exceptions: Iterable[MonitorException]
) -> object:
    """The config as the API shows it (R-1637): the list of the check type holds the
    entries of the config and those of the no_rating exceptions in force, sorted, since
    the order of the exceptions says nothing. Without one the list keeps its order, but
    reads as a list all the same, a CSV in the store too (R-1848)."""
    kind = KIND_OF_TYPE.get(check_type)
    if kind is None or not isinstance(config, dict):
        return config
    key = OBJECT_KINDS[kind].list_key
    shown = [
        list_entry(kind, x.object_pattern)
        for x in exceptions
        if x.object_kind == kind and x.object_pattern
    ]
    if not shown:
        return {**config, key: list_entries(kind, config[key])} if key in config else config
    entries = _once(list_entries(kind, config.get(key, [])) + shown)
    return {**config, key: sorted(entries, key=_entry_order)}


def reads_list(kind: str, config: object) -> bool:
    """Whether a check with ``config`` reads its list of ``kind``: a service check reads
    ignore in the auto mode only (its list mode names the services), the others always."""
    return kind != "service" or (isinstance(config, dict) and config.get("mode") == "auto")


def from_unread_list(exc: MonitorException, config: object) -> bool:
    """Whether the migration of R-1637 made ``exc`` from a list the check does not read:
    it holds once someone has reviewed or changed it, as the entry had no effect."""
    return (
        exc.origin == "migration"
        and exc.reviewed_at is None
        and exc.updated_at is None
        and exc.object_kind is not None
        and not reads_list(exc.object_kind, config)
    )


def split_list(
    kind: str, config: dict, template: dict | None, standing: list[MonitorException]
) -> tuple[dict, list[str], list[MonitorException]]:
    """Split the list of ``kind`` in ``config`` (R-1637): an entry the template gives
    stays in the config, an entry a ``standing`` exception reads as is that exception's,
    any other becomes the pattern of a new no_rating exception; an entry no exception
    takes stays in the config (list_pattern), and so does each new one of a list the
    check does not read (reads_list). The config keeps the template's list as
    the template has it, so an own entry does not make it an override, and loses the
    key when the template has none and nothing stays. Returns the config to store, the
    patterns for new exceptions and the standing exceptions the list leaves out."""
    key = OBJECT_KINDS[kind].list_key
    read = reads_list(kind, config)
    given = list_entries(kind, template.get(key, [])) if template is not None else []
    seen: set[str] = set()
    kept: list = []
    patterns: list[str] = []
    # Matched by how it reads, so a list sent back as read keeps a glob made elsewhere.
    by_entry: dict[object, list[MonitorException]] = {}
    for x in standing:
        by_entry.setdefault(list_entry(kind, x.object_pattern), []).append(x)
    for entry in list_entries(kind, config[key]):
        try:
            matching = by_entry.get(entry, [])
        except TypeError:  # a stored config may carry a list or an object there
            matching = []
        seen.update(x.id for x in matching)
        pattern = list_pattern(kind, entry)
        if entry in given or (not matching and (pattern is None or not read)):
            kept.append(entry)
        elif not matching:
            patterns.append(pattern)
    left = [x for x in standing if x.id not in seen]
    if template is not None and key in template:
        if len(kept) == len(given) and all(entry in given for entry in kept):
            return {**config, key: template[key]}, patterns, left
    elif template is not None and not kept:
        return {k: v for k, v in config.items() if k != key}, patterns, left
    return {**config, key: kept}, patterns, left
