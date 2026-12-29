# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Alerter — webhook + email dispatch for monitoring alerts.

Called from both BG dispatch paths whenever a check evaluation diverges from
the last reported status (sent-state, docs/features/alert-sent-state.md).
Evaluates alert rules, cooldown and sends out notifications.
"""

from __future__ import annotations

import json
import logging
import smtplib
import ssl
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import NamedTuple
from urllib.parse import urlparse

import httpx
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from ah_common import mail_template, smtp
from ah_common.ssrf import UrlVerdict, check_target, pinned_client
from app import notify_config
from app.core.bounds import storable
from app.core.config import (
    INTERNAL_API_KEY,
    SERVER_HUB_URL,
    SMTP_CA_FILE,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
)
from app.core.time import utcnow_naive
from app.exception_scope import Muting, is_maintenance_shaped, load_muting, running_now, runs
from app.models import (
    MonitorAlertLog,
    MonitorAlertRule,
    MonitorCheck,
    MonitorState,
)

logger = logging.getLogger("monitor.alerter")

# Hub severity of a transition = the worse of the two states (info<warning<
# critical), capped at the check's severity. A recovery (warning->ok) therefore
# keeps the "warning" level so it still reaches subscribers with a warning
# threshold; an escalation (ok->critical) is "critical", for a check with
# severity warning "warning". unknown is treated as warning-level. ok and
# pending are level 0 ("nothing wrong"), so a check first coming up clean
# (pending->ok) and every transition of an info check are NOT pushed (see
# emit_to_hub). The same table caps the label in the message subject.
_STATUS_LEVEL = {"ok": 0, "info": 0, "pending": 0, "unknown": 1, "warning": 1, "critical": 2}
_LEVEL_SEVERITY = {0: "info", 1: "warning", 2: "critical"}
_SEVERITY_LEVEL = {"info": 0, "warning": 1, "critical": 2}

# The longest title the hub takes: IncomingEvent.title in the server
# (apps/server/app/modules/notifications/schemas.py). A longer one turns the push
# into a 422, and the bell gets nothing; test_alerter_hub keeps both equal.
HUB_TITLE_MAX = 512
# The rule results the hub takes with an event, and the longest rule name
# (IncomingEvent.rules, IncidentRule.name): the same 422 past either.
HUB_RULES_MAX = 50
HUB_RULE_NAME_MAX = 200

# In the subject, every control character of the check name (Unicode category Cc: C0, DEL,
# C1) and the line and paragraph separators become a space, one for one. The subject is a
# mail header value, and Python's email package refuses to write a header that spans more
# than one line, so the mail would not go out. Text and check_name keep the name as it is.
_SUBJECT_TO_SPACE = str.maketrans(
    dict.fromkeys([*range(0x20), *range(0x7F, 0xA0), 0x2028, 0x2029], " ")
)


def subject_safe(text: str) -> str:
    """``text`` fit for a mail subject: control characters and line separators
    become a space (_SUBJECT_TO_SPACE)."""
    return text.translate(_SUBJECT_TO_SPACE)


def alert_status(status: str) -> str:
    """The status a notification sees: info is a hint without an alarm (R-1280) and
    reports like ok, so warning -> info is a recovery and ok <-> info stays silent."""
    return "ok" if status == "info" else status


def resolve_notification(notified_status: str | None, new_status: str) -> str:
    """Sent-state decision (docs/features/alert-sent-state.md): compare the
    status the alerter last actually reported with the current evaluation.

    Returns:
        "notify"     — report the discrepancy (alert or recovery).
        "silent_ack" — record new_status as reported WITHOUT notifying: an ok
                       that never had a reported problem (first evaluation,
                       unknown flapping) must not dispatch a recovery.
        "skip"       — nothing to report; notified_status stays untouched so a
                       suppressed discrepancy survives for later catch-up.
    """
    new_status = alert_status(new_status)
    if new_status == notified_status:
        return "skip"
    # unknown never notifies (unknown policy) and never counts as reported —
    # the pre-unknown discrepancy stays pending.
    if new_status == "unknown":
        return "skip"
    if new_status == "ok" and notified_status not in ("warning", "critical"):
        return "silent_ack"
    return "notify"


def enabled_rules(db: Session) -> list[MonitorAlertRule]:
    return db.query(MonitorAlertRule).filter(MonitorAlertRule.enabled.is_(True)).all()


def reported_status(notified: str | None) -> str:
    """The receiver-facing "old" status: the last REPORTED one. None/pending/unknown
    mean "nothing was ever reported" (unknown only via the migration backfill) and
    read as ok."""
    return notified if notified not in (None, "pending", "unknown") else "ok"


def rule_applies(
    db: Session, rule: MonitorAlertRule, check: MonitorCheck, *, is_recovery: bool
) -> bool:
    if not _rule_matches(rule, check):
        return False
    # Never block recovery alerts via cooldown
    if not is_recovery and _is_in_cooldown(db, rule, check):
        logger.debug("Alert-Rule %s fuer Check %s im Cooldown", rule.id, check.id)
        return False
    return True


def held_by_cooldown(
    db: Session, rules: Iterable[MonitorAlertRule], check: MonitorCheck, status: str
) -> bool:
    """Whether a problem of `status` reaches no rule now only because each rule that
    matches the check is in its cooldown. A recovery passes the cooldown."""
    if status == "ok":
        return False
    matching = [rule for rule in rules if _rule_matches(rule, check)]
    return bool(matching) and all(_is_in_cooldown(db, rule, check) for rule in matching)


class RuleResult(NamedTuple):
    """What one send of an alert rule did, for the hub's incident (hub_rules).
    server_id is the server the rule is bound to (match_server_id): a bundle never
    names such a rule (alert_bundle._bundle_payload)."""

    name: str
    channel: str
    ok: bool
    server_id: str | None


def send_to_rule(
    db: Session,
    rule: MonitorAlertRule,
    members: Sequence[tuple[MonitorCheck, str]],
    msg: dict,
    new_status: str,
    sent_at: datetime | None = None,
) -> RuleResult:
    """Sends one message over the rule's channel and adds an alert-log row per
    member (check, reported old status), so the rule's cooldown per check holds.
    The first member stands in as the check the channel names in its service log.
    Without ``sent_at`` the rows carry the time after the send."""
    try:
        success, error = _dispatch(rule, members[0][0], msg)
    except Exception as exc:
        # Isolate each rule's dispatch: a misconfigured rule (e.g. smtp_port "abc" or
        # non-string recipients, which parse in _send_email BEFORE its own try) would
        # otherwise abort the whole loop — no db.flush(), and execute_check rolls back every
        # other rule's already-created alert log, silently suppressing all their alerts (4.45).
        logger.exception("Alert dispatch failed for rule %s", rule.id)
        success, error = False, f"Dispatch failed ({type(exc).__name__})"
    stamp = sent_at if sent_at is not None else utcnow_naive()
    for check, old_status in members:
        db.add(
            MonitorAlertLog(
                alert_rule_id=rule.id,
                check_id=check.id,
                old_status=old_status,
                new_status=new_status,
                sent_at=stamp,
                success=success,
                error=storable(error),
            )
        )
    return RuleResult(rule.name, rule.channel, success, rule.match_server_id)


def process_alert(
    db: Session,
    check: MonitorCheck,
    old_status: str,
    new_status: str,
) -> None:
    """Evaluates all alert rules and sends out matching notifications.

    Sent-state semantics (docs/features/alert-sent-state.md): the decision is
    driven by MonitorState.notified_status — the status last actually reported
    — not by the raw transition. Suppressed discrepancies (maintenance,
    host-down) leave notified_status untouched, so a later evaluation catches
    them up once the suppression is gone. ``old_status`` is the caller's
    transition context; it only serves as the notified fallback when no state
    row exists. ``new_status`` is likewise only a snapshot — the CURRENT
    state.status re-read under the lock is authoritative.

    Claim-then-dispatch: the claim (notified_status = current, unless every
    matching rule is in its cooldown: then it stays open) is committed by
    THIS function BEFORE any channel I/O, so the row lock never spans
    webhook/SMTP timeouts and a later commit failure cannot re-fire an
    already-sent alert (at-most-once). The alert-log rows written afterwards
    are only flushed — the caller's commit persists them. The claim also
    reserves the bell's slot (hub_status, hub_sent_at); handing it back after a
    failed hub POST likewise comes with the caller's commit.
    """
    claim = _claim_transition(db, check, old_status, new_status)
    if claim is None:
        return

    # Build the alert message once per transition on the caller's session, then
    # reuse it for every rule dispatch and the hub emit — avoids N+1 sessions and
    # a text that could diverge if the state row changed between builds (2.30).
    msg = build_message(db, check, claim.reported_old, claim.new_status)

    is_recovery = claim.new_status == "ok"
    results: list[RuleResult] = []
    for rule in claim.rules:
        if rule_applies(db, rule, check, is_recovery=is_recovery):
            results.append(
                send_to_rule(db, rule, [(check, claim.reported_old)], msg, claim.new_status)
            )

    # The claim was committed before the I/O above; only the alert-log rows
    # remain for the caller's commit.
    db.flush()

    _notify_bell(db, check, claim, msg, results)


class _Claim(NamedTuple):
    """What _claim_transition committed: the transition to report and the bell's
    slot before and after the reservation."""

    state: MonitorState | None
    rules: list[MonitorAlertRule]
    reported_old: str
    new_status: str
    hub_emit: bool
    hub_before: tuple[str | None, datetime | None]
    hub_reserved: tuple[str | None, datetime | None]


def _claim_transition(
    db: Session, check: MonitorCheck, old_status: str, new_status: str
) -> _Claim | None:
    """The claim phase of process_alert — a short FOR UPDATE window with no I/O
    inside, committed before any channel I/O. None when nothing is to be sent."""
    # The lock serializes concurrent BG dispatches for the same check: the second
    # one re-reads the already-claimed notified_status and skips (no-op on sqlite).
    state = (
        db.query(MonitorState).filter(MonitorState.check_id == check.id).with_for_update().first()
    )
    # Re-read the CURRENT status under the lock: the caller's new_status may be
    # stale when dispatches run out of submission order — dispatching the
    # snapshot would report a phantom transition and move notified backwards.
    current = alert_status(state.to_report()[0] if state is not None else new_status)
    notified = state.notified_status if state is not None else old_status
    decision = resolve_notification(notified, current)
    if decision == "skip":
        # Nothing new to report (incl. every transition INTO 'unknown' — the
        # unknown policy; a pre-unknown discrepancy stays pending for catch-up).
        return None
    if decision == "silent_ack":
        # An ok that never had a reported problem (first evaluation, unknown
        # flapping): record it as reported WITHOUT dispatching a recovery.
        if state is not None:
            state.notified_status = current
            db.flush()
        return None

    # no_notify exceptions (maintenance windows among them) and host-down
    # (muted_reason): the state transition has already been persisted by the caller —
    # only notifications are muted, and notified_status stays untouched for the
    # catch-up. No alert-log entry either: the log records SENT notifications.
    now = utcnow_naive()
    reason = muted_reason(db, check, now)
    if reason is not None:
        logger.debug("Alert for check %s suppressed (%s)", check.id, reason)
        return None
    # Stopped since its result was written: what the bell shows of it is cleared by the stop.
    if not running_now(db, [check], now):
        logger.debug("Alert for check %s dropped, it no longer runs", check.id)
        return None

    rules = enabled_rules(db)
    hub_emit, hub_before, hub_reserved = _reserve_bell(state, check, notified, current)

    # Claim BEFORE the channel I/O and commit it: the row lock is released, so
    # scheduler workers and push threads never wait on webhook/SMTP timeouts
    # (the 5.3 isolation stays intact), and a commit failure after the send can
    # no longer re-fire an already-sent alert — at-most-once by design
    # ("reported" = the claim persisted).
    # A problem every matching rule holds back stays open instead of counting as
    # reported (R-1947): a relapse or an escalation in the cooldown would otherwise
    # never reach a channel. The next evaluation tries again; the bell keeps its own
    # slot. A held claim sends to no rule, even one whose cooldown ends before the
    # send: it is still open and would go out a second time.
    held = state is not None and held_by_cooldown(db, rules, check, current)
    if state is not None:
        if not held:
            state.notified_status = current
        if hub_emit:
            state.hub_status, state.hub_sent_at = hub_reserved
        db.commit()
    # The receiver-facing "old" is the last REPORTED status, not the raw
    # transition: a catch-up after host-down reads ok -> critical, a
    # post-maintenance recovery critical -> ok.
    return _Claim(
        state,
        [] if held else rules,
        reported_status(notified),
        current,
        hub_emit,
        hub_before,
        hub_reserved,
    )


def _reserve_bell(
    state: MonitorState | None, check: MonitorCheck, notified: str | None, new_status: str
) -> tuple[bool, tuple[str | None, datetime | None], tuple[str | None, datetime | None]]:
    """(emit, slot before, slot reserved) of the bell for this transition.

    The bell (notification hub) decides under the claim's lock (hub_decision)
    and its slot is reserved with the claim, so a dispatch
    of this check that starts while this one is still in its hub POST reads what
    this one is about to show, not the record from before. What the bell skips is
    dropped: the claim records the transition as reported, nothing is caught up.
    Without a state row (the notified fallback) the bell is taken to have shown
    what the rules reported, and nothing is recorded."""
    now = utcnow_naive()
    if state is not None:
        before = (state.hub_status, state.hub_sent_at)
    else:
        before = (_capped_status(notified, check.severity), None)
    emit = hub_decision(before[0], new_status, check.severity) == "emit"
    return emit, before, bell_record(new_status, check.severity, before[1], now)


def _notify_bell(
    db: Session, check: MonitorCheck, claim: _Claim, msg: dict, results: list[RuleResult]
) -> None:
    """Next to the rule-based webhook/email dispatch, push the transition with
    what the rules did (``results``) to the server's notification hub for per-user
    routing; a failed POST hands the reserved slot back."""
    if not claim.hub_emit:
        return
    severity = bell_severity(
        claim.hub_before[0], claim.reported_old, claim.new_status, check.severity
    )
    if emit_to_hub(
        check, claim.reported_old, claim.new_status, msg, severity=severity, rules=results
    ):
        return
    if claim.state is not None:
        release_hub_slot(db, check.id, claim.hub_reserved, claim.hub_before)


def release_hub_slot(
    db: Session,
    check_id: str,
    reserved: tuple[str | None, datetime | None],
    before: tuple[str | None, datetime | None],
) -> None:
    """Give back the bell slot of a hub POST that failed — only while the row
    still carries this reservation: a dispatch that reserved after this one keeps
    its own. Comes with the caller's commit, like the alert-log rows."""
    db.query(MonitorState).filter(
        MonitorState.check_id == check_id,
        MonitorState.hub_status == reserved[0],
        MonitorState.hub_sent_at.is_not_distinct_from(reserved[1]),
    ).update({"hub_status": before[0], "hub_sent_at": before[1]}, synchronize_session=False)


def muted_reason(db: Session, check: MonitorCheck, now: datetime) -> str | None:
    """Why the notifications of the check are muted at ``now``; None when they
    are not.

    "maintenance window" — the narrowest active no_notify exception over the
    check is a maintenance window, of the check's server or of all servers
    (collect-but-mute, T25); it mutes every check, the heartbeat and the Host
    Ping included.
    "exception" — the narrowest one is any other no_notify exception: of the
    check, of its check type, of a tag of its server, or a server or all exception
    without a window (exception_scope.narrowest, ADR 0004 §7); or a no_rating one of
    the check, its check type, its server or a tag, which goes first (R-1903). Active
    means in its window and, with a condition, while the condition holds
    (exception_state): one that rests or ended mutes nothing, so the next evaluation
    reports.
    "host down" — the server's heartbeat or Host Ping stands critical
    (_host_is_down): one incident, one notification.
    "silent check" — a module check a catalog update added and the admin has not
    adopted yet (module_sync): evaluated and shown, alerted only once adopted."""
    if check.silent:
        return "silent check"
    excepted = _exception_reason(load_muting(db, now), check, now)
    if excepted:
        return excepted
    if _host_is_down(db, check):
        return "host down"
    return None


def _exception_reason(muting: Muting, check: MonitorCheck, now: datetime) -> str | None:
    """The muted reason of the exception over the check (Muting.over), or None."""
    hit = muting.over(check.id, check.check_type, check.server_id, now)
    if hit is None:
        return None
    return "maintenance window" if is_maintenance_shaped(hit) else "exception"


# def_id of the check in the built-in template "Host Ping" (builtin_templates.py).
# Only its ping signals host-down: a ping set up by hand may aim at another target
# (a gateway, say) and must not mute the whole server.
HOST_PING_DEF_ID = "host-ping"


def _host_is_down(db: Session, check: MonitorCheck) -> bool:
    """True when a running check of the same server that signals host-down
    stands critical (Alertmanager inhibition pattern), by rank:

    - the Host Ping (ping check with template_def_id HOST_PING_DEF_ID): never;
    - agent_ping: a Host Ping;
    - every other check: an agent_ping or a Host Ping.

    So a critical heartbeat never mutes the Host Ping, and the two do not
    silence each other when the host is gone. No check mutes itself; checks
    without a server are never muted.

    ANY-semantics on purpose: with several signal checks per server (manual
    plus template is possible — no unique constraint), picking an arbitrary row
    would make suppression depend on row order; filtering on critical makes it
    deterministic."""
    if not check.server_id:
        return False
    if check.check_type == "ping" and check.template_def_id == HOST_PING_DEF_ID:
        return False
    host_ping = and_(
        MonitorCheck.check_type == "ping", MonitorCheck.template_def_id == HOST_PING_DEF_ID
    )
    if check.check_type == "agent_ping":
        signal = host_ping
    else:
        signal = or_(MonitorCheck.check_type == "agent_ping", host_ping)
    row = (
        db.query(MonitorState.status)
        .join(MonitorCheck, MonitorCheck.id == MonitorState.check_id)
        .filter(
            MonitorCheck.server_id == check.server_id,
            signal,
            runs,
            MonitorState.status == "critical",
        )
        .first()
    )
    return row is not None


def muted_reasons(
    db: Session, checks: Sequence[MonitorCheck], now: datetime
) -> dict[str, str | None]:
    """muted_reason for every check of a status page, by check id: the exceptions and the
    critical host-down signals of the page's servers load once per call, not once per
    check (R-1225). Same order and rank as muted_reason and _host_is_down; a test holds
    the two in step over every reason."""
    if not checks:
        return {}
    muting = load_muting(db, now)
    server_ids = {c.server_id for c in checks if c.server_id}
    # server_id -> which signals stand critical there: "agent_ping", "host_ping".
    down: dict[str, set[str]] = {}
    if server_ids:
        host_ping = and_(
            MonitorCheck.check_type == "ping", MonitorCheck.template_def_id == HOST_PING_DEF_ID
        )
        rows = (
            db.query(MonitorCheck.server_id, MonitorCheck.check_type)
            .join(MonitorState, MonitorState.check_id == MonitorCheck.id)
            .filter(
                MonitorCheck.server_id.in_(server_ids),
                or_(MonitorCheck.check_type == "agent_ping", host_ping),
                runs,
                MonitorState.status == "critical",
            )
            .distinct()
            .all()
        )
        for server_id, check_type in rows:
            down.setdefault(server_id, set()).add(
                "agent_ping" if check_type == "agent_ping" else "host_ping"
            )

    def reason(check: MonitorCheck) -> str | None:
        if check.silent:
            return "silent check"
        excepted = _exception_reason(muting, check, now)
        if excepted:
            return excepted
        signals = down.get(check.server_id, set()) if check.server_id else set()
        if check.check_type == "ping" and check.template_def_id == HOST_PING_DEF_ID:
            signals = set()
        elif check.check_type == "agent_ping":
            signals = signals & {"host_ping"}
        return "host down" if signals else None

    return {c.id: reason(c) for c in checks}


def _severity_level(severity: str) -> int:
    """Level of a check's severity. A value outside VALID_SEVERITIES (the routers
    reject it) caps nothing rather than silence an alert."""
    return _SEVERITY_LEVEL.get(severity, 2)


def _hub_severity(old_status: str, new_status: str, severity: str) -> str:
    """Severity of a transition for the hub = the worse of the two states, at most
    the check's severity."""
    level = max(_STATUS_LEVEL.get(old_status, 1), _STATUS_LEVEL.get(new_status, 1))
    return _LEVEL_SEVERITY[min(level, _severity_level(severity))]


def highest_severity(severities: Iterable[str]) -> str:
    return _LEVEL_SEVERITY[max(_severity_level(s) for s in severities)]


def capped_label(status: str, severity: str) -> str:
    """The label of a message subject: the status at most at the severity."""
    return _LEVEL_SEVERITY[min(_STATUS_LEVEL.get(status, 1), _severity_level(severity))].upper()


def bell_severity(hub_status: str | None, old_status: str, new_status: str, severity: str) -> str:
    """The level a transition reaches the bell with: capped at the check's severity
    (_hub_severity). A recovery reaches it at the level its alarm reached it with
    (``hub_status``), not at the check's severity as it is now: lowered in between,
    a subscriber with min_severity critical would see the alarm but never the
    all-clear."""
    if new_status == "ok":
        return hub_status
    return _hub_severity(old_status, new_status, severity)


def bell_record(
    status: str, severity: str, sent_at: datetime | None, now: datetime
) -> tuple[str | None, datetime | None]:
    """(hub_status, hub_sent_at) once the bell showed ``status``: a problem
    stamps hub_sent_at, a recovery leaves it as it was. The pair tells one
    reservation from a later one (release_hub_slot)."""
    return _capped_status(status, severity), sent_at if status == "ok" else now


def _capped_status(status: str | None, severity: str) -> str | None:
    """What hub_status records of a status: a problem at most at the check's
    severity, the level its event reached the bell with (warning/critical, info
    for a check with severity info); any other status as it is."""
    if status in ("warning", "critical"):
        return _LEVEL_SEVERITY[min(_STATUS_LEVEL[status], _severity_level(severity))]
    return status


def hub_decision(hub_status: str | None, new_status: str, severity: str) -> str:
    """Bell decision for a transition the alerter reports. The bell has no
    cooldown here: the hub folds the events of a check into one incident and
    decides whom it pings (docs/features/arch-notify-incidents.md).

    ``hub_status`` is what the bell last showed of the check (_capped_status).

    Returns:
        "emit" — a recovery of a problem the bell showed; any problem at capped
                 level warning or critical.
        "skip" — a recovery of a problem the bell never showed; a problem at
                 capped level info.
    """
    if new_status == "ok":
        # The bell clears only what it showed, at the level it showed it.
        return "emit" if hub_status in ("warning", "critical") else "skip"
    level = min(_STATUS_LEVEL.get(new_status, 1), _severity_level(severity))
    return "skip" if level == 0 else "emit"


def hub_key(check: MonitorCheck) -> str:
    """The incident key of the check's events: the hub folds them into one
    incident. Check ids are uuid4 strings, far below the hub's 200."""
    return f"check:{check.id}"


def hub_rules(results: Iterable[RuleResult]) -> list[dict]:
    """Rule results as the hub takes them (IncomingEvent.rules): one entry per
    name and channel, ok only when each of its sends went out. A rule name may be
    empty or of any length: an empty one is named, a long one cut at
    HUB_RULE_NAME_MAX; past HUB_RULES_MAX entries the rest is left out."""
    merged: dict[tuple[str, str], bool] = {}
    for result in results:
        name = result.name or "(unnamed)"
        if len(name) > HUB_RULE_NAME_MAX:
            name = name[: HUB_RULE_NAME_MAX - 1] + "\u2026"
        key = (name, result.channel)
        merged[key] = merged.get(key, True) and result.ok
    return [
        {"name": name, "channel": channel, "ok": ok}
        for (name, channel), ok in list(merged.items())[:HUB_RULES_MAX]
    ]


def emit_to_hub(
    check: MonitorCheck,
    old_status: str,
    new_status: str,
    msg: dict,
    severity: str | None = None,
    rules: Iterable[RuleResult] | None = None,
) -> bool:
    """Push the status transition to the server's notification hub (best-effort).

    The server owns the user<->server mapping and decides who gets notified;
    monitoring stays a pure event source. A failed push must never break the
    alert path, so errors are logged, not raised. ``severity`` replaces the one
    computed from the transition (process_alert: a recovery at the level of its
    alarm). ``rules``: what the alert rules did with the transition, none sent
    is an empty list; without it the hub shows no rules. Returns whether the hub
    accepted the event."""
    if severity is None:
        severity = _hub_severity(old_status, new_status, check.severity)
    # An info-level transition only involves ok/pending — not notification-worthy
    # (e.g. a check first coming up clean, or flapping at the bottom) — or belongs
    # to a check with severity info. Skip it so it never spams the hub; real
    # recoveries (warning/critical -> ok) keep their severity and are pushed.
    if severity == "info":
        return False
    # The check name has no length limit; mail and webhook keep the full subject.
    title = msg["subject"]
    if len(title) > HUB_TITLE_MAX:
        title = title[: HUB_TITLE_MAX - 1] + "\u2026"
    payload = {
        "event_type": "monitoring.check.transition",
        "severity": severity,
        "category": "monitoring",
        "title": title,
        "body": msg["text"],
        "source_type": "server",
        "source_id": check.server_id,
        # severity is worse-of-both so recoveries reach warning-level
        # subscribers, capped at the check's severity so a warning check
        # never fires the critical-only alert.triggered hook; new_status lets
        # the server distinguish a real alert from a recovery (the hook must
        # not fire on the critical -> ok leg).
        "new_status": new_status,
        "incident_key": hub_key(check),
    }
    if rules is not None:
        payload["rules"] = hub_rules(rules)
    return post_hub_event(payload, check.name)


def post_hub_event(payload: dict, label: str) -> bool:
    """POST one event to the server's notification hub; True when the hub
    accepted it. Never raises: errors are logged under ``label``."""
    if not SERVER_HUB_URL or not INTERNAL_API_KEY:
        return False
    try:
        resp = httpx.post(
            f"{SERVER_HUB_URL}/api/internal/events",
            json=payload,
            headers={"X-Internal-Key": INTERNAL_API_KEY},
            timeout=5,
            follow_redirects=False,
        )
        # httpx does not raise on 4xx/5xx — a rejected push (e.g. 403 from a
        # MONITOR_API_KEY mismatch) would otherwise be silently lost.
        if resp.status_code >= 300:
            logger.warning("Hub-Emit abgelehnt (%s): HTTP %s", label, resp.status_code)
            return False
    except Exception as exc:
        logger.warning("Hub-Emit fehlgeschlagen (%s): %s", label, exc)
        return False
    return True


def _rule_matches(rule: MonitorAlertRule, check: MonitorCheck) -> bool:
    """Checks whether an alert rule matches the check."""
    if rule.match_severity and rule.match_severity != check.severity:
        return False
    return not (rule.match_server_id and rule.match_server_id != check.server_id)


def _is_in_cooldown(db: Session, rule: MonitorAlertRule, check: MonitorCheck) -> bool:
    """Checks whether cooldown is still active for this rule+check combination."""
    # NULL is the default 30 of the schema, the template sync and the column: the
    # column is nullable, and PUT /alerts/{id} stores an explicit null.
    minutes = 30 if rule.cooldown_minutes is None else rule.cooldown_minutes
    try:
        cutoff = utcnow_naive() - timedelta(minutes=minutes)
    except OverflowError:
        # The schema allows up to int32 minutes, about 4000 years: a window that
        # reaches back before year 1 counts every earlier successful send.
        cutoff = datetime.min
    recent = (
        db.query(MonitorAlertLog)
        .filter(
            MonitorAlertLog.alert_rule_id == rule.id,
            MonitorAlertLog.check_id == check.id,
            MonitorAlertLog.sent_at >= cutoff,
            MonitorAlertLog.success.is_(True),
            # A recovery is not an alert (R-1690): counting it held back a second
            # failure shortly after the all-clear on every channel of the rule.
            MonitorAlertLog.new_status != "ok",
        )
        .first()
    )
    return recent is not None


def _dispatch(
    rule: MonitorAlertRule,
    check: MonitorCheck,
    msg: dict,
) -> tuple[bool, str | None]:
    """Sends the notification over the configured channel."""
    try:
        config = json.loads(rule.channel_config) if rule.channel_config else {}
    except (json.JSONDecodeError, TypeError):
        return False, "Invalid channel_config"

    if rule.channel == "webhook":
        return _send_webhook(config, rule, check, msg)
    elif rule.channel == "email":
        return _send_email(config, rule, check, msg)
    else:
        return False, f"Unknown channel: {rule.channel}"


def build_message(db: Session, check: MonitorCheck, old_status: str, new_status: str) -> dict:
    """Builds the alert message as a dict. Uses the caller's session (built once
    per transition in process_alert), so it must not open its own (2.30)."""
    status_icons = {
        "ok": "\u2705",
        "warning": "\u26a0\ufe0f",
        "critical": "\U0001f534",
        "unknown": "\u2753",
    }
    is_recovery = new_status == "ok"
    subject_name = check.name.translate(_SUBJECT_TO_SPACE)

    if is_recovery:
        subject = f"[AdminHelper Monitor] RECOVERY: {subject_name}"
        text = (
            f"RECOVERY\n"
            f"Check: {check.name} ({check.check_type})\n"
            f"Status: {old_status} \u2192 OK\n"
            f"The check is OK again."
        )
    else:
        label = "CRITICAL" if new_status == "critical" else new_status.upper()
        # The subject (and with it the bell title) is capped at the check's
        # severity; the text keeps the real status.
        subject = (
            f"[AdminHelper Monitor] {capped_label(new_status, check.severity)}: {subject_name}"
        )
        text = (
            f"{label}\n"
            f"Check: {check.name} ({check.check_type})\n"
            f"Status: {old_status} \u2192 {new_status}\n"
            f"Severity: {check.severity}"
        )

    # Append check-state message (e.g. "Port 22: Connection refused")
    try:
        state = db.query(MonitorState).filter(MonitorState.check_id == check.id).first()
        message = state.to_report()[1] if state else None
        if message:
            text += f"\nDetails: {message}"
    except Exception:
        logger.warning(
            "State-Message fuer Check '%s' konnte nicht geladen werden", check.name, exc_info=True
        )

    return {
        "check_name": check.name,
        "check_type": check.check_type,
        "server_id": check.server_id,
        "severity": check.severity,
        "old_status": old_status,
        "new_status": new_status,
        "is_recovery": is_recovery,
        "icon": status_icons.get(new_status, ""),
        "subject": subject,
        "text": text,
    }


def _log_host(url: str) -> str:
    """The host of a webhook URL for the service log. Many webhook services carry
    the credential in the path or the query, so nothing else of the URL is logged."""
    try:
        return urlparse(url).hostname or "?"
    except ValueError:
        # urlparse raises on a malformed IPv6 literal ("http://[::1").
        return "?"


def _webhook_failure(exc: Exception) -> str:
    """The alert-log reason for a failed webhook request: a fixed text per kind of
    error. The exception text goes to the service log only."""
    if isinstance(exc, httpx.TimeoutException):
        return "Webhook request timed out"
    if isinstance(exc, httpx.ConnectError):
        return "Webhook connection failed"
    return f"Webhook request failed ({type(exc).__name__})"


def _send_webhook(
    config: dict,
    rule: MonitorAlertRule,
    check: MonitorCheck,
    msg: dict,
) -> tuple[bool, str | None]:
    """Sends the alert to a webhook URL."""
    url = config.get("url")
    if not url:
        return False, "No webhook URL configured"

    # SSRF guard: a webhook URL is user-supplied; reject private/reserved
    # targets so it cannot probe the internal network from the monitor service
    # (same protection the HTTP checker already applies to its targets).
    target = check_target(url)
    if target.verdict is UrlVerdict.UNRESOLVED:
        logger.warning(
            "Webhook target rejected (could not be resolved): %s -> %s",
            check.name,
            _log_host(url),
        )
        return (
            False,
            "Webhook target could not be resolved (DNS error or timeout), rejected by the SSRF guard",
        )
    if target.verdict is not UrlVerdict.ALLOWED:
        logger.warning(
            "Webhook target rejected (private/reserved): %s -> %s", check.name, _log_host(url)
        )
        return False, "Webhook target is private/reserved (not allowed)"

    payload = {
        "alert_rule": rule.name,
        **msg,
    }

    try:
        # pinned_client connects to an address check_target checked, not to whatever a
        # second lookup answers. check_target has read the URL with httpx already; the
        # client sits inside the try because building it can fail on an unusable proxy
        # setting from the environment (HTTPS_PROXY=ftp://..., NO_PROXY=host:abc).
        with pinned_client(url, target) as client:
            resp = client.post(url, json=payload, timeout=10, follow_redirects=False)
        if resp.status_code < 300:
            logger.info("Webhook sent: %s -> %s", check.name, _log_host(url))
            return True, None
        return False, f"HTTP {resp.status_code}"
    except Exception as exc:
        logger.error("Webhook failed: %s -> %s: %s", check.name, _log_host(url), exc)
        return False, _webhook_failure(exc)


def _email_failure(exc: Exception) -> str:
    """The alert-log reason for a failed send: a fixed text per kind of error. The
    exception text (mail server replies, host names) goes to the service log only."""
    # Every smtplib error and ssl.SSLError is an OSError as well, so the order matters.
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return f"SMTP authentication failed ({exc.smtp_code})"
    if isinstance(
        exc,
        (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError),
    ):
        return "SMTP server refused the message"
    # SMTPNotSupportedError means "no STARTTLS" only from starttls() (StartTlsNotSupported);
    # login() and the send raise it for a missing AUTH or SMTPUTF8 extension. An unloadable
    # SMTP_CA_FILE (missing, unreadable) is a TLS setup failure, not a connection one.
    if isinstance(exc, (ssl.SSLError, smtp.StartTlsNotSupported, smtp.CaFileError)):
        return "SMTP TLS failed"
    if isinstance(exc, TimeoutError):
        return "SMTP connection timed out"
    if isinstance(exc, smtplib.SMTPException):
        return f"SMTP error ({type(exc).__name__})"
    if isinstance(exc, OSError):
        return "SMTP connection failed"
    return f"SMTP error ({type(exc).__name__})"


_MONITOR_PREFIX = "[AdminHelper Monitor] "
_IMAGE_SUBTYPE = {"image/png": "png", "image/jpeg": "jpeg"}


def _mime(template: mail_template.Template | None, msg: dict) -> MIMEMultipart:
    """The mail body with its subject. Without a template plain text and the subject as
    before (R-1533); with one the panel's prefix takes the place of the monitor prefix and
    the parts are built as in the hub (apps/server/.../notifications/sender.py::_mime)."""
    if template is None:
        message = MIMEMultipart("alternative")
        message["Subject"] = msg["subject"]
        message.attach(MIMEText(msg["text"], "plain"))
        return message
    mail = mail_template.compose(
        template,
        title=msg["subject"].removeprefix(_MONITOR_PREFIX),
        body=msg["text"],
        severity="ok" if msg.get("is_recovery") else str(msg.get("severity") or ""),
        category="monitoring",
        time=mail_template.format_time(datetime.now(UTC)),
        source="AdminHelper Monitor",
    )
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(mail.text, "plain"))
    message = alternative
    if mail.html is not None:
        alternative.attach(MIMEText(mail.html, "html"))
        if mail.logo is not None:
            message = MIMEMultipart("related")
            message.attach(alternative)
            image = MIMEImage(mail.logo, _subtype=_IMAGE_SUBTYPE.get(mail.logo_type or "", "png"))
            image.add_header("Content-ID", f"<{mail_template.LOGO_CID}>")
            image.add_header("Content-Disposition", "inline")
            message.attach(image)
    message["Subject"] = mail.subject.translate(_SUBJECT_TO_SPACE)
    return message


def _send_email(
    config: dict,
    rule: MonitorAlertRule,
    check: MonitorCheck,
    msg: dict,
) -> tuple[bool, str | None]:
    """Sends the alert via email."""
    recipients = config.get("recipients") or config.get("to") or []
    if isinstance(recipients, str):
        recipients = [r.strip() for r in recipients.split(",") if r.strip()]
    if not recipients:
        return False, "No recipients configured"

    # The hub's relay in effect (panel before .env, R-1531); until the hub ever answered,
    # the .env of this service.
    central = notify_config.get()
    if central is not None:
        relay = central.relay
        hub_host, hub_port, hub_user, hub_pass, hub_from = (
            relay.host,
            relay.port,
            relay.user,
            relay.password,
            relay.sender,
        )
    else:
        hub_host, hub_port, hub_user, hub_pass, hub_from = (
            SMTP_HOST,
            SMTP_PORT,
            SMTP_USER,
            SMTP_PASSWORD,
            SMTP_FROM,
        )
    rule_host = str(config.get("smtp_host") or "").strip()
    # The central user/password belong to the central relay; a rule naming another host
    # logs in with its own credentials only, so the central password never reaches that host.
    env_relay = not rule_host or rule_host.lower() == hub_host.strip().lower()
    smtp_host = rule_host or hub_host
    smtp_port = int(config.get("smtp_port") or hub_port)
    smtp_user = config.get("smtp_user") or (hub_user if env_relay else "")
    smtp_pass = config.get("smtp_password") or (hub_pass if env_relay else "")

    if not smtp_host:
        return False, "SMTP not configured (SMTP_HOST missing)"

    template = central.template if central is not None else None
    message = _mime(template, msg)
    sender = config.get("from", hub_from)
    if template is not None and template.from_name and "from" not in config:
        # A rule's own "from" is taken as written; the panel's name dresses the central one.
        sender = formataddr((template.from_name.translate(_SUBJECT_TO_SPACE).strip(), sender))
    message["From"] = sender
    message["To"] = ", ".join(recipients)

    try:
        # Port 465 = implicit TLS, every other port STARTTLS, both with a verifying context, so
        # a MITM cannot strip TLS and harvest the login credentials (3.24). SMTP_CA_FILE adds a
        # relay's private CA (any relay, a rule's own included); checks stay on.
        smtp.send(
            message,
            host=smtp_host,
            port=smtp_port,
            user=smtp_user,
            password=smtp_pass,
            ca_file=SMTP_CA_FILE,
        )
        logger.info("E-Mail gesendet: %s -> %s", check.name, recipients)
        return True, None
    except Exception as exc:
        # The stored message is a fixed text; the log keeps the raw one (for an unloadable
        # SMTP_CA_FILE it names the setting and the path).
        logger.error("Email failed: %s: %s", check.name, exc)
        return False, _email_failure(exc)
