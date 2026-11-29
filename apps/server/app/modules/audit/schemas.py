# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later


from pydantic import BaseModel


class AuditLogOut(BaseModel):
    """One audit entry, as AuditLog.to_dict writes it."""

    id: int
    timestamp: str | None
    actorType: str
    actorId: str | None
    actorLabel: str | None
    action: str
    objectType: str | None
    objectId: str | None
    objectLabel: str | None
    sourceIp: str | None
    status: str
    detail: str | None
