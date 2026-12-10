# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Central logging configuration of both services.

Without it the stdlib root logger defaults to WARNING with the bare "last resort"
handler, so every ``logger.info`` was dropped and warnings printed without a
timestamp. All loggers — each service's own (``adminhelper.*``, ``monitor.*``) and
uvicorn's — go through a single timestamped stderr handler, so ``docker compose
logs`` shows the full picture. Logs go to stderr (not stdout) so a subprocess that
uses stdout as an IPC channel — the server's hook script worker — is never
corrupted by a stray log line.

Format is human-readable on purpose (not JSON): operators read it directly via
``docker compose logs``. The ``[%(process)d]`` PID field disambiguates interleaved
lines of several worker processes. The level is taken from ``LOG_LEVEL`` (default
INFO); an unknown value stops the start with a ``ConfigError`` (``ah_common.env``).
"""

import logging
import logging.config
import os
from urllib.parse import parse_qsl

from ah_common.env import ConfigError

_LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(process)d] %(name)s %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _resolve_level() -> str:
    raw = os.environ.get("LOG_LEVEL", "")
    level = raw.strip().upper() or "INFO"
    # A fixed list, not getLevelName: uvicorn registers TRACE, and any package may add a name.
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ConfigError(f"LOG_LEVEL={raw!r} is not one of DEBUG, INFO, WARNING, ERROR, CRITICAL")
    return level


class _QueryKeyFilter(logging.Filter):
    """Drops the query of an access line that carries ``api_key``.

    The server still takes a key from ``?api_key=`` (documented fallback for sync URLs);
    uvicorn logs the path with its raw query, so the key would sit in the log in clear.
    The whole query goes, not just the value: encoded and repeated spellings are covered
    without re-encoding the rest. uvicorn's args: (client, method, path?query, version, status).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path, sep, query = args[2].partition("?")
            if sep and any(
                key.lower() == "api_key" for key, _ in parse_qsl(query, keep_blank_values=True)
            ):
                record.args = (*args[:2], f"{path}?***", *args[3:])
        return True


def configure_logging() -> None:
    """Install a single timestamped stderr handler for the app and uvicorn."""
    level = _resolve_level()
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"query_key": {"()": _QueryKeyFilter}},
            "formatters": {
                "default": {"format": _LOG_FORMAT, "datefmt": _DATE_FORMAT},
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "stream": "ext://sys.stderr",
                },
            },
            "root": {"handlers": ["console"], "level": level},
            "loggers": {
                # uvicorn installs its own handlers; re-route them through ours so
                # access/error lines share the app's timestamped format.
                "uvicorn": {"handlers": ["console"], "level": level, "propagate": False},
                "uvicorn.access": {
                    "handlers": ["console"],
                    "level": level,
                    "propagate": False,
                    "filters": ["query_key"],
                },
                "uvicorn.error": {"handlers": ["console"], "level": level, "propagate": False},
                # httpx logs every request with its full URL on INFO, httpcore traces it on
                # DEBUG; a hook or webhook URL can carry a credential in its path or query.
                "httpx": {"level": "WARNING"},
                "httpcore": {"level": "WARNING"},
            },
        }
    )
