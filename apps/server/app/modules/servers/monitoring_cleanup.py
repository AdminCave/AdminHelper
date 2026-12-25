# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Repeats the monitoring cleanup of deleted servers.

DELETE /api/servers/{id} asks the monitoring service once to drop what it holds for the
server. While that service is down the request is lost, so the scheduler asks again for
every deletion the audit log of the last days names, until the service has agreed once.
"""

import datetime
import logging

import httpx
from sqlalchemy import exists
from sqlalchemy.orm import Session

from app.core.monitoring_client import request as monitoring_request
from app.modules.audit.models import AuditLog
from app.modules.servers.models import Server

logger = logging.getLogger("adminhelper.servers")

LOOKBACK = datetime.timedelta(days=7)

# Agreed to since this process started. A restart asks once more for the servers of the
# lookback, which costs the monitoring service an empty delete each.
_done: set[str] = set()


def repeat_cleanups(db: Session, now: datetime.datetime | None = None) -> int:
    """Asks for each server deleted within LOOKBACK that still is gone; returns how many
    cleanups the monitoring service agreed to in this run."""
    since = (now or datetime.datetime.now(datetime.UTC)) - LOOKBACK
    deleted = {
        server_id
        for (server_id,) in db.query(AuditLog.object_id)
        .filter(
            AuditLog.action == "server.deleted",
            AuditLog.timestamp >= since,
            AuditLog.object_id.isnot(None),
            ~exists().where(Server.id == AuditLog.object_id),
        )
        .distinct()
    }
    # No transaction is held open over the requests.
    db.commit()
    _done.intersection_update(deleted)
    agreed = 0
    for server_id in sorted(deleted - _done):
        try:
            resp = monitoring_request("DELETE", f"/servers/{server_id}/cleanup", timeout=5)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # The next one would not reach the service either: the next run goes on.
            logger.warning("monitoring cleanup of deleted servers: %s", type(exc).__name__)
            break
        except httpx.HTTPError as exc:
            logger.warning("monitoring cleanup of server %s: %s", server_id, type(exc).__name__)
            continue
        if resp.status_code >= 300:
            logger.warning("monitoring cleanup of server %s: HTTP %d", server_id, resp.status_code)
            continue
        _done.add(server_id)
        agreed += 1
    return agreed
