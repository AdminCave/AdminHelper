# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fabrics the catalog tests share (R-2397): an inventory block, a systemd unit and the
check-by-check binding of one module instance. Each was copied word for word into 16 to 19
test files. What names a module (its containers, its config source, the status it rates)
stays in the file: only the copies that were identical live here."""

from datetime import UTC, datetime

from app.module_sync import probe_config

T0 = int(datetime(2020, 1, 1, 12, 0, tzinfo=UTC).timestamp())


def block(containers=(), units=()):
    return {
        "ts": T0,
        "duration_ms": 900,
        "partial": False,
        "units": list(units),
        "sockets": [],
        "containers": list(containers),
        "markers": {},
        "ports": [],
    }


def unit(name, state="active"):
    return {"name": name, "state": state, "sub": "running" if state == "active" else "dead"}


def bind(module, found, block, key):
    """check key → (target name, None) or (None, why) for the instance `key` of the block."""
    summary = found(block)[key]
    bound = {}
    for check in module.checks:
        config, why = probe_config(module, check, key, summary, block["containers"])
        bound[check.key] = (config["target"]["name"], None) if config else (None, why)
    return bound
