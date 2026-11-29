# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import Literal

from pydantic import BaseModel

from app.core.bounds import RequestModel
from app.core.time import UtcDatetime
from app.modules.hooks.scheduler import INTERVAL_MAP

VALID_EVENTS = [
    "connection.created",
    "connection.updated",
    "connection.deleted",
    "connections.imported",
    "user.created",
    "user.deleted",
    "user.promoted",
    "server.created",
    "server.updated",
    "server.deleted",
    "server.startup",
    "frp.config.created",
    "frp.config.updated",
    "frp.config.deleted",
    "frp.tunnel.created",
    "frp.tunnel.updated",
    "frp.tunnel.deleted",
    "playbook.created",
    "playbook.updated",
    "playbook.deleted",
    "alert.triggered",
]

VALID_INTERVALS = list(INTERVAL_MAP)


class HookCreate(RequestModel):
    name: str
    description: str | None = None
    hook_type: Literal["webhook", "event", "schedule"]
    script: str
    event_triggers: list[str] | None = None
    schedule_interval: str | None = None


class HookUpdate(RequestModel):
    name: str | None = None
    description: str | None = None
    script: str | None = None
    enabled: bool | None = None
    event_triggers: list[str] | None = None
    schedule_interval: str | None = None


class HookResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    hook_type: str
    enabled: bool
    created_at: UtcDatetime | None = None
    event_triggers: list[str] | None = None
    schedule_interval: str | None = None
    last_run: UtcDatetime | None = None
    next_run: UtcDatetime | None = None


class HookDetailResponse(HookResponse):
    script: str


class HookCreatedResponse(HookDetailResponse):
    token: str | None = None  # Nur bei Webhook-Typ beim Erstellen / Token-Rotation
    # The gateway's enrollment plane takes triggers without a client certificate (R-1687);
    # set together with the token.
    trigger_port: int | None = None


class HookTokenOut(BaseModel):
    token: str
    trigger_port: int
