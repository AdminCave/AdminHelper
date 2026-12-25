# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Encryption of the few secrets the server keeps in its own database (R-1531).

AES-GCM with a key derived by HKDF-SHA256 from SECRET_KEY, so a dump of the database
alone reveals none of them. A sealed value is nonce (12 bytes) followed by ciphertext
and tag; the purpose (the column it lives in) is the associated data, so a value
copied into another column does not open there. After a change of SECRET_KEY nothing
opens any more: unseal() then returns None and the caller falls back to .env."""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.core import config

# A key of its own for this purpose: it never equals another value the server derives
# from SECRET_KEY. The "v1" changes all sealed values at once.
_KEY_INFO = b"adminhelper/secretbox-v1"
_NONCE_BYTES = 12


def _aead() -> AESGCM:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_KEY_INFO).derive(
        config.SECRET_KEY.encode()
    )
    return AESGCM(key)


def seal(plain: str, purpose: str) -> bytes:
    """The sealed form of `plain`, bound to `purpose`."""
    nonce = os.urandom(_NONCE_BYTES)
    return nonce + _aead().encrypt(nonce, plain.encode(), purpose.encode())


def unseal(sealed: bytes, purpose: str) -> str | None:
    """The plain text, or None when it does not open with this SECRET_KEY and purpose."""
    if len(sealed) <= _NONCE_BYTES:
        return None
    try:
        plain = _aead().decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], purpose.encode())
    except InvalidTag:
        return None
    try:
        return plain.decode()
    except UnicodeDecodeError:
        return None


# The text form marks the version of the format, so a plain value left in a sealed column
# (or a sealed one copied out) is told apart from a sealed one.
_TEXT_PREFIX = "sb1:"


class SealedValueError(Exception):
    """A value in a sealed column that does not open: another SECRET_KEY, another column,
    or a plain value never sealed. Never passed on as an empty value."""


def seal_text(plain: str, purpose: str) -> str:
    """The sealed form of `plain` as text, for a text column."""
    return _TEXT_PREFIX + base64.urlsafe_b64encode(seal(plain, purpose)).decode("ascii")


def unseal_text(sealed: str, purpose: str) -> str:
    """The plain text of a value seal_text made; SealedValueError when it does not open."""
    if not sealed.startswith(_TEXT_PREFIX):
        raise SealedValueError(f"{purpose}: value is not sealed")
    try:
        raw = base64.urlsafe_b64decode(sealed[len(_TEXT_PREFIX) :].encode("ascii"))
    except ValueError:
        raw = b""
    plain = unseal(raw, purpose)
    if plain is None:
        raise SealedValueError(f"{purpose}: value does not open with this SECRET_KEY")
    return plain


def is_sealed_text(value: str) -> bool:
    """Whether `value` has the text form seal_text gives (opened or not)."""
    return value.startswith(_TEXT_PREFIX)


class SealedString(TypeDecorator):
    """A text column whose value is sealed on the way into the database and opened on the
    way out (R-2000), so readers and writers keep plain strings. `purpose` is the column,
    as "table.column". Only for values that are stored and read: a comparison in SQL
    would compare against a fresh nonce and never match."""

    impl = String
    cache_ok = True

    def __init__(self, purpose: str):
        super().__init__()
        self.purpose = purpose

    def process_bind_param(self, value, dialect):
        return None if value is None else seal_text(value, self.purpose)

    def process_result_value(self, value, dialect):
        return None if value is None else unseal_text(value, self.purpose)
