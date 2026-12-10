# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The e-mail digest (R-1081): one mail per person with the info, warning and ok e-mails
that waited for it (outbox status digest, set by incidents._queue).

A person's digest is due at the first digest time (quiet.next_digest_at, 08:00 in their
zone, daily or on Mondays) after their oldest waiting entry and after their last digest,
so one window sends once. With the digest turned off, what still waits goes at the next
run. A failed send counts an attempt on every entry and tries again after the linear
backoff of the outbox drain (R-1698), up to NOTIFICATION_MAX_ATTEMPTS, then the entries
fail like a drained one.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import NOTIFICATION_MAX_ATTEMPTS
from app.modules.notifications import mail_template
from app.modules.notifications.channel_config import using
from app.modules.notifications.models import NotificationOutbox, NotificationSettings
from app.modules.notifications.outbox import _BACKOFF_MINUTES, LOST_TARGET
from app.modules.notifications.quiet import next_digest_at, zone
from app.modules.notifications.sender import send_email

logger = logging.getLogger("adminhelper.notifications")

# Lines of one digest mail; what waited beyond them is counted in a closing line and
# sent all the same: the bell lists every entry.
DIGEST_MAX_LINES = 200


# The digest's {{severity}}: the gravest of its entries.
_RANK = {"info": 0, "warning": 1, "critical": 2}


def send_digests(db: Session, now: datetime) -> tuple[int, int]:
    """Send the due digests. Returns (mails sent, entries failed for good)."""
    with using(db), mail_template.using(db):
        return _send_due(db, now)


def _send_due(db: Session, now: datetime) -> tuple[int, int]:
    waiting = (
        db.query(
            NotificationOutbox.user_id,
            func.min(NotificationOutbox.created_at),
            func.max(NotificationOutbox.next_attempt_at),
        )
        .filter(NotificationOutbox.status == "digest")
        .group_by(NotificationOutbox.user_id)
        .all()
    )
    sent = failed = 0
    for user_id, oldest, retry_at in waiting:
        if retry_at is not None and retry_at > now:
            continue
        settings = db.get(NotificationSettings, user_id)
        if not _due(settings, oldest, now):
            continue
        entries = (
            db.query(NotificationOutbox)
            .filter(NotificationOutbox.user_id == user_id, NotificationOutbox.status == "digest")
            .order_by(NotificationOutbox.created_at.asc(), NotificationOutbox.id.asc())
            .all()
        )
        delivered, gone = _send(settings, entries, now)
        db.commit()
        sent += delivered
        failed += gone
    return sent, failed


def _due(settings: NotificationSettings | None, oldest: datetime, now: datetime) -> bool:
    if settings is None or settings.digest == "off":
        return True
    after = oldest
    if settings.digest_last_at is not None and settings.digest_last_at > after:
        after = settings.digest_last_at
    return next_digest_at(settings, after) <= now


def _send(
    settings: NotificationSettings | None, entries: list[NotificationOutbox], now: datetime
) -> tuple[bool, int]:
    """One attempt at a person's digest: whether it went, and how many entries failed
    for good. An entry whose address no longer opens is discarded first."""
    lost = [e for e in entries if e.address is None]
    for e in lost:
        e.status = "failed"
        e.last_error = LOST_TARGET
    entries = [e for e in entries if e.address is not None]
    if not entries:
        return False, len(lost)
    tz = zone(settings)
    lines = [
        f"{e.created_at.astimezone(tz):%Y-%m-%d %H:%M} [{e.severity or 'info'}] {e.title or ''}"
        for e in entries[:DIGEST_MAX_LINES]
    ]
    if len(entries) > DIGEST_MAX_LINES:
        lines.append(f"... and {len(entries) - DIGEST_MAX_LINES} more")
    noun = "notification" if len(entries) == 1 else "notifications"
    subject = f"AdminHelper digest: {len(entries)} {noun}"
    try:
        # The newest entry carries the address the person had last.
        send_email(
            entries[-1].address,
            subject,
            "\n".join(lines),
            severity=max((e.severity or "info" for e in entries), key=lambda s: _RANK.get(s, 0)),
            category="digest",
            when=now,
        )
    except Exception as exc:
        gone = 0
        for e in entries:
            e.attempts += 1
            e.last_error = str(exc)[:500]
            if e.attempts >= NOTIFICATION_MAX_ATTEMPTS:
                e.status = "failed"
                gone += 1
            else:
                e.next_attempt_at = now + timedelta(minutes=_BACKOFF_MINUTES * e.attempts)
        logger.warning("Notification digest failed (user=%s, %s)", entries[0].user_id, exc)
        return False, gone + len(lost)
    for e in entries:
        e.attempts += 1
        e.status = "sent"
        e.sent_at = now
        e.last_error = None
    if settings is not None:
        settings.digest_last_at = now
    return True, len(lost)
