# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from typing import Literal

from pydantic import BaseModel


class ProvisionTokenCreatedOut(BaseModel):
    """A new provision token; token is the raw value, handed out only here."""

    token: str
    expiresAt: str | None
    serverId: str
    serverName: str


class ProvisionTokenOut(BaseModel):
    """A provision token as ProvisionToken.to_dict hands it out."""

    id: str
    serverId: str
    expiresAt: str | None
    usedAt: str | None
    isValid: bool
    createdAt: str | None


class FrpBundleOut(BaseModel):
    config: str
    pkiBundle: str


class ActivateEnrollmentOut(BaseModel):
    token: str
    subjectId: str
    scope: str
    enrollPort: int


class ActivateOut(BaseModel):
    serverName: str
    apiKey: str
    monitorApiKey: str | None
    monitorUrl: str | None
    frp: FrpBundleOut | None
    enrollment: ActivateEnrollmentOut


# --- Platform catalog (GET /api/provisioning/platforms) ---------------------
# Commands are a fixed head plus named arguments; the desktop inserts the values and
# quotes them per shell, so no value ever travels inside server-built text (R-1595).


class ProvisionCommandArgOut(BaseModel):
    flag: str
    value: Literal["serverUrl", "serverId", "caFp", "token", "tokenStdin", "flag", "insecure"]
    optional: bool
    mode: Literal["interactive", "automation"] | None


class ProvisionCommandOut(BaseModel):
    action: Literal["install", "update", "reregister", "remove"]
    shell: Literal["bash", "sh", "powershell"]
    base: str
    args: list[ProvisionCommandArgOut]


class ProvisionPortOut(BaseModel):
    port: int
    purpose: Literal["api", "enroll", "repo", "tunnel"]
    tunnelOnly: bool


class ProvisionPrerequisitesOut(BaseModel):
    systems: list[str]
    ports: list[ProvisionPortOut]


class ProvisionDocOut(BaseModel):
    de: str
    en: str


class ProvisionPlatformOut(BaseModel):
    id: Literal["linux", "windows", "freebsd", "opnsense"]
    available: bool
    reason: Literal["noRepo", "notYet"] | None
    versions: list[str]
    arch: list[str]
    abis: list[str]
    prerequisites: ProvisionPrerequisitesOut
    commands: list[ProvisionCommandOut]
    doc: ProvisionDocOut


class ProvisionPlatformsOut(BaseModel):
    platforms: list[ProvisionPlatformOut]


# --- Provisioning progress (GET /api/servers/{id}/provision/progress) -------


class ProgressTokenOut(BaseModel):
    createdAt: str | None
    usedAt: str | None
    expiresAt: str | None


class ProgressCertificateOut(BaseModel):
    issuedAt: str | None


class ProgressHostFactsOut(BaseModel):
    os: str | None
    platform: str | None
    platformVersion: str | None


class ProgressReportOut(BaseModel):
    lastReportAt: str | None
    hostFacts: ProgressHostFactsOut | None


class ProgressTunnelOut(BaseModel):
    configured: bool
    connected: bool | None


class ProvisionProgressOut(BaseModel):
    token: ProgressTokenOut | None
    certificate: ProgressCertificateOut | None
    report: ProgressReportOut | None
    monitoringReachable: bool
    tunnel: ProgressTunnelOut
    reportedPlatform: Literal["linux", "windows", "freebsd", "opnsense", "other"] | None
    platformMismatch: bool
