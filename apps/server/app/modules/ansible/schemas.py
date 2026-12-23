# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import re

from pydantic import BaseModel, Field, field_validator

from app.core.bounds import RequestModel
from app.modules.frp.schemas import _validate_tags


class PlaybookCreate(RequestModel):
    name: str = Field(max_length=255)
    filename: str
    description: str | None = Field("", max_length=2000)
    tags: list[str] = []
    content: str = Field(max_length=1_000_000)

    _clean_tags = field_validator("tags", mode="before")(_validate_tags)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, v: str) -> str:
        v = v.strip()
        if not re.match(r"^[\w\-. ]+\.(yml|yaml)$", v):
            raise ValueError(
                "Dateiname muss auf .yml oder .yaml enden und darf keine Pfad-Separatoren enthalten"
            )
        return v


class PlaybookUpdate(RequestModel):
    name: str | None = Field(None, max_length=255)
    filename: str | None = None
    description: str | None = Field(None, max_length=2000)
    tags: list[str] | None = None
    content: str | None = Field(None, max_length=1_000_000)

    _clean_tags = field_validator("tags", mode="before")(_validate_tags)

    @field_validator("name")
    @classmethod
    def _name_not_null(cls, v: str | None) -> str:
        # Only an explicit null reaches here (defaults are not validated): the column is NOT NULL.
        if v is None:
            raise ValueError("name must not be null")
        return v

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not re.match(r"^[\w\-. ]+\.(yml|yaml)$", v):
            raise ValueError(
                "Dateiname muss auf .yml oder .yaml enden und darf keine Pfad-Separatoren enthalten"
            )
        return v


class PlaybookOut(BaseModel):
    """A playbook as Playbook.to_dict hands it out."""

    id: str
    name: str
    filename: str
    description: str
    tags: list[str]
    createdAt: str | None
    updatedAt: str | None


class PlaybookContentOut(BaseModel):
    content: str
