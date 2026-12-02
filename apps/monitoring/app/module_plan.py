# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The agent's plan (R-1223): the probes it runs, the markers its discovery looks for,
whether it scans in this run, whether it runs every probe now and whether it sends the
error lines of failed services."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.catalog.loader import Catalog, get_catalog
from app.check_configs import ProbeConfig
from app.checkers.probe import AGENT_RUN_S
from app.core.time import utcnow_naive
from app.discovery import scan_due
from app.exception_scope import runs
from app.models import MonitorCheck, MonitorDiscovery, MonitorServiceInventory

logger = logging.getLogger(__name__)

PLAN_VERSION = 1

# R-1920: how long a waiting "scan now" makes every probe due. A scan the agent holds back
# (its load gate) or a discovery that cannot be stored leaves the request standing; without
# the bound every run would then run every probe.
RERUN_FOR = timedelta(seconds=3 * AGENT_RUN_S)


def rerun_due(discovery: MonitorDiscovery | None, now: datetime) -> bool:
    requested = discovery.scan_requested_at if discovery is not None else None
    return requested is not None and now - requested < RERUN_FOR


def build_plan(
    db: Session,
    server_id: str,
    *,
    catalog: Catalog | None = None,
    now: datetime | None = None,
) -> dict:
    catalog = catalog or get_catalog()
    discovery = db.get(MonitorDiscovery, server_id)
    now = now or utcnow_naive()
    return {
        "plan_version": PLAN_VERSION,
        "catalog_version": catalog.version,
        "scan": scan_due(discovery, now),
        # R-1920: while the admin's "scan now" waits, and not longer than RERUN_FOR, every
        # probe is due whatever its interval; the report that answers the scan clears it.
        "rerun": rerun_due(discovery, now),
        "discovery": {"markers": _markers(catalog)},
        "probes": _probes(db, server_id),
        "service_logs": _service_logs(db, server_id),
    }


def _service_logs(db: Session, server_id: str) -> bool:
    """R-1226: the agent sends the error lines of failed services unless the server's
    switch is off; a server without a row has the column default, on."""
    row = db.get(MonitorServiceInventory, server_id)
    return row is None or row.log_lines is not False


def _markers(catalog: Catalog) -> list[dict]:
    markers = [m for module in catalog.modules.values() for m in module.detect.markers]
    return [
        {"id": m.id, "paths": list(m.paths), "packages": list(m.packages)}
        for m in sorted(markers, key=lambda m: m.id)
    ]


def _probes(db: Session, server_id: str) -> list[dict]:
    checks = (
        db.query(MonitorCheck)
        .filter(
            MonitorCheck.server_id == server_id,
            MonitorCheck.check_type == "probe",
            runs,
            # R-1252: the agent runs only the probes a module of the catalog brought.
            MonitorCheck.module_id.isnot(None),
        )
        .order_by(MonitorCheck.id)
        .all()
    )
    stored = _stored_credentials(db.get(MonitorDiscovery, server_id))
    probes = []
    for check in checks:
        # The plan is what the agent runs: a stored config is checked again against
        # today's rules, so one that no longer holds is never sent.
        try:
            config = ProbeConfig.model_validate(json.loads(check.config or "{}"))
        # ValueError covers broken JSON and pydantic's ValidationError alike.
        except ValueError as exc:
            logger.warning("Probe check %s left out of the plan: %s", check.id, type(exc).__name__)
            continue
        probes.append(_probe(check.id, config, stored))
    return probes


def _stored_credentials(row: MonitorDiscovery | None) -> frozenset[str]:
    """The credential references the host reported as stored."""
    if row is None:
        return frozenset()
    try:
        return frozenset(json.loads(row.credentials or "{}"))
    except ValueError:
        return frozenset()


def _probe(check_id: str, config: ProbeConfig, stored: frozenset[str]) -> dict:
    target = config.target
    credential = config.credential
    if credential is not None and credential.optional and credential.ref not in stored:
        # Without it the check runs as one without a credential, instead of reporting
        # no_credential; once the host reports it stored, the next plan names it.
        credential = None
    return {
        "id": check_id,
        "sensor": config.sensor,
        "interval_s": config.interval_s,
        "timeout_s": config.timeout_s,
        "target": None
        if target is None
        else {
            "kind": target.kind,
            "name": target.name,
            "port_hint": target.port_hint,
            "scheme": target.scheme,
        },
        "params": config.params,
        "fields": config.fields,
        "credential": None
        if credential is None
        else {"ref": credential.ref, "use": credential.use},
    }
