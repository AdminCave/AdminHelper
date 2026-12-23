# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The SMART lifetime counters rate the rise over a baseline per disk (R-2145), which
POST /checks/{id}/rebaseline takes from the values last read."""

import json
from datetime import UTC, datetime

import pytest

from app.checkers import smart
from app.checkers.smart import SmartHealthChecker
from app.models import MonitorCheck, MonitorState

CHECKER = SmartHealthChecker()


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch):
    monkeypatch.setattr(smart, "_now", lambda: datetime(2026, 12, 23, 4, 0, 0, tzinfo=UTC))


def _ata(**kw):
    return {
        "device": "/dev/sda",
        "model": "X",
        "serial": "S1",
        "protocol": "ATA",
        "kind": "HDD",
        "smart_passed": True,
        "temp_c": 30,
        **kw,
    }


def _nvme(**kw):
    return {
        "device": "/dev/nvme0",
        "model": "N",
        "serial": "S2",
        "protocol": "NVMe",
        "kind": "NVMe",
        "smart_passed": True,
        "temp_c": 30,
        "available_spare_pct": 100,
        **kw,
    }


def _rebaselined(details: dict) -> dict:
    return {**details, "baseline": smart.smart_baseline(details["disks"])}


@pytest.mark.parametrize(
    ("disk", "raised", "status"),
    [
        (_ata(udma_crc_errors=5), _ata(udma_crc_errors=6), "warning"),
        (_ata(reported_uncorrect=2), _ata(reported_uncorrect=3), "critical"),
        (_nvme(media_errors=4), _nvme(media_errors=9), "critical"),
    ],
    ids=["crc", "uncorrect", "media"],
)
def test_an_old_count_rates_until_acknowledged_then_only_a_rise(disk, raised, status):
    first, _, metrics = CHECKER.evaluate({}, {"smart": [disk]})
    assert first == status
    details = _rebaselined(metrics["_details"])

    again, _, metrics = CHECKER.evaluate({}, {"smart": [disk]}, details)
    assert again == "ok"
    assert metrics["_details"]["baseline"] == details["baseline"]

    risen, message, _ = CHECKER.evaluate({}, {"smart": [raised]}, metrics["_details"])
    assert risen == status
    assert "since the baseline" in message


def test_the_baseline_belongs_to_its_disk_and_a_fallen_counter_lowers_it():
    details = _rebaselined(
        CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=5)]})[2]["_details"]
    )
    other = _ata(serial="S9", udma_crc_errors=5)
    assert CHECKER.evaluate({}, {"smart": [other]}, details)[0] == "warning"

    status, _, metrics = CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=1)]}, details)
    assert status == "ok"
    assert metrics["_details"]["baseline"]["X/S1"]["udma_crc_errors"] == 1
    assert CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=2)]}, metrics["_details"])[0] == (
        "warning"
    )


def test_a_malformed_baseline_counts_as_none():
    details = {"disks": [], "baseline": {"X/S1": {"udma_crc_errors": "5"}, "y": [1]}}
    assert CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=5)]}, details)[0] == "warning"


def _add_smart(factory, details):
    with factory() as db:
        db.add(
            MonitorCheck(
                id="s1",
                server_id="srv-1",
                name="s1",
                check_type="smart_health",
                config="{}",
                enabled=True,
                interval="5m",
                severity="critical",
            )
        )
        db.add(MonitorState(check_id="s1", status="warning", details=json.dumps(details)))
        db.commit()


def test_rebaseline_takes_the_last_read_counters_of_a_smart_check(client_db):
    client, factory = client_db
    metrics = CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=5, reported_uncorrect=1)]})[2]
    _add_smart(factory, metrics["_details"])

    r = client.post("/checks/s1/rebaseline")

    assert r.status_code == 200, r.text
    with factory() as db:
        stored = json.loads(db.get(MonitorState, "s1").details)
    assert stored["baseline"] == {
        "X/S1": {"reported_uncorrect": 1, "udma_crc_errors": 5, "media_errors": 0}
    }
    assert (
        CHECKER.evaluate({}, {"smart": [_ata(udma_crc_errors=5, reported_uncorrect=1)]}, stored)[0]
        == "ok"
    )
