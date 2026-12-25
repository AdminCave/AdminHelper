# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Outbox drain: deliver pending external notifications (e-mail, ntfy, Telegram,
webhook) out of the request path.

Run periodically by an APScheduler system job (mirrors the audit-retention job).
Each entry is retried with linear backoff up to NOTIFICATION_MAX_ATTEMPTS, then
marked failed; a target the SSRF guard blocks fails at once. Without
TELEGRAM_BOT_TOKEN, Telegram entries are left waiting.

Delivery is at-least-once: each entry commits individually and the due query
takes no row lock. That is safe under the single-worker + max_instances=1
scheduler (no overlapping drains); a process crash between a successful SMTP send
and the commit can re-send that one e-mail on the next drain. A move to multiple
workers would need SELECT ... FOR UPDATE SKIP LOCKED here.
"""

import logging
import smtplib
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import NOTIFICATION_MAX_ATTEMPTS
from app.modules.notifications import mail_template
from app.modules.notifications.channel_config import Channels, using
from app.modules.notifications.models import Notification, NotificationOutbox
from app.modules.notifications.sender import (
    BlockedTarget,
    DeliveryFailed,
    SendTimeout,
    send_email,
    send_ntfy,
    send_telegram,
    send_webhook,
)

logger = logging.getLogger("adminhelper.notifications")

# Linear backoff between attempts: attempt N waits N * this many minutes.
_BACKOFF_MINUTES = 5
# A send that took this many seconds holds its target back like a timeout: a target
# that answers just inside the deadline would otherwise cost a deadline per entry.
_SLOW_SEND = 10


def drain_outbox(
    db: Session, *, batch_size: int = 50, now: datetime | None = None
) -> tuple[int, int]:
    """Deliver due outbox entries. Returns (sent, permanently_failed). Entries waiting
    for the digest (status digest) stay; digest.send_digests sends them."""
    with using(db) as settings, mail_template.using(db):
        return _drain(db, settings, batch_size, now)


def _drain(
    db: Session, settings: Channels, batch_size: int, now: datetime | None
) -> tuple[int, int]:
    now = now or datetime.now(UTC)
    channels = ["email", "ntfy", "webhook"]
    if settings.telegram_token:
        channels.append("telegram")

    sent = 0
    failed = 0
    # The drain sends one at a time: a target that let one entry run out of time (or answered
    # only after _SLOW_SEND) would hold up everyone's alerts for a timeout per entry; the SMTP
    # relay is one target for every e-mail. The further entries of that
    # target, and the further HTTP entries of its person (who may vary the URL), wait
    # for the next run without an attempt. They take no place of the batch: the drain
    # reads on past them, so they cannot keep the entries of others out of it.
    stalled_targets: set[tuple[str, str]] = set()
    stalled_users: set[int] = set()
    attempted = 0
    last_id = 0
    while attempted < batch_size:
        page = (
            db.query(NotificationOutbox)
            .filter(
                NotificationOutbox.status == "pending",
                NotificationOutbox.channel.in_(channels),
                or_(
                    NotificationOutbox.next_attempt_at.is_(None),
                    NotificationOutbox.next_attempt_at <= now,
                ),
                NotificationOutbox.id > last_id,
            )
            .order_by(NotificationOutbox.id.asc())
            .limit(batch_size)
            .all()
        )
        if not page:
            break
        last_id = page[-1].id
        # Load the page's notifications in one query instead of one SELECT per outbox entry — a
        # full batch of 50 would otherwise be 50 round-trips per drain (every minute) (5.31).
        notif_ids = {e.notification_id for e in page}
        notifs = {
            n.id: n for n in db.query(Notification).filter(Notification.id.in_(notif_ids)).all()
        }
        for entry in page:
            if _target(entry) in stalled_targets or (
                entry.channel != "email" and entry.user_id in stalled_users
            ):
                continue
            if attempted == batch_size:
                break
            attempted += 1
            started = time.monotonic()
            outcome, timed_out = _deliver(entry, notifs.get(entry.notification_id), now)
            slow = time.monotonic() - started >= _SLOW_SEND
            db.commit()
            sent += outcome == "sent"
            failed += outcome == "failed"
            if timed_out or slow:
                stalled_targets.add(_target(entry))
                if entry.channel != "email":
                    stalled_users.add(entry.user_id)

    return sent, failed


# last_error of an entry whose target no longer opens (SECRET_KEY changed, R-1995).
LOST_TARGET = "target sealed under an earlier SECRET_KEY, discarded"


def _target(entry: NotificationOutbox) -> tuple[str, str]:
    """Who answers the send: every Telegram entry goes to the one Bot API, every e-mail
    to the one SMTP relay."""
    return (entry.channel, "" if entry.channel in ("telegram", "email") else entry.address)


def _deliver(
    entry: NotificationOutbox, notif: Notification | None, now: datetime
) -> tuple[str, bool]:
    """One attempt at the entry: "sent", "failed" (for good) or "retry", and whether
    the target ran out of time."""
    if entry.title is not None:
        # The text of the ping for this channel (incidents._queue): the bell
        # row may have moved on to a later ping, a bundle's row name more servers.
        subject, body = entry.title, entry.body or entry.title
    else:
        subject = notif.title if notif else "AdminHelper"
        body = (notif.body or notif.title) if notif else ""

    level = entry.severity or (notif.severity if notif else "info")
    category = notif.category if notif else ""

    entry.attempts += 1
    address = entry.address
    if address is None:
        entry.status = "failed"
        entry.last_error = LOST_TARGET
        return "failed", False
    try:
        if entry.channel == "email":
            send_email(
                address,
                subject,
                body,
                severity=level,
                category=category,
                when=entry.created_at,
            )
        elif entry.channel == "ntfy":
            send_ntfy(address, subject, body, level)
        elif entry.channel == "telegram":
            send_telegram(address, subject, body)
        else:
            send_webhook(address, subject, body, level, category)
    except Exception as exc:
        entry.last_error = _error_text(entry.channel, exc)[:500]
        if isinstance(exc, BlockedTarget) or entry.attempts >= NOTIFICATION_MAX_ATTEMPTS:
            entry.status = "failed"
            logger.warning(
                "Notification-Versand endgültig fehlgeschlagen (id=%s, %s)",
                entry.id,
                entry.last_error,
            )
            return "failed", _stalls(entry.channel, exc)
        entry.next_attempt_at = now + timedelta(minutes=_BACKOFF_MINUTES * entry.attempts)
        return "retry", _stalls(entry.channel, exc)
    entry.status = "sent"
    entry.sent_at = now
    entry.last_error = None
    return "sent", False


def _stalls(channel: str, exc: Exception) -> bool:
    """Whether the failure says the target hangs or is down, not that it refused this
    one entry. SMTP errors are OSErrors too: those the relay sent as an answer (a
    refused recipient) say nothing about the next e-mail."""
    if isinstance(exc, SendTimeout):
        return True
    if channel != "email":
        return False
    if isinstance(exc, smtplib.SMTPServerDisconnected | smtplib.SMTPConnectError):
        return True
    return isinstance(exc, OSError) and not isinstance(exc, smtplib.SMTPException)


def _error_text(channel: str, exc: Exception) -> str:
    """last_error of an attempt. The HTTP senders' own errors are written to name no
    secret; anything else from them gets its type only, as its text may hold the URL
    (with ?auth=) or the bot token. E-mail keeps the text it always had."""
    if channel == "email" or isinstance(exc, DeliveryFailed):
        return str(exc)
    return f"{channel}: {type(exc).__name__}"
