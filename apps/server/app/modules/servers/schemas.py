# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.bounds import RequestModel
from app.modules.connections.schemas import ConnectionOut
from app.modules.frp.schemas import FrpTunnelOut, _reject_toml_breakers, _validate_tags

# The platform a server runs (R-1594); None: not chosen.
Platform = Literal["linux", "windows", "freebsd", "opnsense", "other"]


def _validate_server_name(v: str | None) -> str | None:
    """The server name is a path component in the bulk-ZIP
    (`clients/{name}/frpc.toml`; frpc and the visitor know the server by its ID) —
    reject TOML breakers and path separators/traversal at the boundary, same
    invariant as frp/schemas.py."""
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("darf nicht leer sein")
    if len(v) > 100:
        raise ValueError("darf höchstens 100 Zeichen lang sein")
    _reject_toml_breakers(v)
    if "/" in v or v in {".", ".."}:
        raise ValueError("darf keine Pfad-Zeichen (/, '.', '..') enthalten")
    return v


# Windows device names (Microsoft Learn, "Naming Files, Paths, and Namespaces"): reserved
# in every directory, case-insensitive, with any extension too ("NUL.txt" is NUL), and
# Windows counts the superscripts 1-3 as digits of COM#/LPT#. CONIN$ and CONOUT$ are not
# on that page; Python's ntpath.isreserved lists them, so they are refused too (R-1176).
_WINDOWS_DEVICE_NAMES = frozenset(
    ["con", "prn", "aux", "nul", "conin$", "conout$"]
    + [f"{dev}{d}" for dev in ("com", "lpt") for d in "123456789\u00b9\u00b2\u00b3"]
)


def reject_windows_unsafe_server_name(v: str) -> None:
    """A new or renamed server name must also be a folder name on Windows: the bulk-ZIP
    puts it into clients/<name>/frpc.toml. Not in the schema, because names stored before
    stay valid and an edit that sends one back unchanged must pass (R-1056)."""
    if ":" in v:
        raise ValueError("must not contain ':'")
    if v.split(".", 1)[0].rstrip(" ").lower() in _WINDOWS_DEVICE_NAMES:
        raise ValueError(
            "must not be a reserved Windows device name (CON, PRN, AUX, NUL, CONIN$, CONOUT$, COM1-9, LPT1-9)"
        )


def stored_hostname(name: str, hostname: str | None) -> str | None:
    """The hostname to store: None when the address follows the name (R-1210) — none given,
    blank, or the name itself (case and outer whitespace aside, as an older client sends the
    address it was shown); else the address without outer whitespace."""
    if hostname is None or not hostname.strip():
        return None
    hostname = hostname.strip()
    return None if hostname.lower() == name.strip().lower() else hostname


# R-1991. An update checks it in the router, only on a changed value: a note stored
# before the bound stays savable.
ServerNotes = Annotated[str, Field(max_length=10_000)]


class ServerCreate(RequestModel):
    name: str
    # None or blank: the address follows the name.
    hostname: str | None = None
    os_type: Platform | None = None
    tags: list[str] = []
    notes: ServerNotes | None = ""

    _clean_name = field_validator("name")(_validate_server_name)
    _clean_tags = field_validator("tags", mode="before")(_validate_tags)


class ServerUpdate(RequestModel):
    name: str | None = None
    hostname: str | None = None
    os_type: Platform | None = None
    tags: list[str] | None = None
    notes: str | None = None

    _clean_name = field_validator("name")(_validate_server_name)
    _clean_tags = field_validator("tags", mode="before")(_validate_tags)


class ServerSummary(BaseModel):
    """One server as GET /api/servers/summary lists it."""

    id: str
    name: str
    hostname: str


class ServerOut(BaseModel):
    id: str
    name: str
    # The address the server is reached at: the own hostname, else the name.
    hostname: str
    # True when an own hostname is stored, False when the address follows the name.
    customHostname: bool
    osType: Platform | None
    tags: list[str]
    notes: str
    createdAt: str | None
    connections: list[ConnectionOut]
    frpTunnels: list[FrpTunnelOut]


class FrpKeyRotateOut(BaseModel):
    """The server's frps proxy key generation after POST /api/servers/{id}/frp-key/rotate."""

    generation: int
    # False when the frps policy could not be written: frps keeps the old generation until
    # the periodic sync (SYNC_INTERVAL) writes it; the rotation itself stands (R-1437).
    policySynced: bool


class InternalServerOut(BaseModel):
    """One server as the monitoring service's tag-sync reads it."""

    id: str
    hostname: str
    name: str
    tags: list[str]
