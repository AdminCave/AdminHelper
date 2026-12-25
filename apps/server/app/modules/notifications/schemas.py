# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

import base64
import binascii
import re
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

from app.core.bounds import BigIntPk, RequestModel

Severity = Literal["info", "warning", "critical"]
Channel = Literal["desktop", "email", "ntfy", "telegram", "webhook"]
MatrixRow = Literal["critical", "warning", "info", "ok"]
ScopeType = Literal["all", "tag", "server"]
IncidentState = Literal["open", "acked", "resolved"]
# The channels an escalation can take (R-1081): not the desktop, which is the one that
# already showed the incident.
EscalationChannel = Literal["email", "ntfy", "telegram", "webhook"]
Digest = Literal["off", "daily", "weekly"]
# HH:MM, ASCII digits only: pydantic's pattern engine matches \d against any Unicode digit.
ClockTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
TIMEZONE_MAX = 64
# The zone names on disk, read once: available_timezones() walks the tz database.
_ZONES = cache(available_timezones)

# The longest mute a person can set (spec: until <= now + 7 d).
MUTE_MAX = timedelta(days=7)

# Loose e-mail shape check at the boundary — deliberately not pulling in the
# email-validator dependency for a single optional field; the SMTP server is the
# real authority on deliverability. The domain labels exclude the dot, so no two
# repetitions can take the same characters: the match stays linear in the input. The
# local part and the domain labels exclude the characters that split or quote a header
# address list, so the value stays one recipient.
_EMAIL_PATTERN = r'^[^@\s,:;<>"()\[\]\\]+@[^@\s.,:;<>"()\[\]\\]+(?:\.[^@\s.,:;<>"()\[\]\\]+)+$'
# RFC 5321: a path holds at most 256 octets, the address without its brackets 254.
EMAIL_MAX = 254
# A Telegram chat: its numeric id (groups negative) or the @name of a public channel;
# "" clears it like null.
_TELEGRAM_CHAT = r"^(-?[0-9]{1,20}|@[A-Za-z0-9_]{5,32})?$"
TELEGRAM_CHAT_MAX = 33

URL_MAX = 2048
MUTED_CATEGORIES_MAX = 32
CATEGORY_MAX = 64
# resolve_recipients walks every enabled rule for every event: the count bounds that walk.
SUBSCRIPTIONS_MAX = 50
SUBSCRIPTION_CATEGORIES_MAX = 32


def _check_target_url(v: str | None) -> str | None:
    """The form of an ntfy or webhook URL: http(s) with a host, no credentials in the
    userinfo (ntfy takes its token as ?auth=). Where it points is checked on every send
    (ah_common.ssrf), not here: DNS may change in between."""
    if v is None or v == "":
        return None
    if len(v) > URL_MAX:
        raise ValueError(f"URL may be at most {URL_MAX} characters")
    try:
        parts = urlsplit(v)
        host = parts.hostname
    except ValueError:
        raise ValueError("Invalid URL") from None
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("URL must be http:// or https:// with a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL must not carry credentials before the host")
    return v


class IncidentRule(RequestModel):
    """What one alert rule of the monitoring service did with the event."""

    name: str = Field(min_length=1, max_length=200)
    channel: str = Field(min_length=1, max_length=64)
    ok: bool


IncidentKey = Annotated[str, Field(min_length=1, max_length=200)]
# The body is stored and mailed; a monitoring alert fits in a fraction of this. A longer
# one is cut, not refused: the monitoring service sends it with the check name, which has
# no bound, and a 422 would drop the event from the bell.
EVENT_BODY_MAX = 8192


class IncomingEvent(RequestModel):
    """Event pushed to the hub by an event source (monitoring via
    /api/internal/events, or the in-process bus calling ingest_event directly)."""

    event_type: str = Field(min_length=1, max_length=128)
    severity: Severity
    category: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=512)
    body: str | None = None
    source_type: str | None = Field(default=None, max_length=64)
    source_id: str | None = Field(default=None, max_length=256)
    # A bundled monitoring alert (several agents at once) names its servers
    # here instead of in source_id; the hub routes it per user, to the servers
    # each one may see (service.resolve_recipients).
    source_ids: list[Annotated[str, Field(min_length=1, max_length=256)]] | None = Field(
        default=None, min_length=1, max_length=500
    )
    # Monitoring transitions only: the status the check moved TO. severity is
    # the worse of old/new (so recoveries reach warning subscribers) — this
    # field lets the ingest tell an actual alert from a recovery.
    new_status: str | None = Field(default=None, max_length=32)
    # The incident the event belongs to (monitoring: check:<check_id>): events of one
    # key fold into one incident of the bell (incidents.py). Without one, a warning or
    # critical event is an incident of its own.
    incident_key: IncidentKey | None = None
    # A bundle's keys, one per entry of source_ids and in the same order.
    incident_keys: list[IncidentKey] | None = Field(default=None, min_length=1, max_length=500)
    # The alert rules of the check and whether each one sent (shown on the incident).
    rules: list[IncidentRule] | None = Field(default=None, max_length=50)

    @field_validator("body")
    @classmethod
    def _cut_body(cls, v: str | None) -> str | None:
        if v is not None and len(v) > EVENT_BODY_MAX:
            return v[: EVENT_BODY_MAX - 1] + "\u2026"
        return v

    @model_validator(mode="after")
    def _check_single_or_bundle(self) -> "IncomingEvent":
        if self.source_id is not None and self.source_ids is not None:
            raise ValueError("source_id and source_ids are mutually exclusive")
        if self.incident_key is not None and self.source_ids is not None:
            raise ValueError("a bundle names its keys in incident_keys, not incident_key")
        if self.incident_keys is not None:
            if self.source_ids is None or len(self.incident_keys) != len(self.source_ids):
                raise ValueError("incident_keys needs source_ids of the same length")
            servers: dict[str, str] = {}
            for key, server in zip(self.incident_keys, self.source_ids):
                if servers.setdefault(key, server) != server:
                    raise ValueError(f"incident key {key!r} names two servers")
        return self


class MarkReadRequest(RequestModel):
    """Mark feed rows as read. ids = None means "all of the caller's unread"."""

    # notification.id is Column(BigInteger): unbounded, an id past BIGINT reached
    # Notification.id.in_() and Postgres rejected the parameter, uncaught.
    ids: list[BigIntPk] | None = None


class IdsRequest(RequestModel):
    """Feed rows (hide, unread) or incidents (ack) of the caller, at most 500 at once."""

    ids: list[BigIntPk] = Field(min_length=1, max_length=500)


class NoteRequest(RequestModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _check_text(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("a note needs text")
        return v


class MuteRequest(RequestModel):
    """Mute until a time: later than now, at most MUTE_MAX ahead. The client works out
    times like "tomorrow 07:00" in its own zone; the server checks only the bounds."""

    until: AwareDatetime

    @field_validator("until")
    @classmethod
    def _check_until(cls, v: datetime) -> datetime:
        now = datetime.now(UTC)
        if v <= now:
            raise ValueError("until must lie in the future")
        if v > now + MUTE_MAX:
            raise ValueError("until may lie at most 7 days ahead")
        return v


class SubscriptionInput(RequestModel):
    """One per-user notification rule as submitted from the settings UI."""

    scope_type: ScopeType = "all"
    scope_ref: str | None = Field(default=None, max_length=256)
    min_severity: Severity = "warning"
    categories: (
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=CATEGORY_MAX)]],
            Field(max_length=SUBSCRIPTION_CATEGORIES_MAX),
        ]
        | None
    ) = None
    enabled: bool = True

    @model_validator(mode="after")
    def _check_scope_ref(self) -> "SubscriptionInput":
        # tag/server target a concrete thing → scope_ref is required; "all" must
        # not carry one (it would silently never match).
        if self.scope_type in ("tag", "server"):
            if not (self.scope_ref and self.scope_ref.strip()):
                raise ValueError(f"scope_ref ist für scope_type '{self.scope_type}' erforderlich")
        elif self.scope_ref is not None:
            raise ValueError("scope_ref ist für scope_type 'all' nicht erlaubt")
        return self


class QuietInput(RequestModel):
    """Quiet hours: from start to end in the person's zone, across midnight when end is
    earlier; critical lets critical pings through."""

    enabled: bool
    start: ClockTime
    end: ClockTime
    critical: bool


class EscalationInput(RequestModel):
    enabled: bool
    # The enum alone carries no maximum, which test_openapi_integer_bounds demands.
    minutes: Annotated[Literal[5, 10, 30], Field(json_schema_extra={"minimum": 5, "maximum": 30})]
    channel: EscalationChannel | None = None

    @model_validator(mode="after")
    def _channel_when_on(self) -> "EscalationInput":
        if self.enabled and self.channel is None:
            raise ValueError("an escalation needs a channel")
        return self


class NotificationPrefsUpdate(RequestModel):
    """Replace-all update of a user's own notification preferences. email /
    telegram_chat_id are set verbatim (None clears them); the settings UI always
    submits the full current state. A field of the channel settings (R-1080) that is
    not sent keeps its stored value, so a caller that sends rules only keeps the
    matrix; sent as null, a URL is cleared."""

    email: str | None = Field(None, max_length=EMAIL_MAX)
    telegram_chat_id: str | None = Field(None, max_length=TELEGRAM_CHAT_MAX, pattern=_TELEGRAM_CHAT)
    subscriptions: Annotated[list[SubscriptionInput], Field(max_length=SUBSCRIPTIONS_MAX)]
    ntfy_url: str | None = None
    webhook_url: str | None = None
    matrix: dict[MatrixRow, list[Channel]] | None = None
    disabled_channels: list[Channel] | None = None
    muted_categories: (
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=CATEGORY_MAX)]],
            Field(max_length=MUTED_CATEGORIES_MAX),
        ]
        | None
    ) = None
    timezone: Annotated[str, Field(max_length=TIMEZONE_MAX)] | None = None
    quiet: QuietInput | None = None
    escalation: EscalationInput | None = None
    digest: Digest | None = None
    sound_critical: bool | None = None

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not re.fullmatch(_EMAIL_PATTERN, v):
            raise ValueError("Ungültige E-Mail-Adresse")
        return v

    @field_validator("ntfy_url", "webhook_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return _check_target_url(v)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if v not in _ZONES():
            raise ValueError("Unknown time zone")
        return v


class NotificationTestRequest(RequestModel):
    """A test message to the stored target of one channel; the desktop tests itself."""

    channel: Literal["email", "ntfy", "telegram", "webhook"]


class NotificationTestOut(BaseModel):
    channel: str


class NotificationOut(BaseModel):
    """A feed row as incidents.feed_rows hands it out. The incident fields are NULL for
    a row without an incident and for one whose incident the reader no longer sees."""

    id: int
    createdAt: str | None
    severity: str
    category: str
    eventType: str
    title: str
    body: str | None
    sourceType: str | None
    sourceId: str | None
    read: bool
    readAt: str | None
    incidentId: int | None
    state: IncidentState | None
    count: int | None
    # The username; NULL: automatic (resolvedBy), not acknowledged, or a deleted user.
    ackedBy: str | None
    resolvedBy: str | None
    notifiedAt: str | None
    muted: bool
    mutedUntil: str | None
    muteSource: Literal["incident", "server"] | None


class IncidentServerOut(BaseModel):
    id: str
    name: str
    # A bundle member's recovery; NULL while it is down, and for a single incident.
    recoveredAt: str | None


class IncidentRuleOut(BaseModel):
    name: str
    channel: str
    ok: bool


class IncidentEntryOut(BaseModel):
    id: int
    at: str
    kind: Literal["triggered", "notified", "escalated", "acked", "resolved", "reopened", "note"]
    # The username; NULL: done by the hub itself, or a deleted user.
    actor: str | None
    text: str | None
    severity: str | None
    serverId: str | None


class IncidentDetailOut(BaseModel):
    """An incident as its reader may see it (incidents.detail)."""

    id: int
    state: IncidentState
    severity: str
    category: str
    eventType: str
    title: str
    body: str | None
    sourceType: str | None
    sourceId: str | None
    count: int
    firstAt: str
    lastAt: str
    ackedBy: str | None
    ackedAt: str | None
    resolvedBy: str | None
    resolvedAt: str | None
    bundle: bool
    servers: list[IncidentServerOut]
    rules: list[IncidentRuleOut] | None
    channels: list[Literal["bell", "email", "ntfy", "telegram", "webhook"]]
    history: list[IncidentEntryOut]
    # The reader sees every server of the incident: acknowledge, resolve, reopen, note.
    canAct: bool
    row: NotificationOut


class AckOut(BaseModel):
    updated: int
    # The ids not acknowledged: not the caller's, not seen in full, or not open.
    skipped: list[int]


class ServerMuteOut(BaseModel):
    serverId: str
    until: str


class NotificationSubscriptionOut(BaseModel):
    """A rule as NotificationSubscription.to_dict hands it out."""

    id: int
    userId: int
    scopeType: str
    scopeRef: str | None
    minSeverity: str
    # The stored JSON text of the category list, as written, not parsed.
    categories: str | None
    enabled: bool


class AvailableChannelsOut(BaseModel):
    """Which channels the server can deliver: e-mail only with SMTP_HOST, Telegram only
    with the bot token. The desktop delivers itself."""

    desktop: bool
    email: bool
    ntfy: bool
    telegram: bool
    webhook: bool


class QuietOut(BaseModel):
    enabled: bool
    start: str
    end: str
    critical: bool


class EscalationOut(BaseModel):
    enabled: bool
    minutes: int
    channel: EscalationChannel | None


class NotificationPrefsOut(BaseModel):
    email: str | None
    telegramChatId: str | None
    ntfyUrl: str | None
    webhookUrl: str | None
    matrix: dict[MatrixRow, list[Channel]]
    disabledChannels: list[Channel]
    mutedCategories: list[str]
    timezone: str
    quiet: QuietOut
    escalation: EscalationOut
    digest: Digest
    soundCritical: bool
    available: AvailableChannelsOut
    subscriptions: list[NotificationSubscriptionOut]


class UnreadCountOut(BaseModel):
    count: int


class MarkReadOut(BaseModel):
    updated: int


class EventsAcceptedOut(BaseModel):
    """How many recipients the event reached."""

    notified: int


# --- Delivery settings in the panel (R-1531) ----------------------------------------

# One line of the SMTP dialogue or a header: a CR or LF would start the next one.
_NO_LINE_BREAK = r"^[^\r\n]*$"
# A DNS name or an address literal, nothing a URL or a command would carry.
_SMTP_HOST = r"^[A-Za-z0-9.:\[\]-]{1,255}$"
# The form BotFather hands out: digits, colon, the secret.
_BOT_TOKEN = r"^[0-9]{1,20}:[A-Za-z0-9_-]{20,100}$"


class NotifyChannelsIn(RequestModel):
    """The settings the panel keeps. A plain field null or "" falls back to .env; the
    password and the token missing or null stay as stored, "" deletes them."""

    smtpHost: str | None = Field(None, max_length=255)
    smtpPort: int | None = Field(None, ge=1, le=65535)
    smtpUser: str | None = Field(None, max_length=255, pattern=_NO_LINE_BREAK)
    smtpPassword: str | None = Field(None, max_length=255, pattern=_NO_LINE_BREAK)
    smtpFrom: str | None = Field(None, max_length=255)
    telegramToken: str | None = Field(None, max_length=128)
    # Comma-separated CIDR, as NOTIFY_PRIVATE_TARGETS.
    privateTargets: str | None = Field(None, max_length=2048)

    @field_validator("smtpHost")
    @classmethod
    def _check_host(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(_SMTP_HOST, v):
            raise ValueError("SMTP host: a host name or an address")
        return v

    @field_validator("smtpFrom")
    @classmethod
    def _check_from(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(_EMAIL_PATTERN, v):
            raise ValueError("sender: an e-mail address")
        return v

    @field_validator("telegramToken")
    @classmethod
    def _check_token(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(_BOT_TOKEN, v):
            raise ValueError("bot token: <bot id>:<secret> as BotFather hands it out")
        return v

    @field_validator("privateTargets")
    @classmethod
    def _check_targets(cls, v: str | None) -> str | None:
        from app.core.config import _private_targets

        # Its ValueError names the wrong entry. A list without a network is no list:
        # .env holds, it does not close every network.
        if v and not _private_targets(v):
            return None
        return v


class NotifyChannelsEffective(BaseModel):
    """What the server sends with now, panel before .env; no secret."""

    smtpHost: str
    smtpPort: int
    smtpUser: str
    smtpFrom: str
    privateTargets: list[str]


class NotifyChannelsOut(BaseModel):
    """The panel row (null = not set there) and what is in effect. Password and token
    leave the server never: only whether the panel holds one."""

    smtpHost: str | None
    smtpPort: int | None
    smtpUser: str | None
    smtpFrom: str | None
    privateTargets: str | None
    passwordSet: bool
    tokenSet: bool
    # Field -> "panel" | "env" | "none".
    sources: dict[str, str]
    # Secrets of the panel that do not open with this SECRET_KEY: enter them again.
    unreadable: list[str]
    effective: NotifyChannelsEffective
    updatedAt: str | None
    updatedBy: str | None


class NotifyChannelTestRequest(RequestModel):
    """A test message to a target the admin names, over the settings in effect."""

    channel: Literal["email", "telegram"]
    target: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def _check_target(self) -> "NotifyChannelTestRequest":
        if self.channel == "email" and not re.fullmatch(_EMAIL_PATTERN, self.target):
            raise ValueError("target: an e-mail address")
        if self.channel == "telegram" and not (
            self.target and re.fullmatch(_TELEGRAM_CHAT, self.target)
        ):
            raise ValueError("target: a Telegram chat id")
        return self


# --- Mail template (R-1533) ---------------------------------------------------

LOGO_MAX_BYTES = 200 * 1024
# Magic bytes -> MIME type; the declared type of an upload counts for nothing.
_LOGO_MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


def logo_type(data: bytes) -> str | None:
    """image/png or image/jpeg by the first bytes, None for anything else."""
    for magic, kind in _LOGO_MAGIC.items():
        if data.startswith(magic):
            return kind
    return None


class NotifyTemplateIn(RequestModel):
    """The template the panel keeps; an empty field is the default (no prefix, no
    sender name, no HTML part, the message text as the text part). 422 for a
    placeholder the renderer does not know."""

    subjectPrefix: str = Field("", max_length=100, pattern=_NO_LINE_BREAK)
    fromName: str = Field("", max_length=100, pattern=_NO_LINE_BREAK)
    html: str = Field("", max_length=100_000)
    text: str = Field("", max_length=20_000)

    @field_validator("html", "text")
    @classmethod
    def _check_placeholders(cls, v: str) -> str:
        from app.modules.notifications.mail_template import PLACEHOLDERS, unknown

        if names := unknown(v):
            raise ValueError(
                "unknown placeholder: "
                + ", ".join("{{" + n + "}}" for n in names)
                + "; known: "
                + ", ".join("{{" + n + "}}" for n in PLACEHOLDERS)
            )
        return v


class NotifyTemplateOut(BaseModel):
    """The template of the panel; the logo only as whether one is stored."""

    subjectPrefix: str
    fromName: str
    html: str
    text: str
    logoSet: bool
    logoType: str | None
    placeholders: list[str]
    updatedAt: str | None
    updatedBy: str | None


class NotifyTemplatePreviewOut(BaseModel):
    """A template rendered with sample values; the logo in html as a data: URL."""

    subject: str
    fromName: str
    text: str
    html: str | None


class NotifyTemplateTestRequest(RequestModel):
    """A test mail in the stored template to the address given."""

    target: str = Field(min_length=1, max_length=255)

    @field_validator("target")
    @classmethod
    def _check_target(cls, v: str) -> str:
        if not re.fullmatch(_EMAIL_PATTERN, v):
            raise ValueError("target: an e-mail address")
        return v


class NotifyTemplateLogoIn(RequestModel):
    """The logo, base64; PNG or JPEG by its first bytes, at most 200 KB."""

    # base64 of LOGO_MAX_BYTES, rounded up to whole groups of four.
    data: str = Field(min_length=4, max_length=(LOGO_MAX_BYTES + 2) // 3 * 4)

    @field_validator("data")
    @classmethod
    def _check_data(cls, v: str) -> str:
        try:
            raw = base64.b64decode(v, validate=True)
        except binascii.Error:
            raise ValueError("logo: base64") from None
        if len(raw) > LOGO_MAX_BYTES:
            raise ValueError(f"logo: at most {LOGO_MAX_BYTES // 1024} KB")
        if logo_type(raw) is None:
            raise ValueError("logo: a PNG or JPEG image")
        return v

    def raw(self) -> bytes:
        return base64.b64decode(self.data, validate=True)


class NotifyConfigSmtp(BaseModel):
    """The relay in effect, panel before .env, with its password: for the monitoring
    only (X-Internal-Key)."""

    host: str
    port: int
    user: str
    password: str
    sender: str
    # Field -> "panel" | "env" | "none".
    sources: dict[str, str]


class NotifyConfigTemplate(BaseModel):
    subjectPrefix: str
    fromName: str
    html: str
    text: str
    # base64, null without a logo.
    logo: str | None
    logoType: str | None


class NotifyConfigOut(BaseModel):
    """What the monitoring sends its rule mails with; template null = the default."""

    smtp: NotifyConfigSmtp
    template: NotifyConfigTemplate | None
