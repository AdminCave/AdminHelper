# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Object state (ADR 0004 §5, R-1559): the damped state of each object a check names.

A checker hands its objects to the engine next to `_details`, as
``metrics["_objects"] = {"complete": bool, "items": [{"kind", "id", "name", "status",
"reason", "stable"?, "excluded"?}], "others_ok"?: str, "rest"?: str, "kept"?: [{"kind",
"id"}]}``; the callers take it out of the metrics before they go to VictoriaMetrics.
apply_result calls apply_objects under the check's locked MonitorState row, so both result
paths write here in the same transaction and nothing else locks.

``others_ok`` is for a check that hears only of its bad objects (service_process in auto
mode): an incomplete result with it says that every stored object it does not name is ok,
for that reason.

``rest`` is the part of a bad result none of its items stands for, in words (the OOM kills
of system_state): the check then stands as an object of its own next to them. So it does
without ``rest`` when no item is as bad as the check, as after a run that failed.

``kept`` names the stored objects an incomplete result has no item for but still counts, by
their last state, in its status (a disk asleep): what they show, the check need not.

An item may carry ``"metrics": [{"key", "value", "unit"?, "warn"?, "crit"?, "below"?,
"status"?}]`` and ``"attributes": [{"key", "value"}]`` (R-1560): what the UI shows next to
the object's status. They are display, not state: apply_objects keeps them for the last
result in the check's MonitorState.object_values, not in the object rows.

Rows are written only when they change (ADR §12.4, variant C): there is no "last seen"
per object, that is the check's MonitorState.last_check.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import datetime

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.check_engine import MAX_MESSAGE, NOT_COLLECTED, damp_object
from app.core.bounds import storable
from app.models import MonitorCheck, MonitorObjectState, MonitorState, MonitorStatusChange

logger = logging.getLogger("monitor.objects")

# The width of monitor_object_state.object_key; a longer key keeps its start and ends
# in a hash of the whole, so two long keys with the same start stay apart.
KEY_MAX = 200
_HASH_CHARS = 16
# Objects one result may name, as many as discovery takes units (MAX_UNITS). A result
# cut here is incomplete: what fell off must not be marked gone.
MAX_OBJECTS = 1000
# Rows one check may hold, gone ones included (they stay 30 days): the ids come from
# agent reports, and a check whose ids keep changing would add rows and log rows with
# every report. A result creates no row above it and is then incomplete.
MAX_ROWS = 2 * MAX_OBJECTS
# Object rows one check may add to the status change log per UTC day; its own rows do not
# count. Damping stops nothing past the failure count, so objects whose status flips with
# every report would add rows each time, and the log keeps 90 days. This lets a check with
# MAX_OBJECTS objects come up and change each of them once; above it only the log row is
# left out, the object state still changes.
OBJECT_LOG_PER_DAY = MAX_ROWS
MAX_NAME = 200
_KIND_MAX = 40
# The width of monitor_object_state.excluded: the name of the setting (R-1636) or the id of
# the exception (R-1637) that excludes an object.
_EXCLUDED_MAX = 40
# The kind of the object a check without an object result stands for.
FALLBACK_KIND = "check"
# Worst first (ADR §3), the order of GET /objects; of two items under one key the
# worse one wins.
SEVERITY = ("critical", "warning", "unknown", "info", NOT_COLLECTED, "ok")
# bad_since holds while the status stays among these, across changes between them.
_BAD = ("warning", "critical", "unknown")
# The metrics and attributes one item may carry (R-1560); the entries past them are not read.
MAX_METRICS = 4
MAX_ATTRIBUTES = 8
_VALUE_KEY_MAX = 40
_UNIT_MAX = 12
_VALUE_TEXT_MAX = 200
# A larger integer is not exact as a JavaScript number, so the UI would show another one.
_INT_MAX = 2**53
# object_values of one check, encoded: one result can name MAX_OBJECTS objects, and their
# values would be read with every GET /objects of the check's server.
VALUES_MAX_BYTES = 256 * 1024


def object_key(server_id: str | None, kind: str, ident: str | None = None) -> str:
    """`<server>/<kind>/<id>`: without the server for a central check, without the id for
    a kind a host has once (cpu, memory, reboot …)."""
    key = "/".join(part for part in (server_id, kind, ident) if part)
    if len(key) <= KEY_MAX:
        return key
    digest = hashlib.sha256(key.encode()).hexdigest()[:_HASH_CHARS]
    return f"{key[: KEY_MAX - _HASH_CHARS - 1]}~{digest}"


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def cut_value(text: str) -> str:
    """``text`` as an attribute of an object shows it."""
    return _cut(text, _VALUE_TEXT_MAX)


def _rank(status: str) -> int:
    return SEVERITY.index(status) if status in SEVERITY else 0


def read_objects(raw: object, server_id: str | None) -> tuple[bool, dict[str, dict]]:
    """(told, the items by object key) of one object result, its texts capped: told when it
    tells of every object, naming them all or calling the others ok. An item this module
    does not take is left out, and nothing is told of the object it stood for."""
    whole, by_key = _read(raw, server_id)
    return whole and (raw.get("complete") is True or bool(raw.get("others_ok"))), by_key


def _read(raw: object, server_id: str | None) -> tuple[bool, dict[str, dict]]:
    """(whole, the items by object key): whole when this module took every item of the
    result, so what it does not name, the checker did not name either."""
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        return False, {}
    items = raw["items"]
    whole = len(items) <= MAX_OBJECTS
    by_key: dict[str, dict] = {}
    for item in items[:MAX_OBJECTS]:
        entry = _entry(item)
        if entry is None:
            whole = False
            continue
        key = object_key(server_id, entry["kind"], entry.pop("id"))
        held = by_key.get(key)
        if held is None or _rank(entry["status"]) < _rank(held["status"]):
            by_key[key] = entry
    return whole, by_key


def _entry(item: object) -> dict | None:
    """One item as apply_objects writes it; None for anything but an object with a kind
    and a known status."""
    if not isinstance(item, dict):
        return None
    # The ids, names and reasons come from the agent report or a target; a key is
    # encoded for its hash, a name stored. Nothing of it may hold what the database
    # cannot take.
    item = storable(item)
    kind, ident, status = item.get("kind"), item.get("id"), item.get("status")
    # FALLBACK_KIND is the check's own object: an item under it would be deleted and
    # created again with every result.
    if not isinstance(kind, str) or not 0 < len(kind) <= _KIND_MAX or kind == FALLBACK_KIND:
        return None
    if status not in SEVERITY or (ident is not None and not isinstance(ident, str)):
        return None
    ident = ident or None
    name, reason = item.get("name"), item.get("reason")
    excluded = item.get("excluded")
    if not isinstance(excluded, str) or not 0 < len(excluded) <= _EXCLUDED_MAX:
        excluded = None
    return {
        "kind": kind,
        "id": ident,
        "name": _cut(name if isinstance(name, str) and name else ident or kind, MAX_NAME),
        "status": status,
        "reason": _cut(reason if isinstance(reason, str) else "", MAX_MESSAGE),
        "stable": item.get("stable", True) is not False,
        "excluded": excluded,
        "metrics": _metrics(item.get("metrics")),
        "attributes": _attributes(item.get("attributes")),
    }


def _number(value: object) -> int | float | None:
    """A finite number the UI shows as it is, else None; a bool is no number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if abs(value) <= _INT_MAX else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return None


def _value_key(key: object, taken: set[str]) -> str | None:
    """The key of a metric or attribute, capped; None for none or one taken before, which
    the UI could not tell apart."""
    if not isinstance(key, str) or not key:
        return None
    key = _cut(key, _VALUE_KEY_MAX)
    return None if key in taken else key


def _metrics(raw: object) -> list[dict]:
    """The metrics of one item, read from its first MAX_METRICS entries. One without a key
    or a value is left out alone, a bad optional field of it too: they are display, so the
    result stays whole."""
    metrics: list[dict] = []
    taken: set[str] = set()
    for entry in raw[:MAX_METRICS] if isinstance(raw, list) else ():
        if not isinstance(entry, dict):
            continue
        key, value = _value_key(entry.get("key"), taken), entry.get("value")
        value = _cut(value, _VALUE_TEXT_MAX) if isinstance(value, str) else _number(value)
        if key is None or value is None or value == "":
            continue
        metric: dict = {"key": key, "value": value}
        unit = entry.get("unit")
        if isinstance(unit, str) and unit:
            metric["unit"] = _cut(unit, _UNIT_MAX)
        for bound in ("warn", "crit"):
            number = _number(entry.get(bound))
            if number is not None:
                metric[bound] = number
        if isinstance(entry.get("below"), bool):
            metric["below"] = entry["below"]
        if entry.get("status") in SEVERITY:
            metric["status"] = entry["status"]
        taken.add(key)
        metrics.append(metric)
    return metrics


def _attributes(raw: object) -> list[dict]:
    """The attributes of one item, read from its first MAX_ATTRIBUTES entries; one without
    a key or a text value is left out alone."""
    attributes: list[dict] = []
    taken: set[str] = set()
    for entry in raw[:MAX_ATTRIBUTES] if isinstance(raw, list) else ():
        if not isinstance(entry, dict):
            continue
        key, value = _value_key(entry.get("key"), taken), entry.get("value")
        if key is None or not isinstance(value, str) or not value:
            continue
        taken.add(key)
        attributes.append({"key": key, "value": _cut(value, _VALUE_TEXT_MAX)})
    return attributes


def _values(check: MonitorCheck, items: dict[str, dict]) -> str | None:
    """object_values of one result: the metrics and attributes of its objects that have
    any, by object key, encoded; None without any or above VALUES_MAX_BYTES."""
    values = {
        key: {"metrics": item["metrics"], "attributes": item["attributes"]}
        for key, item in items.items()
        if item["metrics"] or item["attributes"]
    }
    return _encode(check, values)


def _probe_metrics(check: MonitorCheck, state: MonitorState) -> list[dict]:
    """The metrics of a probe check's fallback object (R-1932): the values of its last
    run that the check shows, read like the metrics of an item; a flag as true or false."""
    if check.check_type != "probe" or not state.details:
        return []
    try:
        details = json.loads(state.details)
    except (json.JSONDecodeError, TypeError):
        return []
    raw = details.get("values") if isinstance(details, dict) else None
    if not isinstance(raw, dict):
        return []
    entries = [
        {"key": key, "value": str(value).lower() if isinstance(value, bool) else value}
        for key, value in raw.items()
    ]
    return _metrics(entries)


def _encode(check: MonitorCheck, values: dict[str, dict]) -> str | None:
    if not values:
        return None
    text = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    size = len(text.encode())
    if size > VALUES_MAX_BYTES:
        logger.warning(
            "Check %s: the values of its objects are left out, %d bytes of at most %d",
            check.id,
            size,
            VALUES_MAX_BYTES,
        )
        return None
    return text


def _set(row: MonitorObjectState, values: dict) -> None:
    """Assign only what differs, so an unchanged object costs no UPDATE."""
    for field, value in values.items():
        if getattr(row, field) != value:
            setattr(row, field, value)


def _bad_since(row: MonitorObjectState | None, status: str, start: datetime) -> datetime | None:
    """Since when the object is bad: kept across changes between bad statuses, `start`
    when it turns bad."""
    if status not in _BAD:
        return None
    if row is not None and row.status in _BAD and row.bad_since is not None:
        return row.bad_since
    return start


def apply_objects(
    db: Session,
    check: MonitorCheck,
    state: MonitorState,
    raw: dict | None,
    now: datetime,
    *,
    unrated: bool = False,
) -> None:
    """Write the objects of one result, damped like the check; `state` is the check's
    MonitorState as apply_result has just written it, `raw` the result's `_objects`.

    One read of the rows that can change, then only what changed. A complete result
    marks the objects it no longer names gone; an incomplete one leaves them as they
    are, or with `others_ok` turns them ok. The fallback object stands for the check
    while it has no object of its own, and next to them for a problem none of them
    carries (_uncarried). The values of the objects the result names go to
    `state.object_values`, written with every result like the state. An `unrated` result
    (not collected, stored as ok on the check) leaves the fallback object not collected."""
    whole, items = _read(raw, check.server_id)
    complete = whole and raw.get("complete") is True
    # Only from a result whose every item was taken: an item left out may be a bad object
    # the checker named, and it would be turned ok.
    others_ok = raw.get("others_ok") if whole and not complete else None
    # Not gone, or named again: the gone rows stay 30 days and are not read with every
    # result.
    can_change = MonitorObjectState.gone_at.is_(None)
    if items:
        can_change = or_(can_change, MonitorObjectState.object_key.in_(list(items)))
    rows = (
        db.query(MonitorObjectState)
        .filter(MonitorObjectState.check_id == check.id, can_change)
        .all()
    )
    stored = {row.object_key: row for row in rows if row.kind != FALLBACK_KIND}
    fallbacks = [row for row in rows if row.kind == FALLBACK_KIND]
    new = [key for key in items if key not in stored]
    if new:
        held = (
            db.query(func.count())
            .select_from(MonitorObjectState)
            .filter(MonitorObjectState.check_id == check.id)
            .scalar()
        )
        room = max(MAX_ROWS - held, 0)
        if len(new) > room:
            logger.warning(
                "Check %s: %d new objects not created, the check holds %d of %d rows",
                check.id,
                len(new) - room,
                held,
                MAX_ROWS,
            )
            complete = False
            for key in new[room:]:
                del items[key]
    changes: list[MonitorStatusChange] = []
    named = [
        _apply_item(db, check, stored.pop(key, None), key, item, now, changes)
        for key, item in items.items()
    ]
    if isinstance(others_ok, str) and others_ok:
        # Through _apply_item like a named object: damped, logged, and a row that is ok
        # already is not written.
        reason = _cut(storable(others_ok), MAX_MESSAGE)
        for key, row in stored.items():
            item = {
                "kind": row.kind,
                "name": row.name,
                "status": "ok",
                "reason": reason,
                "stable": row.stable,
            }
            _apply_item(db, check, row, key, item, now, changes)
    _log_changes(db, check, changes, now)
    state.object_values = _values(check, items)
    if complete:
        for row in stored.values():
            if row.gone_at is None:
                row.gone_at = now
    # A check that names objects, or kept them from an incomplete result (a failed run,
    # a report without the block), is not a check without objects.
    if items or any(row.gone_at is None for row in stored.values()):
        rest = raw.get("rest") if isinstance(raw, dict) else None
        rest = _cut(storable(rest), MAX_MESSAGE) if isinstance(rest, str) else ""
        named += [stored[key].status for key in _kept(check, raw) if key in stored]
        standing = any(row.status in _BAD for row in fallbacks)
        if _uncarried(state, named, rest, standing):
            _apply_fallback(db, check, state, fallbacks, unrated, beside=now, rest=rest)
        else:
            for row in fallbacks:
                db.delete(row)
    else:
        _apply_fallback(db, check, state, fallbacks, unrated)
        metrics = [] if unrated else _probe_metrics(check, state)
        if metrics:
            key = object_key(check.server_id, FALLBACK_KIND, check.id)
            state.object_values = _encode(check, {key: {"metrics": metrics, "attributes": []}})


def _apply_item(
    db: Session,
    check: MonitorCheck,
    row: MonitorObjectState | None,
    key: str,
    item: dict,
    now: datetime,
    changes: list[MonitorStatusChange],
) -> str:
    """Damp and write one object; a change of its status goes to `changes`. Returns the
    damped status."""
    old_status = row.status if row is not None else "pending"
    eff_status, fail_count, reason = damp_object(
        item["status"],
        row.fail_count if row is not None else 0,
        check.consecutive_fails,
        old_status,
        item["reason"],
    )
    values = {
        "kind": item["kind"],
        "name": item["name"],
        "status": eff_status,
        "reason": reason,
        "bad_since": _bad_since(row, eff_status, now),
        "fail_count": fail_count,
        "stable": item["stable"],
        # others_ok names no setting: an object it turns ok is no longer excluded.
        "excluded": item.get("excluded"),
        "gone_at": None,
    }
    if row is None:
        db.add(MonitorObjectState(check_id=check.id, object_key=key, since=now, **values))
    else:
        if eff_status != row.status:
            values["since"] = now
        _set(row, values)
    if eff_status != old_status:
        changes.append(
            MonitorStatusChange(
                check_id=check.id,
                object_key=key,
                old_status=old_status,
                new_status=eff_status,
                at=now,
                origin="state",
            )
        )
    return eff_status


def _log_changes(
    db: Session, check: MonitorCheck, changes: list[MonitorStatusChange], now: datetime
) -> None:
    """Add the object changes of one result to the status change log, as many as the
    check's budget for the UTC day of `now` still holds (OBJECT_LOG_PER_DAY)."""
    if not changes:
        return
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    logged = (
        db.query(func.count())
        .select_from(MonitorStatusChange)
        .filter(
            MonitorStatusChange.check_id == check.id,
            MonitorStatusChange.object_key.isnot(None),
            MonitorStatusChange.at >= day,
        )
        .scalar()
    )
    room = max(OBJECT_LOG_PER_DAY - logged, 0)
    if room and len(changes) >= room:
        # Once a day: the result that uses up the budget, even when it just fits.
        logger.warning(
            "Check %s: %d object status changes logged today, the daily limit; %d of the "
            "%d of this result and all further ones are not logged until midnight UTC",
            check.id,
            OBJECT_LOG_PER_DAY,
            len(changes) - room,
            len(changes),
        )
    db.add_all(changes[:room])


def _kept(check: MonitorCheck, raw: object) -> list[str]:
    """The keys of the stored objects the result says it keeps."""
    kept = raw.get("kept") if isinstance(raw, dict) else None
    return [
        object_key(check.server_id, ref["kind"], storable(ref["id"]))
        for ref in (kept if isinstance(kept, list) else [])
        if isinstance(ref, dict)
        and isinstance(ref.get("kind"), str)
        and isinstance(ref.get("id"), str)
    ]


def _uncarried(state: MonitorState, named: list[str], rest: str, standing: bool) -> bool:
    """Whether the result just written on the check is bad by something none of the
    objects it names or keeps shows (`named`: their damped statuses): `rest`, or a status
    worse than theirs. The stored objects a failed run does neither with do not count: they
    show the run before.

    Not by what the damping alone holds: in its recovery hold the check stands bad on an
    ok result, and a held stage leaves it worse than its object. A fallback `standing` bad
    already recovers with the check instead."""
    rank = _rank(state.status)
    if not standing:
        rank = max(rank, _rank(state.last_raw_status))
    if rank > _rank("unknown"):
        return False
    return bool(rest) or all(_rank(status) > rank for status in named)


def _apply_fallback(
    db: Session,
    check: MonitorCheck,
    state: MonitorState,
    fallbacks: list[MonitorObjectState],
    unrated: bool,
    *,
    beside: datetime | None = None,
    rest: str = "",
) -> None:
    """The object of a check without objects of its own: the check, with its damped
    status, reason and since. Its changes are the check's rows in the status change log,
    so it writes none.

    `beside` (the time of the result) puts it next to the check's objects, for a problem
    they do not carry: since then, not since the check is bad, which may be for one of
    them; its reason is `rest` if the result has one."""
    key = object_key(check.server_id, FALLBACK_KIND, check.id)
    row = None
    for other in fallbacks:
        if other.object_key == key:
            row = other
        else:  # the check moved to another server
            db.delete(other)
    # An unrated result is stored as ok on the check; its object says why nothing was rated,
    # unless the check still holds a reported problem in its recovery hold (R-1930).
    status = NOT_COLLECTED if unrated and state.status == "ok" else state.status
    since = state.since
    if beside is not None:
        since = row.since if row is not None and row.status == status else beside
    values = {
        "kind": FALLBACK_KIND,
        "name": _cut(check.name, MAX_NAME),
        "status": status,
        # Not the message of an ok check: a ping or http check names its latency there,
        # and the row would be written with every run.
        "reason": "" if status == "ok" else rest or state.message or "",
        "since": since,
        # The check's since: a check that stood critical before the update did not
        # turn bad on it.
        "bad_since": _bad_since(row, status, since),
        "fail_count": min(state.fail_count, check.consecutive_fails),
        "stable": True,
        "gone_at": None,
    }
    if row is None:
        db.add(MonitorObjectState(check_id=check.id, object_key=key, **values))
    else:
        _set(row, values)
