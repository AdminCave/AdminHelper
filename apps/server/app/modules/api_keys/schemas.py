# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import Literal

from pydantic import BaseModel, Field

from app.core.bounds import RequestModel
from app.core.time import UtcDatetime


class ApiKeyCreate(RequestModel):
    name: str = Field(min_length=1, max_length=100)
    permission: Literal["read", "read_write"]


class ApiKeyResponse(BaseModel):
    id: int
    name: str
    permission: str
    created_at: UtcDatetime | None = None

    model_config = {"from_attributes": True}


class ApiKeyCreatedResponse(ApiKeyResponse):
    key: str  # Returned only on creation
