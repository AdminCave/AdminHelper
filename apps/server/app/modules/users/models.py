# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Table
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.core.time import utc_now_sql, utcnow_naive


def _tokens_valid_from_creation():
    # Floored to the whole second: a JWT `iat` has whole seconds and counts as
    # issued before the watermark when `iat < watermark` (core/auth.py), so the
    # tokens of the bootstrap answer and a login in the second of creation would
    # be refused.
    return utcnow_naive().replace(microsecond=0)


user_server_assoc = Table(
    "user_servers",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "server_id",
        String,
        ForeignKey("servers.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
)


class TokenBlacklist(Base):
    """Refresh tokens already rotated, and sign-in sessions ended by a logout."""

    __tablename__ = "token_blacklist"

    jti = Column(String, primary_key=True)  # `jti` of a token or `sid` of a session
    expires_at = Column(DateTime, nullable=False)  # automatic cleanup after expiry


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_admin = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, server_default=utc_now_sql())
    # Credential-invalidation watermark: JWTs whose `iat` predates this are
    # rejected (set on creation, so tokens issued for the same name before the
    # user existed do not hold, and on password reset). Python-side default, no
    # DDL: rows from before it keep NULL = no revocation, all tokens valid.
    tokens_valid_after = Column(DateTime, nullable=True, default=_tokens_valid_from_creation)
    # Notification contact data. email feeds the e-mail channel; telegram_chat_id
    # is reserved for the later Telegram channel (linked via a /start handshake).
    # Both NULL until the user sets them — the resolver skips a channel with no
    # address (app.modules.notifications.service).
    email = Column(String, nullable=True)
    telegram_chat_id = Column(String, nullable=True)

    # Not selectin: every authenticated request loads its user, and the servers would pull
    # their connections and tunnels along (R-0692). Lists of users load them explicitly.
    servers = relationship("Server", secondary=user_server_assoc)
