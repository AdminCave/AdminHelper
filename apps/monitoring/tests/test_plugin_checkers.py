# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Alert-decision logic of the plugin checkers (Proxmox/ZFS/Docker). These produce field false
alarms or swallowed alarms if they drift — e.g. a regression dropping DEGRADED from the critical set
would never be noticed without a test (6.53)."""

import json
import math
import time

import pytest

from app.check_engine import NOT_COLLECTED
from app.checkers.agent import NO_RATING
from app.checkers.plugins import DockerHealthChecker, ProxmoxBackupChecker, ZfsHealthChecker
from app.exception_scope import mask
from app.objects import read_objects

from ._helpers import assert_every_reader_reads


# --- ZfsHealthChecker ---
def test_zfs_degraded_pool_is_critical():
    r = {"zfs": {"pools": [{"name": "tank", "health": "DEGRADED", "capacity_percent": 10}]}}
    status, msg, _ = ZfsHealthChecker().evaluate({}, r)
    assert status == "critical" and "DEGRADED" in msg


@pytest.mark.parametrize("health", ["SUSPENDED", "REMOVED"])
def test_zfs_suspended_or_removed_pool_is_critical(health):
    # R-1570: both are pool states of zpoolprops(7) health; I/O is stopped or the device gone.
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(_pool(health=health)))
    assert (status, msg) == ("critical", f"tank: {health}")


def test_zfs_over_capacity_is_critical():
    r = {"zfs": {"pools": [{"name": "tank", "health": "ONLINE", "capacity_percent": 95}]}}
    status, _, _ = ZfsHealthChecker().evaluate({"capacity_crit": 90}, r)
    assert status == "critical"


def test_zfs_healthy_pool_is_ok():
    r = {"zfs": {"pools": [{"name": "tank", "health": "ONLINE", "capacity_percent": 20}]}}
    status, _, _ = ZfsHealthChecker().evaluate({}, r)
    assert status == "ok"


def _zfs(*pools, **block):
    """The zfs block as the agent reports it since R-0419 (available/error always set)."""
    return {"zfs": {"available": True, "error": None, "pools": list(pools), **block}}


def _pool(name="tank", health="ONLINE", capacity_percent=20):
    return {"name": name, "health": health, "capacity_percent": capacity_percent}


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("tank", "zfs_capacity_tank"),
        ("data pool,x=1", "zfs_capacity_data_pool_x_1"),
        ("tank\nmonitor_fake", "zfs_capacity_tank_monitor_fake"),
        (7, "zfs_capacity_7"),
        ("?", "zfs_capacity_unknown"),  # the name of a pool reported without one
    ],
)
def test_zfs_capacity_metric_names_hold_only_safe_characters(name, key):
    # R-2140: the pool name the agent reports becomes part of the series name, as
    # the device in SMART's: only letters, digits and underscores.
    _, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(_pool(name=name)))

    assert [k for k in metrics if k.startswith("zfs_capacity_")] == [key]


def test_zfs_healthy_pools_stay_ok_and_details_carry_available():
    status, msg, metrics = ZfsHealthChecker().evaluate(
        {}, _zfs(_pool(), _pool("backup", capacity_percent=55))
    )
    assert status == "ok"
    assert msg == "All pools ONLINE: tank 20%, backup 55%"
    assert metrics["zfs_capacity_tank"] == 20 and metrics["zfs_capacity_backup"] == 55
    assert metrics["_details"] == {
        "available": True,
        "error": None,
        "pools": [
            {"name": "tank", "health": "ONLINE", "capacityPercent": 20},
            {"name": "backup", "health": "ONLINE", "capacityPercent": 55},
        ],
    }


def test_zfs_old_agent_block_without_available_is_rated_as_before():
    # Agents before R-0419 send the block only after a good zpool list, without available.
    report = {"zfs": {"pools": [_pool(health="DEGRADED")]}}
    status, msg, metrics = ZfsHealthChecker().evaluate({}, report)
    assert status == "critical" and msg == "tank: DEGRADED"
    assert metrics["_details"]["available"] is True


@pytest.mark.parametrize("code", ["timeout", "cli_failed"])
def test_zfs_unavailable_is_warning_without_pools(code):
    report = _zfs(
        _pool(name="stale"), available=False, error=code, error_message="zpool list timed out"
    )
    status, msg, metrics = ZfsHealthChecker().evaluate({}, report)
    assert status == "warning"
    assert code in msg and "zpool list timed out" in msg
    assert metrics == {"_details": {"available": False, "error": code, "pools": []}}


def test_zfs_error_with_available_true_is_still_unavailable():
    status, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(error="cli_failed"))
    assert status == "warning"
    assert metrics["_details"] == {"available": False, "error": "cli_failed", "pools": []}


def test_zfs_unavailable_with_alert_off_is_unknown_with_same_message():
    report = _zfs(available=False, error="timeout", error_message="zpool list timed out")
    _, warn_msg, warn_metrics = ZfsHealthChecker().evaluate({}, report)
    status, msg, metrics = ZfsHealthChecker().evaluate({"alert_on_unavailable": False}, report)
    assert status == "unknown"
    assert msg == warn_msg
    assert metrics == warn_metrics


def test_zfs_unavailable_alert_is_only_off_for_a_real_false():
    report = _zfs(available=False, error="timeout")
    status, _, _ = ZfsHealthChecker().evaluate({"alert_on_unavailable": "false"}, report)
    assert status == "warning"


def test_zfs_block_missing_is_unknown_and_clears_pools():
    status, _, metrics = ZfsHealthChecker().evaluate({}, {"resources": {}})
    assert status == "unknown"
    # Details, not None: the push path keeps stored details when a result has none.
    assert metrics == {"_details": {"pools": []}}


def test_zfs_zero_pools_is_ok_with_empty_list():
    status, _, metrics = ZfsHealthChecker().evaluate({}, _zfs())
    assert status == "ok"
    assert metrics == {
        "_details": {"available": True, "error": None, "pools": []},
        # No pool left: every pool object is gone.
        "_objects": {"complete": True, "items": []},
    }


def test_zfs_caps_the_pool_list():
    # Like the containers, only the first 500 pools are rated, so a broken agent cannot
    # flood the details and the message (R-0486).
    names = [f"p{i}" for i in range(2000)]
    status, msg, metrics = ZfsHealthChecker().evaluate({}, _zfs(*(_pool(name=n) for n in names)))
    assert status == "ok"
    # The message names ten of them and counts the other 490 (R-0517).
    assert msg == "All pools ONLINE: " + ", ".join(f"{n} 20%" for n in names[:10]) + " (+490 more)"
    assert [p["name"] for p in metrics["_details"]["pools"]] == names[:500]
    assert sum(k.startswith("zfs_capacity_") for k in metrics) == 500


@pytest.mark.parametrize("pools", ["abc", {"name": "tank"}, 42], ids=["str", "dict", "int"])
def test_zfs_pools_that_are_no_list_count_as_empty(pools):
    status, msg, metrics = ZfsHealthChecker().evaluate({}, _zfs(pools=pools))
    assert (status, msg) == ("ok", "No ZFS pools found")
    assert metrics == {
        "_details": {"available": True, "error": None, "pools": []},
        # Not an empty list: no pool object is marked gone.
        "_objects": {"complete": False, "items": []},
    }


def test_zfs_pool_that_is_no_object_is_skipped():
    status, msg, metrics = ZfsHealthChecker().evaluate({}, _zfs("x", _pool(health="DEGRADED")))
    assert (status, msg) == ("critical", "tank: DEGRADED")
    assert metrics["_details"]["pools"] == [
        {"name": "tank", "health": "DEGRADED", "capacityPercent": 20}
    ]


def test_zfs_pool_without_name_is_named_by_a_question_mark():
    pool = _pool()
    del pool["name"]
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(pool))
    assert (status, msg) == ("ok", "All pools ONLINE: ? 20%")


# R-1559: each pool, guest backup and container is an object of its own, as GET /objects
# shows it.


def _object_result(metrics: dict) -> tuple[bool, list[dict]]:
    """complete and the items of the object block without their metrics and attributes (the
    values are pinned at the end of this file, _values); app.objects must take each item."""
    block = metrics["_objects"]
    assert len(read_objects(block, "srv-1")[1]) == len(block["items"]), block
    values = ("metrics", "attributes")
    items = [{k: v for k, v in item.items() if k not in values} for item in block["items"]]
    return block["complete"], items


def _pool_object(name, status, reason):
    return {"kind": "pool", "id": name, "name": name, "status": status, "reason": reason}


def test_zfs_each_pool_is_an_object_with_its_own_status_and_first_problem():
    report = _zfs(
        _pool(),
        _pool("backup", health="DEGRADED", capacity_percent=95),
        _pool("data", capacity_percent=85),
    )
    status, msg, metrics = ZfsHealthChecker().evaluate({}, report)
    # The check keeps its worst status and its message.
    assert status == "critical"
    assert msg == "backup: DEGRADED; backup: 95% full (>=90%); data: 85% full (>=80%)"
    assert _object_result(metrics) == (
        True,
        [
            _pool_object("tank", "ok", "ONLINE"),
            _pool_object("backup", "critical", "DEGRADED"),
            _pool_object("data", "warning", "85% full (>=80%)"),
        ],
    )


def test_zfs_a_warning_pool_after_a_critical_one_stays_a_warning():
    # The status of one pool is its own, not the worst so far.
    report = _zfs(_pool("backup", health="FAULTED"), _pool("data", capacity_percent=85))
    _, _, metrics = ZfsHealthChecker().evaluate({}, report)
    assert [item["status"] for item in _object_result(metrics)[1]] == ["critical", "warning"]


@pytest.mark.parametrize(
    ("pools", "complete"),
    [
        pytest.param([_pool(name=f"p{i}") for i in range(500)], True, id="500"),
        pytest.param([_pool(name=f"p{i}") for i in range(501)], False, id="501"),
        pytest.param(["x", _pool()], False, id="no-object"),
    ],
)
def test_zfs_pool_objects_are_complete_only_for_the_whole_list(pools, complete):
    _, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(*pools))
    assert _object_result(metrics)[0] is complete


def test_zfs_without_pool_data_names_no_objects():
    # No block or an outage says nothing about the pools: they keep their state.
    for report in ({"resources": {}}, _zfs(available=False, error="timeout")):
        assert "_objects" not in ZfsHealthChecker().evaluate({}, report)[2]


# --- ProxmoxBackupChecker ---
def _proxmox(*vms, **block):
    """The proxmox block as the agent reports it since R-0492 (available/error always set)."""
    return {"proxmox": {"available": True, "error": None, "vms": list(vms), **block}}


def test_proxmox_missing_backup_is_critical():
    r = {"proxmox": {"vms": [{"vmid": 100, "status": "running", "last_backup_ts": None}]}}
    status, _, _ = ProxmoxBackupChecker().evaluate({}, r)
    assert status == "critical"


def test_proxmox_outdated_backup_is_warning(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: 1_000_000.0)
    # 30h old with the default 26h threshold -> outdated (warning, not missing).
    r = {
        "proxmox": {
            "vms": [{"vmid": 100, "status": "running", "last_backup_ts": 1_000_000.0 - 30 * 3600}]
        }
    }
    status, _, _ = ProxmoxBackupChecker().evaluate({}, r)
    assert status == "warning"


def test_proxmox_excludes_stopped_and_listed_vmids():
    r = {
        "proxmox": {
            "vms": [
                {"vmid": 100, "status": "stopped", "last_backup_ts": None},  # excluded: stopped
                {"vmid": 999, "status": "running", "last_backup_ts": None},  # excluded: vmid
            ]
        }
    }
    status, _, _ = ProxmoxBackupChecker().evaluate({"exclude_vmids": [999]}, r)
    assert status == "ok"  # both excluded -> no missing backups reported


@pytest.mark.parametrize(("stored", "expected"), [(0, "ok"), ("false", "ok"), (False, "critical")])
def test_proxmox_exclude_stopped_off_only_for_real_false(stored, expected):
    # R-0456: a stored non-bool (from before the strict boundary) counts as the
    # default, as the check editor shows it; only a real False includes stopped VMs.
    r = {"proxmox": {"vms": [{"vmid": 101, "status": "stopped", "last_backup_ts": None}]}}
    status, _, _ = ProxmoxBackupChecker().evaluate({"exclude_stopped": stored}, r)
    assert status == expected


def test_proxmox_caps_the_vm_list(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: 1_000_000.0)
    vms = [{"vmid": i, "status": "running", "last_backup_ts": 1_000_000.0} for i in range(2000)]
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, {"proxmox": {"vms": vms}})
    assert (status, msg) == ("ok", "All 500 VMs/CTs have up-to-date backups")
    assert [vm["vmid"] for vm in metrics["_details"]["vms"]] == list(range(500))
    assert metrics["proxmox_backup_ok"] == 500


@pytest.mark.parametrize("vms", ["abc", {"vmid": 100}, 42], ids=["str", "dict", "int"])
def test_proxmox_vms_that_are_no_list_count_as_empty(vms):
    result = ProxmoxBackupChecker().evaluate({}, {"proxmox": {"vms": vms}})
    assert result == (
        "ok",
        "No VMs/CTs found",
        {
            "_details": {"available": True, "error": None, "vms": []},
            # Not the agent's list: what it held is not gone (R-1559).
            "_objects": {"complete": False, "items": []},
        },
    )


def test_proxmox_vm_that_is_no_object_is_skipped():
    r = {"proxmox": {"vms": ["x", {"vmid": 100, "status": "running", "last_backup_ts": None}]}}
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, r)
    assert (status, msg) == ("critical", "No backup: VM 100 (?)")
    assert [vm["vmid"] for vm in metrics["_details"]["vms"]] == [100]


def test_proxmox_old_agent_block_without_available_is_rated_as_before():
    # Agents before R-0492 send the block only after a good pvesh read, without available.
    report = {"proxmox": {"vms": [{"vmid": 100, "status": "running", "last_backup_ts": None}]}}
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, report)
    assert (status, msg) == ("critical", "No backup: VM 100 (?)")
    assert metrics["_details"]["available"] is True and metrics["_details"]["error"] is None


@pytest.mark.parametrize(
    "code", ["timeout", "cli_failed", "parse_failed", "backup_index_incomplete"]
)
def test_proxmox_unavailable_is_warning_without_vms(code):
    # A VM without a backup would be critical: the outage decides, and the list is dropped.
    stale = {"vmid": 100, "status": "running", "last_backup_ts": None}
    report = _proxmox(stale, available=False, error=code, error_message="pvesh get failed")
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, report)
    assert status == "warning"
    assert msg == f"Proxmox unavailable ({code}): pvesh get failed"
    assert metrics == {"_details": {"available": False, "error": code, "vms": []}}


def test_proxmox_error_with_available_true_is_still_unavailable():
    status, _, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(error="parse_failed"))
    assert status == "warning"
    assert metrics["_details"] == {"available": False, "error": "parse_failed", "vms": []}


def test_proxmox_unavailable_with_alert_off_is_unknown_with_same_message():
    report = _proxmox(
        available=False,
        error="backup_index_incomplete",
        error_message="backup storage nas not active",
    )
    _, warn_msg, warn_metrics = ProxmoxBackupChecker().evaluate({}, report)
    status, msg, metrics = ProxmoxBackupChecker().evaluate({"alert_on_unavailable": False}, report)
    assert status == "unknown"
    assert msg == warn_msg
    assert metrics == warn_metrics


def test_proxmox_unavailable_alert_is_only_off_for_a_real_false():
    report = _proxmox(available=False, error="timeout")
    status, _, _ = ProxmoxBackupChecker().evaluate({"alert_on_unavailable": "false"}, report)
    assert status == "warning"


def test_proxmox_block_missing_is_unknown_and_clears_vms():
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, {"resources": {}})
    assert (status, msg) == ("unknown", "No Proxmox data in report")
    # Details, not None: the push path keeps stored details when a result has none,
    # and the desktop would go on showing the last VM list.
    assert metrics == {"_details": {"vms": []}}


def test_proxmox_zero_vms_is_ok_with_empty_list():
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox())
    assert (status, msg) == ("ok", "No VMs/CTs found")
    assert metrics == {
        "_details": {"available": True, "error": None, "vms": []},
        "_objects": {"complete": True, "items": []},
    }


def _guest_object(vmid, label, status, reason, cluster=None):
    return {
        "kind": "guest-backup",
        "id": f"{cluster}/{vmid}" if cluster else str(vmid),
        "name": label,
        "status": status,
        "reason": reason,
        "stable": cluster is not None,
    }


_NOT_RATED = "Not running, backup not rated"


def _excluded(item: dict, setting: str) -> dict:
    """An object a setting excludes (R-1636), written out rather than built by the checker."""
    reason = f"Excluded by setting {setting}"
    return {**item, "status": NOT_COLLECTED, "reason": reason, "excluded": setting}


def test_proxmox_an_excluded_guest_is_an_object_marked_with_the_setting():
    web = {"vmid": 100, "name": "web", "status": "running", "last_backup_ts": time.time()}
    old = {"vmid": 101, "name": "old", "status": "running", "last_backup_ts": None}
    checker = ProxmoxBackupChecker()
    status, msg, metrics = checker.evaluate(
        {"exclude_vmids": [101]}, _proxmox(web, old, cluster_name="pve")
    )
    unrated = _guest_object(101, "VM 101 (old)", NOT_COLLECTED, "", "pve")
    assert _object_result(metrics) == (
        True,
        [
            _guest_object(100, "VM 100 (web)", "ok", "Backup up to date", "pve"),
            _excluded(unrated, "exclude_vmids"),
        ],
    )
    # Check, message and rated rows stay as they are without the guest: it is not rated.
    alone = checker.evaluate({}, _proxmox(web, cluster_name="pve"))
    rated = metrics["_details"]["vms"]
    assert (status, msg, rated) == (alone[0], alone[1], alone[2]["_details"]["vms"])


def test_proxmox_each_guest_is_a_backup_object(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: 1_000_000.0)
    report = _proxmox(
        {"vmid": 100, "name": "web", "status": "running", "last_backup_ts": 1_000_000.0},
        {"vmid": 101, "type": "lxc", "status": "running", "last_backup_ts": None},
        {"vmid": 102, "name": "db", "status": "running", "last_backup_ts": 1_000_000.0 - 30 * 3600},
    )
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, report)
    # The check keeps its worst status and its message.
    assert (status, msg) == ("critical", "No backup: LXC 101 (?); Outdated: VM 102 (db): 30h old")
    assert _object_result(metrics) == (
        True,
        [
            _guest_object(100, "VM 100 (web)", "ok", "Backup up to date"),
            _guest_object(101, "LXC 101 (?)", "critical", "No backup"),
            _guest_object(102, "VM 102 (db)", "warning", "30h old"),
        ],
    )


def test_proxmox_a_guest_exclude_stopped_leaves_unrated_is_not_collected():
    report = _proxmox(
        {"vmid": 100, "name": "web", "status": "stopped", "last_backup_ts": None},
        {"vmid": 999, "status": "stopped", "last_backup_ts": None},
    )
    status, _, metrics = ProxmoxBackupChecker().evaluate({"exclude_vmids": [999]}, report)
    # The check and its rated rows stay as they were: the stopped guest is not rated.
    assert status == "ok"
    assert metrics["_details"]["vms"] == []
    assert metrics["proxmox_backup_missing"] == 0
    # exclude_stopped is a rule, the guest is there; exclude_vmids excludes its guest.
    assert _object_result(metrics) == (
        True,
        [
            _guest_object(100, "VM 100 (web)", NOT_COLLECTED, _NOT_RATED),
            _excluded(_guest_object(999, "VM 999 (?)", NOT_COLLECTED, ""), "exclude_vmids"),
        ],
    )
    # Without the rule both stopped guests are rated.
    _, _, metrics = ProxmoxBackupChecker().evaluate({"exclude_stopped": False}, report)
    assert [(item["id"], item["status"]) for item in _object_result(metrics)[1]] == [
        ("100", "critical"),
        ("999", "critical"),
    ]


@pytest.mark.parametrize("vm_status", ["running", "stopped"])
def test_proxmox_a_guest_without_vmid_has_no_object_and_the_result_is_incomplete(vm_status):
    report = _proxmox(
        {"vmid": "100", "status": vm_status, "last_backup_ts": None},
        {"vmid": 101, "status": "stopped"},
    )
    _, _, metrics = ProxmoxBackupChecker().evaluate({}, report)
    # Rated as before; without a key it names no object, and what it stood for is not gone.
    assert _object_result(metrics) == (
        False,
        [_guest_object(101, "VM 101 (?)", NOT_COLLECTED, _NOT_RATED)],
    )


def _guest(vmid):
    return {"vmid": vmid, "status": "running", "last_backup_ts": None}


@pytest.mark.parametrize(
    ("vms", "complete"),
    [
        pytest.param([_guest(i) for i in range(500)], True, id="500"),
        pytest.param([_guest(i) for i in range(501)], False, id="501"),
        pytest.param(["x", _guest(1)], False, id="no-object"),
    ],
)
def test_proxmox_guest_objects_are_complete_only_for_the_whole_list(vms, complete):
    _, _, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(*vms))
    assert _object_result(metrics)[0] is complete


def test_proxmox_a_guest_in_a_named_cluster_is_keyed_by_cluster_and_vmid(monkeypatch):
    # ADR 0004 §4: a VMID is unique only within its cluster; with the cluster in it the key
    # holds when the guest moves to another node of the cluster.
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: 1_000_000.0)
    vm = {"vmid": 100, "name": "web", "status": "running", "last_backup_ts": 1_000_000.0}
    _, _, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(vm, cluster_name="pve-c1"))
    assert _object_result(metrics)[1] == [
        _guest_object(100, "VM 100 (web)", "ok", "Backup up to date", cluster="pve-c1")
    ]


@pytest.mark.parametrize("cluster", ["", 7, None])
def test_proxmox_without_a_usable_cluster_name_the_key_stays_the_vmid(monkeypatch, cluster):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: 1_000_000.0)
    vm = {"vmid": 100, "name": "web", "status": "running", "last_backup_ts": 1_000_000.0}
    _, _, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(vm, cluster_name=cluster))
    assert _object_result(metrics)[1] == [
        _guest_object(100, "VM 100 (web)", "ok", "Backup up to date")
    ]


def test_proxmox_without_vm_data_names_no_objects():
    # No block or an outage says nothing about the guests: they keep their state.
    for report in ({"resources": {}}, _proxmox(available=False, error="timeout")):
        assert "_objects" not in ProxmoxBackupChecker().evaluate({}, report)[2]


# --- DockerHealthChecker ---
def _ctr(**fields):
    """One container as the agent reports it since R-0419 (inspect fields included)."""
    c = {
        "id": "abc123def456",
        "name": "web",
        "image": "nginx:1.27",
        "state": "running",
        "status": "Up 2 hours",
        "restart_policy": "no",
        "exit_code": 0,
        "oom_killed": False,
        "restart_count": 0,
        "health": "",
    }
    c.update(fields)
    return c


def _docker(*containers, **block):
    return {"docker": {"available": True, "error": None, "containers": list(containers), **block}}


def _rows(metrics):
    return metrics["_details"]["containers"]


# One case per row of the spec table "Bewertung je Container"
# (docs/features/monitoring-silent-outages.md); stopped counts as ok for the check.
# Kevin 2026-10-17: exit 143/137 without OOM is a stop, a created container with an
# exit code a failed start.
@pytest.mark.parametrize(
    ("fields", "status", "category", "reason"),
    [
        ({"health": "unhealthy"}, "warning", "warning", "unhealthy"),
        ({"health": "healthy"}, "ok", "ok", None),
        ({"health": "starting"}, "ok", "ok", None),
        ({}, "ok", "ok", None),
        (
            {"state": "restarting", "restart_policy": "always", "exit_code": 1},
            "critical",
            "critical",
            "restarting",
        ),
        ({"state": "dead"}, "critical", "critical", "dead"),
        ({"state": "paused"}, "warning", "warning", "paused"),
        ({"state": "created"}, "ok", "stopped", "created"),
        ({"state": "created", "exit_code": 127}, "critical", "critical", "start_failed"),
        ({"state": "exited", "exit_code": 137, "oom_killed": True}, "critical", "critical", "oom"),
        (
            {"state": "exited", "exit_code": 137, "oom_killed": True, "restart_policy": "always"},
            "critical",
            "critical",
            "oom",
        ),
        ({"state": "exited", "restart_policy": "always"}, "ok", "stopped", "stopped"),
        (
            {"state": "exited", "exit_code": 143, "restart_policy": "always"},
            "ok",
            "stopped",
            "stopped",
        ),
        (
            {"state": "exited", "exit_code": 2, "restart_policy": "unless-stopped"},
            "ok",
            "stopped",
            "stopped",
        ),
        (
            {"state": "exited", "exit_code": 1, "restart_policy": "on-failure"},
            "critical",
            "critical",
            "exit:1",
        ),
        ({"state": "exited", "restart_policy": "on-failure"}, "ok", "stopped", "stopped"),
        ({"state": "exited", "exit_code": 3}, "critical", "critical", "exit:3"),
        ({"state": "exited", "exit_code": 139}, "critical", "critical", "exit:139"),
        ({"state": "exited", "exit_code": 143}, "ok", "stopped", "stopped"),
        ({"state": "exited", "exit_code": 137}, "ok", "stopped", "stopped"),
        (
            {"state": "exited", "exit_code": 143, "restart_policy": "on-failure"},
            "ok",
            "stopped",
            "stopped",
        ),
        (
            {"state": "exited", "exit_code": 3, "restart_policy": ""},
            "critical",
            "critical",
            "exit:3",
        ),
        ({"state": "exited"}, "ok", "stopped", "stopped"),
    ],
    ids=[
        "running-unhealthy",
        "running-healthy",
        "running-health-starting",
        "running",
        "restarting",
        "dead",
        "paused",
        "created",
        "created-start-failed",
        "exited-oom",
        "exited-oom-always",
        "exited-always-stopped-by-hand",
        "exited-always-sigterm-exit",
        "exited-unless-stopped",
        "exited-on-failure-retries-exhausted",
        "exited-on-failure-exit-0",
        "exited-3-no-policy",
        "exited-139-segfault",
        "exited-143-sigterm",
        "exited-137-sigkill-after-timeout",
        "exited-143-on-failure",
        "exited-3-empty-policy",
        "exited-0-no-policy",
    ],
)
def test_docker_container_rating_follows_spec_table(fields, status, category, reason):
    got_status, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(**fields)))
    assert got_status == status
    [row] = _rows(metrics)
    assert (row["category"], row["reason"]) == (category, reason)


# Docker 29.8.1 (API 1.56), probed 2026-10-17 with alpine containers: State.Status,
# ExitCode and OOMKilled as docker inspect showed them, Status as docker ps did.
# State.Error (not reported by the agent) held the runc message for the failed start
# and was empty for all others.
@pytest.mark.parametrize(
    ("container", "category", "reason"),
    [
        # docker run alpine /nonexistent-cmd: the first start fails, the container stays created
        (_ctr(state="created", status="Created", exit_code=127), "critical", "start_failed"),
        # docker create, never started
        (_ctr(state="created", status="Created", exit_code=0), "stopped", "created"),
        # docker run --init alpine sleep 1000; docker stop: tini forwards TERM -> 128+15
        (
            _ctr(state="exited", status="Exited (143) 17 seconds ago", exit_code=143),
            "stopped",
            "stopped",
        ),
        # docker run alpine sleep 1000 (PID 1 ignores TERM); docker stop kills it after 10 s
        (
            _ctr(state="exited", status="Exited (137) 7 seconds ago", exit_code=137),
            "stopped",
            "stopped",
        ),
        # docker run --restart always --init alpine sleep 1000; docker stop
        (
            _ctr(
                state="exited",
                status="Exited (143) 6 seconds ago",
                exit_code=143,
                restart_policy="always",
            ),
            "stopped",
            "stopped",
        ),
        # docker run alpine sh -c 'exit 3'
        (
            _ctr(state="exited", status="Exited (3) 19 seconds ago", exit_code=3),
            "critical",
            "exit:3",
        ),
    ],
    ids=["failed-start", "never-started", "sigterm", "sigkill", "always-sigterm", "exit-3"],
)
def test_docker_29_probe_containers(container, category, reason):
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(container))
    [row] = _rows(metrics)
    assert (row["category"], row["reason"]) == (category, reason)


def test_docker_detail_row_carries_id_exit_code_and_restart_count():
    _, _, metrics = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(name="db", state="exited", exit_code=3, restart_count=4))
    )
    assert metrics["_details"]["available"] is True
    assert metrics["_details"]["error"] is None
    assert _rows(metrics) == [
        {
            "id": "abc123def456",
            "name": "db",
            "image": "nginx:1.27",
            "state": "exited",
            "category": "critical",
            "reason": "exit:3",
            "exit_code": 3,
            "restart_count": 4,
        }
    ]


def test_docker_rising_restart_count_is_warning():
    prev = {"containers": [{"id": "abc123def456", "restart_count": 2}]}
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(restart_count=3)), prev)
    assert status == "warning"
    assert "web" in msg and "restarted" in msg
    [row] = _rows(metrics)
    assert (row["category"], row["reason"], row["restart_count"]) == ("warning", "restarted", 3)


@pytest.mark.parametrize(
    "prev",
    [
        None,  # first evaluation, nothing to compare
        {"containers": [{"id": "abc123def456", "restart_count": 3}]},  # unchanged
        {"containers": [{"id": "abc123def456", "restart_count": 5}]},  # reset by a manual start
        {"containers": [{"id": "ffffffffffff", "restart_count": 0}]},  # another container
        {"containers": [{"name": "web", "state": "running", "category": "ok"}]},  # pre-R-0419
        {"available": False, "error": "timeout", "containers": []},  # last push unavailable
    ],
    ids=["no-prev", "unchanged", "reset", "other-id", "old-details", "prev-unavailable"],
)
def test_docker_restart_count_without_rise_stays_ok(prev):
    status, _, _ = DockerHealthChecker().evaluate({}, _docker(_ctr(restart_count=3)), prev)
    assert status == "ok"


def test_docker_unhealthy_wins_over_restart_as_reason():
    prev = {"containers": [{"id": "abc123def456", "restart_count": 0}]}
    _, _, metrics = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(health="unhealthy", restart_count=1)), prev
    )
    assert _rows(metrics)[0]["reason"] == "unhealthy"


def test_docker_previous_values_skip_malformed_entries():
    # A malformed entry must not make evaluate raise (the push path then drops the check and
    # its state stands still); the valid previous value still counts (R-0459).
    prev = {
        "containers": [
            {"id": ["a"]},
            "no-dict",
            {"id": "abc123def456", "restart_count": 1},
        ]
    }
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(restart_count=2)), prev)
    assert status == "warning"
    assert _rows(metrics)[0]["reason"] == "restarted"

    # A containers value that is no list has no previous values.
    status, _, _ = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(restart_count=2)), {"containers": 42}
    )
    assert status == "ok"


def test_docker_container_id_that_is_no_string_has_no_previous_value():
    prev = {"containers": [{"id": "abc123def456", "restart_count": 0}]}
    status, _, metrics = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(id=["abc123def456"], restart_count=3)), prev
    )
    assert status == "ok"
    assert _rows(metrics)[0]["reason"] is None


def test_docker_container_without_name_falls_back_to_a_string_id_only():
    c = _ctr()
    del c["name"]
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert _rows(metrics)[0]["name"] == "abc123def456"

    # Any other ID gives the neutral "?" instead of failing at the ignore lookup.
    c["id"] = ["abc123def456"]
    status, _, metrics = DockerHealthChecker().evaluate({"ignore_containers": ["db"]}, _docker(c))
    assert status == "ok"
    assert _rows(metrics)[0]["name"] == "?"


# A broken or taken-over agent sends name, state and status of any JSON type (R-0507);
# only a string counts, anything else is treated like a missing or empty field.
@pytest.mark.parametrize("name", [["web"], {"web": 1}, 42], ids=["list", "dict", "int"])
def test_docker_name_that_is_no_string_falls_back_to_the_id(name):
    status, _, metrics = DockerHealthChecker().evaluate(
        {"ignore_containers": ["db"]}, _docker(_ctr(name=name))
    )
    assert status == "ok"
    assert _rows(metrics)[0]["name"] == "abc123def456"


def test_docker_state_that_is_no_string_is_unknown_state():
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(state=5)))
    assert status == "warning"
    assert msg == "Container warnings: web: unknown state '' (0 running, 0 stopped)"
    assert (_rows(metrics)[0]["state"], _rows(metrics)[0]["reason"]) == ("", "unknown_state")


def test_docker_old_agent_status_text_that_is_no_string_has_no_exit_code():
    c = _ctr(state="exited", status=5)
    del c["exit_code"]
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert status == "ok"
    row = _rows(metrics)[0]
    assert (row["category"], row["reason"], row["exit_code"]) == ("stopped", "stopped", None)


def test_docker_old_agent_status_text_that_is_no_string_is_not_unhealthy():
    c = _ctr(status=5)
    del c["health"]
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert status == "ok"
    assert (_rows(metrics)[0]["category"], _rows(metrics)[0]["reason"]) == ("ok", None)


# Name and state go into MonitorState.message, webhook and mail unchanged: only 500 characters
# of each, the ellipsis included, reach message and details (R-0508).
def test_docker_long_name_is_capped_in_message_and_details():
    status, msg, metrics = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(name="n" * 10_000, state="dead"))
    )
    name = "n" * 499 + "…"
    # The problem text is one entry of the message list, cut to 500 characters again (R-0517).
    entry = f"{name}: dead"[:499] + "…"
    assert status == "critical"
    assert msg == f"Container problems: {entry} (0 running, 0 stopped)"
    assert _rows(metrics)[0]["name"] == name


def test_docker_long_state_is_capped_in_message_and_details():
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(state="s" * 10_000)))
    state = "s" * 499 + "…"
    # The problem text is one entry of the message list, cut to 500 characters again (R-0517).
    entry = f"web: unknown state {state!r}"[:499] + "…"
    assert status == "warning"
    assert msg == f"Container warnings: {entry} (0 running, 0 stopped)"
    assert (_rows(metrics)[0]["state"], _rows(metrics)[0]["reason"]) == (state, "unknown_state")


def test_docker_ignore_compares_the_full_long_name():
    name = "i" * 600
    status, _, metrics = DockerHealthChecker().evaluate(
        {"ignore_containers": [name]}, _docker(_ctr(name=name, state="exited", exit_code=1))
    )
    assert status == "ok"
    assert _rows(metrics) == []


@pytest.mark.parametrize("code", ["daemon_unreachable", "timeout", "cli_failed", "parse_failed"])
def test_docker_unavailable_is_warning_without_containers(code):
    report = _docker(
        _ctr(name="stale"), available=False, error=code, error_message="docker info failed"
    )
    status, msg, metrics = DockerHealthChecker().evaluate({}, report)
    assert status == "warning"
    assert code in msg and "docker info failed" in msg
    assert metrics == {"_details": {"available": False, "error": code, "containers": []}}


def test_docker_error_with_available_true_is_still_unavailable():
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(error="parse_failed"))
    assert status == "warning"
    assert metrics["_details"] == {"available": False, "error": "parse_failed", "containers": []}


def test_docker_unavailable_with_alert_off_is_unknown_with_same_message():
    report = _docker(
        available=False, error="daemon_unreachable", error_message="docker info failed"
    )
    _, warn_msg, warn_metrics = DockerHealthChecker().evaluate({}, report)
    status, msg, metrics = DockerHealthChecker().evaluate({"alert_on_unavailable": False}, report)
    assert status == "unknown"
    assert msg == warn_msg
    assert metrics == warn_metrics


def test_docker_unavailable_alert_is_only_off_for_a_real_false():
    # StrictBool keeps strings out on the API path; should one slip through, "false" is
    # truthy and must not silence the alert.
    report = _docker(available=False, error="timeout")
    status, _, _ = DockerHealthChecker().evaluate({"alert_on_unavailable": "false"}, report)
    assert status == "warning"


def test_docker_block_missing_is_unknown_and_clears_containers():
    status, _, metrics = DockerHealthChecker().evaluate({}, {"resources": {}})
    assert status == "unknown"
    # Details, not None: the push path keeps stored details when a result has none,
    # and the desktop would go on showing the last container list.
    assert metrics == {"_details": {"containers": []}}


def test_docker_zero_containers_is_ok_with_empty_list():
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker())
    assert status == "ok"
    assert metrics["_details"] == {"available": True, "error": None, "containers": []}
    assert metrics["_objects"] == {"complete": True, "items": []}


def test_docker_caps_the_container_list():
    # Like the router's per-report arrays, only the first 500 containers are rated, so a
    # broken agent cannot flood the details and the message (R-0459).
    ids = [f"{i:012x}" for i in range(2000)]
    report = _docker(*(_ctr(id=cid, name=f"c{cid}") for cid in ids))
    status, _, metrics = DockerHealthChecker().evaluate({}, report)
    assert status == "ok"
    assert [row["id"] for row in _rows(metrics)] == ids[:500]
    assert metrics["docker_ok"] == 500


@pytest.mark.parametrize(
    "containers", ["abc", {"id": "abc123def456"}, 42], ids=["str", "dict", "int"]
)
def test_docker_containers_that_are_no_list_count_as_empty(containers):
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker(containers=containers))
    assert (status, msg) == ("ok", "No containers found")
    assert metrics["_details"] == {"available": True, "error": None, "containers": []}
    # Not the agent's list: what it held is not gone (R-1559).
    assert metrics["_objects"] == {"complete": False, "items": []}


def test_docker_container_that_is_no_object_is_skipped():
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker("x", _ctr()))
    assert (status, msg) == ("ok", "All 1 containers running")
    assert [row["id"] for row in _rows(metrics)] == ["abc123def456"]


def test_docker_message_counts_running_stopped_and_problems():
    report = _docker(
        _ctr(id="000000000001", name="web"),
        _ctr(id="000000000002", name="api", health="unhealthy"),
        _ctr(id="000000000003", name="db", state="exited", exit_code=3),
        _ctr(id="000000000004", name="job", state="exited"),
        _ctr(id="000000000005", name="init", state="created"),
        _ctr(id="000000000006", name="cache", state="exited", exit_code=137, oom_killed=True),
        _ctr(id="000000000007", name="boot", state="created", exit_code=127),
    )
    status, msg, metrics = DockerHealthChecker().evaluate({}, report)
    assert status == "critical"
    assert "db: exited with code 3" in msg and "cache: OOM-killed" in msg
    assert "boot: failed to start" in msg
    assert "api: unhealthy" in msg
    assert "2 running, 2 stopped" in msg
    assert "web" not in msg and "job" not in msg
    assert (metrics["docker_ok"], metrics["docker_warning"], metrics["docker_critical"]) == (
        1,
        1,
        3,
    )


def test_docker_message_ok_names_stopped_containers_apart():
    report = _docker(
        _ctr(id="000000000001", name="web"),
        _ctr(id="000000000002", name="job", state="exited"),
    )
    status, msg, _ = DockerHealthChecker().evaluate({}, report)
    assert (status, msg) == ("ok", "1 running, 1 stopped")


def test_docker_message_all_running():
    report = _docker(_ctr(id="000000000001", name="web"), _ctr(id="000000000002", name="api"))
    status, msg, _ = DockerHealthChecker().evaluate({}, report)
    assert (status, msg) == ("ok", "All 2 containers running")


def test_docker_removing_counts_as_stopped():
    # Not in the spec table: `docker rm` of a stopped container, an operator action.
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(state="removing")))
    assert status == "ok"
    assert (_rows(metrics)[0]["category"], _rows(metrics)[0]["reason"]) == ("stopped", "stopped")


def test_docker_unknown_state_is_warning():
    # Not in the spec table: a state Docker does not document is surfaced, not rated ok.
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(state="frozen")))
    assert status == "warning"
    assert _rows(metrics)[0]["reason"] == "unknown_state"


@pytest.mark.parametrize(
    ("status_text", "status", "reason"),
    [
        ("Exited (3) 2 minutes ago", "critical", "exit:3"),
        ("Exited (0) 1 hour ago", "ok", "stopped"),
        ("Exited (137) 7 seconds ago", "ok", "stopped"),
    ],
)
def test_docker_old_agent_exit_code_from_status_text(status_text, status, reason):
    # Agents before R-0419 send no exit_code; docker ps prints it in the status text.
    c = _ctr(state="exited", status=status_text)
    del c["exit_code"]
    got, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert got == status
    assert _rows(metrics)[0]["reason"] == reason


@pytest.mark.parametrize("digits", [11, 5000])
def test_docker_status_text_exit_code_of_more_than_10_digits_counts_as_missing(digits):
    # No exit code has that many digits: a longer one (a broken agent) counts as missing
    # instead of failing the evaluation, int() refuses more than 4300 digits (R-0517).
    c = _ctr(state="exited", status=f"Exited ({'9' * digits}) 1 second ago")
    del c["exit_code"]
    result = DockerHealthChecker().evaluate({}, _docker(c))
    del c["status"]
    assert result == DockerHealthChecker().evaluate({}, _docker(c))
    assert _rows(result[2])[0]["exit_code"] is None


def test_docker_status_text_exit_code_of_10_digits_is_read():
    c = _ctr(state="exited", status="Exited (9999999999) 1 second ago")
    del c["exit_code"]
    status, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert (status, _rows(metrics)[0]["exit_code"]) == ("critical", 9_999_999_999)


def test_docker_unhealthy_is_warning():
    # Agent before R-0419: no health field, the ps status text carries it.
    r = {
        "docker": {
            "containers": [
                {
                    "name": "web",
                    "state": "running",
                    "status": "Up (unhealthy)",
                    "restart_policy": "no",
                }
            ]
        }
    }
    status, _, _ = DockerHealthChecker().evaluate({}, r)
    assert status == "warning"


def test_docker_ignored_container_is_skipped():
    r = _docker(_ctr(name="watchtower", state="exited", exit_code=1))
    assert DockerHealthChecker().evaluate({}, r)[0] == "critical"  # rated when not ignored
    status, _, metrics = DockerHealthChecker().evaluate({"ignore_containers": ["watchtower"]}, r)
    assert status == "ok"  # the only problem container is ignored
    assert _rows(metrics) == []


def _container_object(name, status, reason, ident=None):
    return {
        "kind": "container",
        "id": ident or name,
        "name": name,
        "status": status,
        "reason": reason,
        "stable": ident is not None,
    }


def test_docker_each_container_is_an_object_named_by_its_name():
    report = _docker(
        _ctr(),
        _ctr(id="c2", name="stopped-by-hand", state="exited", exit_code=143),
        _ctr(id="c3", name="never-started", state="created"),
        _ctr(id="c4", name="crashed", state="exited", exit_code=1),
        _ctr(id="c5", name="oom", state="exited", exit_code=137, oom_killed=True),
        _ctr(id="c6", name="sick", health="unhealthy"),
    )
    status, _, metrics = DockerHealthChecker().evaluate({}, report)
    assert status == "critical"
    # A container stopped on purpose is ok (ADR 0004 §6.3); a problem is the message's text.
    assert _object_result(metrics) == (
        True,
        [
            _container_object("web", "ok", "Running"),
            _container_object("stopped-by-hand", "ok", "Stopped"),
            _container_object("never-started", "ok", "Not started"),
            _container_object("crashed", "critical", "exited with code 1"),
            _container_object("oom", "critical", "OOM-killed"),
            _container_object("sick", "warning", "unhealthy"),
        ],
    )


def test_docker_a_restarted_container_is_a_warning_object():
    prev = {"containers": [{"id": "abc123def456", "restart_count": 1}]}
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(restart_count=2)), prev)
    assert _object_result(metrics)[1] == [_container_object("web", "warning", "restarted")]


def test_docker_an_ignored_container_is_an_object_marked_with_the_setting():
    watchtower = _ctr(id="c2", name="watchtower", state="exited", exit_code=1)
    checker = DockerHealthChecker()
    status, msg, metrics = checker.evaluate(
        {"ignore_containers": ["watchtower"]}, _docker(_ctr(), watchtower)
    )
    assert _object_result(metrics) == (
        True,
        [
            _container_object("web", "ok", "Running"),
            _excluded(_container_object("watchtower", NOT_COLLECTED, ""), "ignore_containers"),
        ],
    )
    # Check, message and details stay as they are without the container: it is not rated.
    alone = checker.evaluate({}, _docker(_ctr()))
    assert (status, msg, metrics["_details"]) == (alone[0], alone[1], alone[2]["_details"])


def test_docker_container_with_an_empty_name_is_an_object_named_by_a_question_mark():
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(name="")))
    assert _object_result(metrics)[1] == [_container_object("?", "ok", "Running")]


def test_docker_a_compose_container_is_keyed_by_project_service_and_number():
    # ADR 0004 §4: the key outlives a recreation, which gives the container a new ID and
    # may give it a new name; the name stays what the object shows.
    c = _ctr(name="shop-web-2", compose_project="shop", compose_service="web", compose_number=2)
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert _object_result(metrics)[1] == [
        _container_object("shop-web-2", "ok", "Running", ident="shop/web/2")
    ]


@pytest.mark.parametrize(
    "compose",
    [
        pytest.param({"compose_project": "shop", "compose_service": "web"}, id="no-number"),
        pytest.param(
            {"compose_project": "shop", "compose_service": "web", "compose_number": 0}, id="zero"
        ),
        pytest.param(
            {"compose_project": "shop", "compose_service": "web", "compose_number": "2"},
            id="number-as-text",
        ),
        pytest.param({"compose_service": "web", "compose_number": 2}, id="no-project"),
        pytest.param(
            {"compose_project": "shop", "compose_service": "", "compose_number": 2},
            id="empty-service",
        ),
        # The parts are joined with "/": a part with one would no longer split back (R-1663).
        pytest.param(
            {"compose_project": "a/b", "compose_service": "web", "compose_number": 2},
            id="slash-in-project",
        ),
        pytest.param(
            {"compose_project": "shop", "compose_service": "b/web", "compose_number": 2},
            id="slash-in-service",
        ),
    ],
)
def test_docker_without_the_whole_compose_identity_the_key_stays_the_name(compose):
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(**compose)))
    assert _object_result(metrics)[1] == [_container_object("web", "ok", "Running")]


def _numbered(i):
    return _ctr(id=f"{i:012x}", name=f"c{i}")


@pytest.mark.parametrize(
    ("containers", "complete"),
    [
        pytest.param([_numbered(i) for i in range(500)], True, id="500"),
        pytest.param([_numbered(i) for i in range(501)], False, id="501"),
        pytest.param(["x", _ctr()], False, id="no-object"),
    ],
)
def test_docker_container_objects_are_complete_only_for_the_whole_list(containers, complete):
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(*containers))
    assert _object_result(metrics)[0] is complete


def test_docker_without_container_data_names_no_objects():
    # No block or an outage says nothing about the containers: they keep their state.
    for report in ({"resources": {}}, _docker(available=False, error="timeout")):
        assert "_objects" not in DockerHealthChecker().evaluate({}, report)[2]


# --- Outage branch of the ZFS and Docker (R-0472) and the Proxmox checker (R-0492) ---
# Only the agent's codes and a capped error_message reach the message, which goes unchanged
# into MonitorState.message, webhook and mail; available is down only as a JSON false.
def _outage_case(kind, **block):
    """(checker, report with one healthy pool, container or VM, message prefix, list key)."""
    if kind == "zfs":
        return ZfsHealthChecker(), _zfs(_pool(), **block), "ZFS unavailable", "pools"
    if kind == "proxmox":
        # Backed up an hour ago: ok at the default of 26 hours.
        vm = {"vmid": 100, "status": "running", "last_backup_ts": time.time() - 3600}
        return ProxmoxBackupChecker(), _proxmox(vm, **block), "Proxmox unavailable", "vms"
    return DockerHealthChecker(), _docker(_ctr(), **block), "Docker unavailable", "containers"


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("zfs", "disk_full"),
        ("zfs", "x" * 300),
        ("zfs", "daemon_unreachable"),
        ("zfs", ["timeout"]),
        ("docker", "disk_full"),
        ("docker", "x" * 300),
        ("docker", ["timeout"]),
        ("proxmox", "disk_full"),
        ("proxmox", "x" * 300),
        ("proxmox", "daemon_unreachable"),
        ("proxmox", ["timeout"]),
    ],
    ids=[
        "zfs-disk_full",
        "zfs-300-chars",
        "zfs-docker-code",
        "zfs-list",
        "docker-disk_full",
        "docker-300-chars",
        "docker-list",
        "proxmox-disk_full",
        "proxmox-300-chars",
        "proxmox-docker-code",
        "proxmox-list",
    ],
)
def test_unknown_error_code_is_an_outage_without_code(kind, error):
    checker, report, prefix, key = _outage_case(kind, available=False, error=error)
    status, msg, metrics = checker.evaluate({}, report)
    assert status == "warning"
    assert msg == prefix
    assert metrics == {"_details": {"available": False, "error": None, key: []}}


@pytest.mark.parametrize("kind", ["zfs", "docker", "proxmox"])
def test_error_message_is_capped(kind):
    checker, report, prefix, _ = _outage_case(
        kind, available=False, error="timeout", error_message="y" * 10_000
    )
    _, msg, _ = checker.evaluate({}, report)
    # 500 characters of agent text, the ellipsis included.
    assert msg == f"{prefix} (timeout): " + "y" * 499 + "…"


@pytest.mark.parametrize("kind", ["zfs", "docker", "proxmox"])
@pytest.mark.parametrize("error_message", [42, ["zpool list failed"]], ids=["int", "list"])
def test_error_message_that_is_no_string_is_left_out(kind, error_message):
    checker, report, prefix, _ = _outage_case(
        kind, available=False, error="timeout", error_message=error_message
    )
    status, msg, _ = checker.evaluate({}, report)
    assert status == "warning"
    assert msg == f"{prefix} (timeout)"


@pytest.mark.parametrize("kind", ["zfs", "docker", "proxmox"])
@pytest.mark.parametrize("available", ["false", 0, None], ids=["str-false", "zero", "null"])
def test_available_is_down_only_as_a_real_false(monkeypatch, kind, available):
    # One clock for both reports: the details name the time of the last backup.
    monkeypatch.setattr(time, "time", lambda: _NOW)
    checker, healthy, _, _ = _outage_case(kind, available=True)
    checker, report, _, _ = _outage_case(kind, available=available)
    assert checker.evaluate({}, report) == checker.evaluate({}, healthy)
    assert checker.evaluate({}, report)[0] == "ok"


# --- Malformed blocks and lists from a broken agent (R-0486) ---
_PLUGIN_CHECKERS = {
    "proxmox": ProxmoxBackupChecker,
    "zfs": ZfsHealthChecker,
    "docker": DockerHealthChecker,
}


@pytest.mark.parametrize("block", [[{}], "x", 1], ids=["list", "str", "int"])
@pytest.mark.parametrize("kind", ["proxmox", "zfs", "docker"])
def test_plugin_block_that_is_no_object_counts_as_missing(kind, block):
    checker = _PLUGIN_CHECKERS[kind]()
    result = checker.evaluate({}, {kind: block})
    assert result == checker.evaluate({}, {"resources": {}})
    assert result[0] == "unknown"


def test_plugin_list_is_capped_before_entries_that_are_no_object_are_skipped():
    # The cap bounds the work on a flooded list, so it counts every entry: a valid
    # container behind 500 junk entries is not rated.
    report = _docker(*(["x"] * 500), _ctr())
    assert DockerHealthChecker().evaluate({}, report)[:2] == ("ok", "No containers found")


# --- Fields of the wrong JSON type in an entry (R-0517) ---
# What a broken or hijacked agent can put where a number belongs. A regular agent sends numbers
# (apps/agent/internal/monitor/plugins.go); before R-0517 most of these raised in evaluate (the
# push path then leaves the check's state as it was) or went raw into status and message. A field
# that is no JSON number counts as missing: the result equals the one without the field.
_NOW = 1_000_000.0
_BIG_INT = 10**400  # beyond float range: math.isfinite raises OverflowError on it
_NOT_NUMBERS = [
    pytest.param("abc", id="str"),
    pytest.param([1], id="list"),
    pytest.param({}, id="dict"),
    pytest.param(True, id="bool"),
    pytest.param(None, id="null"),
    pytest.param(math.nan, id="nan"),
    pytest.param(math.inf, id="inf"),
    pytest.param(-math.inf, id="-inf"),
    pytest.param(_BIG_INT, id="int-400-digits"),
]
_VM = {"vmid": 100, "name": "web", "type": "qemu", "status": "running", "last_backup_ts": _NOW}
_RESTART_PREV = {"containers": [{"id": "abc123def456", "restart_count": 0}]}

# (kind, entry with a valid value, field, the value as a numeric string, previous details,
# (status, message) without the field)
_NUMBER_FIELDS = [
    pytest.param(
        "proxmox",
        _VM,
        "last_backup_ts",
        str(_NOW),
        None,
        ("critical", "No backup: QEMU 100 (web)"),
        id="last_backup_ts",
    ),
    pytest.param(
        "proxmox",
        {**_VM, "last_backup_ts": None},
        "vmid",
        "100",
        None,
        ("critical", "No backup: QEMU None (web)"),
        id="vmid",
    ),
    pytest.param(
        "zfs",
        _pool(capacity_percent=95),
        "capacity_percent",
        "85",
        None,
        ("ok", "All pools ONLINE: tank 0%"),
        id="capacity_percent",
    ),
    pytest.param(
        "docker",
        _ctr(state="exited", status="Exited (137) 7 seconds ago", exit_code=137),
        "exit_code",
        "137",
        None,
        ("ok", "0 running, 1 stopped"),
        id="exit_code-exited",
    ),
    pytest.param(
        "docker",
        _ctr(state="created", status="Created", exit_code=127),
        "exit_code",
        "137",
        None,
        ("ok", "0 running, 1 stopped"),
        id="exit_code-created",
    ),
    pytest.param(
        "docker",
        _ctr(restart_count=1),
        "restart_count",
        "85",
        _RESTART_PREV,
        ("ok", "All 1 containers running"),
        id="restart_count",
    ),
]
# The agent sends these as Go ints: a fraction is no VM ID, exit code or restart count either.
_WHOLE_NUMBER_FIELDS = [
    p for p in _NUMBER_FIELDS if p.id not in ("last_backup_ts", "capacity_percent")
]
_FIELD_ARGS = ("kind", "entry", "field", "numeric", "prev", "missing")


def _rate(kind, entry, prev=None):
    if kind == "proxmox":
        return ProxmoxBackupChecker().evaluate({}, {"proxmox": {"vms": [entry]}})
    if kind == "zfs":
        return ZfsHealthChecker().evaluate({}, _zfs(entry))
    return DockerHealthChecker().evaluate({}, _docker(entry), prev)


def _without(entry, field):
    return {key: value for key, value in entry.items() if key != field}


@pytest.mark.parametrize("value", _NOT_NUMBERS)
@pytest.mark.parametrize(_FIELD_ARGS, _NUMBER_FIELDS)
def test_a_number_field_that_is_no_json_number_counts_as_missing(
    monkeypatch, kind, entry, field, numeric, prev, missing, value
):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    without = _rate(kind, _without(entry, field), prev)
    assert without[:2] == missing
    assert _rate(kind, {**entry, field: value}, prev) == without


@pytest.mark.parametrize(_FIELD_ARGS, _NUMBER_FIELDS)
def test_a_numeric_string_counts_as_missing(
    monkeypatch, kind, entry, field, numeric, prev, missing
):
    # Unlike the metric path (_num in routers/agent.py), a checker reads no numeric strings.
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    assert _rate(kind, {**entry, field: numeric}, prev) == _rate(kind, _without(entry, field), prev)


@pytest.mark.parametrize(_FIELD_ARGS, _WHOLE_NUMBER_FIELDS)
def test_a_fraction_counts_as_missing_where_a_whole_number_belongs(
    kind, entry, field, numeric, prev, missing
):
    assert _rate(kind, {**entry, field: 3.5}, prev) == _rate(kind, _without(entry, field), prev)


@pytest.mark.parametrize("vm_type", [5, [1], {}, None], ids=["int", "list", "dict", "null"])
def test_proxmox_type_that_is_no_string_counts_as_missing(vm_type):
    vm = {**_VM, "last_backup_ts": None}
    result = _rate("proxmox", {**vm, "type": vm_type})
    assert result == _rate("proxmox", _without(vm, "type"))
    assert result[:2] == ("critical", "No backup: VM 100 (web)")
    assert result[2]["_details"]["vms"][0]["type"] == "vm"


def test_zfs_unreadable_capacity_is_0_and_the_health_still_counts():
    report = _zfs(_pool(health="DEGRADED", capacity_percent="85"))
    status, msg, metrics = ZfsHealthChecker().evaluate({}, report)
    assert (status, msg) == ("critical", "tank: DEGRADED")
    assert metrics["zfs_capacity_tank"] == 0
    assert metrics["_details"]["pools"] == [
        {"name": "tank", "health": "DEGRADED", "capacityPercent": 0}
    ]


def test_docker_long_exit_code_string_stays_out_of_the_message():
    # The status text still carries the exit code, as for an agent before R-0419.
    c = _ctr(state="exited", status="Exited (1) 5 seconds ago", exit_code="x" * 10_000)
    status, msg, metrics = DockerHealthChecker().evaluate({}, _docker(c))
    assert status == "critical"
    assert msg == "Container problems: web: exited with code 1 (0 running, 0 stopped)"
    assert _rows(metrics)[0]["exit_code"] == 1


# --- Text fields of an entry in message and _details ---
# _details goes as it is into the answers of GET /status and GET /checks, which the desktop
# reads as a whole: a 400-digit integer there is no number every JSON reader takes. A text from
# the report goes into message and _details only as a string, on one line and cut to 500
# characters by cap_agent_text; anything else counts as missing, with the default.
_LONG_TEXT = "line\n" * 2000  # 10 000 characters
_LONG_SHOWN = ("line " * 2000)[:499] + "\u2026"
_NOT_TEXTS = [
    pytest.param(_BIG_INT, id="int-400-digits"),
    pytest.param([1], id="list"),
    pytest.param({"a": 1}, id="dict"),
]
_MISSING_BACKUP = {**_VM, "last_backup_ts": None}  # the label goes into the message
# (kind, entry with a regular value, field, the field's value in _details without it)
_TEXT_FIELDS = [
    pytest.param("docker", _ctr(), "id", None, id="docker-id"),
    pytest.param("docker", _ctr(), "image", "", id="docker-image"),
    pytest.param("proxmox", _MISSING_BACKUP, "name", "?", id="proxmox-name"),
    pytest.param("proxmox", _MISSING_BACKUP, "type", "vm", id="proxmox-type"),
    pytest.param("zfs", _pool(), "name", "?", id="zfs-name"),
    pytest.param("zfs", _pool(health="DEGRADED"), "name", "?", id="zfs-name-degraded"),
    pytest.param("zfs", _pool(), "health", "UNKNOWN", id="zfs-health"),
]
_TEXT_ARGS = ("kind", "entry", "field", "default")
_DETAIL_LISTS = {"proxmox": "vms", "zfs": "pools", "docker": "containers"}


def _detail_row(kind, metrics):
    [row] = metrics["_details"][_DETAIL_LISTS[kind]]
    return row


@pytest.mark.parametrize("value", _NOT_TEXTS)
@pytest.mark.parametrize(_TEXT_ARGS, _TEXT_FIELDS)
def test_a_text_field_that_is_no_string_counts_as_missing(
    monkeypatch, kind, entry, field, default, value
):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    status, msg, metrics = _rate(kind, {**entry, field: value})
    without = _rate(kind, _without(entry, field))
    # The ZFS metric name still reads the raw name, so only message and _details are compared.
    assert (status, msg, metrics["_details"]) == (without[0], without[1], without[2]["_details"])
    assert _detail_row(kind, metrics)[field] == default
    assert_every_reader_reads(metrics["_details"])


@pytest.mark.parametrize(_TEXT_ARGS, _TEXT_FIELDS)
def test_a_long_text_field_goes_into_details_on_one_line_of_500_characters(
    monkeypatch, kind, entry, field, default
):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    status, msg, metrics = _rate(kind, {**entry, field: _LONG_TEXT})
    assert _detail_row(kind, metrics)[field] == _LONG_SHOWN
    assert status == _rate(kind, entry)[0]
    assert msg.isprintable()  # no control character, no line or paragraph separator
    assert_every_reader_reads(metrics["_details"])


def test_proxmox_detail_rows_of_a_regular_report(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    ct = {**_VM, "vmid": 101, "name": "ct", "type": "lxc", "last_backup_ts": _NOW - 30 * 3600}
    status, msg, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(_VM, ct))
    assert (status, msg) == ("warning", "Outdated backups: LXC 101 (ct): 30h old")
    assert metrics["_details"] == {
        "available": True,
        "error": None,
        "vms": [
            {
                "vmid": 100,
                "name": "web",
                "type": "qemu",
                "lastBackupTs": _VM["last_backup_ts"],
                "backupStatus": "ok",
                "ageHours": None,
            },
            {
                "vmid": 101,
                "name": "ct",
                "type": "lxc",
                "lastBackupTs": _NOW - 30 * 3600,
                "backupStatus": "outdated",
                "ageHours": 30,
            },
        ],
        "unrated": [],
    }
    assert_every_reader_reads(metrics["_details"])


def test_proxmox_guests_left_out_are_unrated_rows_with_their_reason(monkeypatch):
    # R-1534: a list of their own, because a desktop up to 0.48.x reads a row in vms with an
    # unknown state as "ok". They count in metrics of their own and never alert.
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    old = _NOW - 30 * 3600
    excluded = {**_VM, **_GUEST_FIELDS, "vmid": 101, "name": "old", "last_backup_ts": old}
    stopped = {"vmid": 102, "name": "off", "type": "lxc", "status": "stopped"}
    # Excluded and stopped: the exclusion is the reason, as in its object.
    both = {**excluded, "vmid": 103, "status": "stopped", "last_backup_ts": None}
    config = {"exclude_vmids": [101, 103]}
    status, msg, metrics = ProxmoxBackupChecker().evaluate(
        config, _proxmox(_VM, excluded, stopped, both)
    )
    alone = ProxmoxBackupChecker().evaluate(config, _proxmox(_VM))
    assert (status, msg) == (alone[0], alone[1]) == ("ok", "All 1 VMs/CTs have up-to-date backups")
    assert metrics["_details"]["vms"] == alone[2]["_details"]["vms"]
    assert metrics["_details"]["unrated"] == [
        {
            "vmid": 101,
            "name": "old",
            "type": "qemu",
            "lastBackupTs": old,
            **_GUEST_SHOWN,
            "reason": "excluded",
        },
        {"vmid": 102, "name": "off", "type": "lxc", "lastBackupTs": None, "reason": "stopped"},
        {
            "vmid": 103,
            "name": "old",
            "type": "qemu",
            "lastBackupTs": None,
            **_GUEST_SHOWN,
            "reason": "excluded",
        },
    ]
    counts = {key: value for key, value in metrics.items() if key.startswith("proxmox_backup_")}
    assert counts == {
        "proxmox_backup_ok": 1,
        "proxmox_backup_missing": 0,
        "proxmox_backup_outdated": 0,
        "proxmox_backup_excluded": 2,
        "proxmox_backup_stopped": 1,
    }
    assert_every_reader_reads(metrics["_details"])


def test_regular_docker_and_zfs_details_are_read_by_every_reader():
    _, _, docker = DockerHealthChecker().evaluate({}, _docker(_ctr(state="exited", exit_code=3)))
    _, _, zfs = ZfsHealthChecker().evaluate({}, _zfs(_pool(), _pool("backup", "DEGRADED", 55.5)))
    assert_every_reader_reads(docker["_details"])
    assert_every_reader_reads(zfs["_details"])


@pytest.mark.parametrize(
    "cid", ["c" * 500, "c" * 600, "a\nb"], ids=["500-chars", "600-chars", "line-break"]
)
def test_docker_restart_count_finds_the_previous_value_of_the_id_as_stored(cid):
    # The previous details carry the ID as _details shows it, so the lookup goes by that too.
    _, _, first = DockerHealthChecker().evaluate({}, _docker(_ctr(id=cid, restart_count=1)))
    status, msg, _ = DockerHealthChecker().evaluate(
        {}, _docker(_ctr(id=cid, restart_count=2)), first["_details"]
    )
    assert status == "warning" and "restarted" in msg


def test_docker_id_of_up_to_500_characters_stays_as_it_is():
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(_ctr(id="c" * 500)))
    assert _rows(metrics)[0]["id"] == "c" * 500


# --- Details of the agent since arch-monitoring-ui-2 (R-1227) ---
# Compose project, ports and start time per container; storage, size, verification, jobs and the
# last vzdump error per guest; scrub, vdev errors and fragmentation per pool. They go into _details
# only, for the desktop: status, message (mail, webhook) and metrics stay as they are without them,
# and the exact detail tests above, those of an older agent, stay as they are. A field the checker
# cannot use is left out, as if the agent had not sent it.
_CONTAINER_FIELDS = {
    "compose_project": "mailcow",
    "compose_service": "postfix-mailcow",
    "ports": ["0.0.0.0:25->25/tcp", "[::]:25->25/tcp"],
    "started_at": 1_700_000_000,
}
_GUEST_JOB = {"id": "backup-a1b2c3d4-e5f6", "schedule": "21:00", "storage": "pbs-main"}
_GUEST_FIELDS = {
    "backup_storage": "pbs-main",
    "backup_size": 4_294_967_296,
    "backup_verify": "ok",
    "backup_jobs": [_GUEST_JOB],
    "backup_error": "job failed with err -5 - Input/output error",
    "backup_error_ts": 999_000,
}
_GUEST_SHOWN = {
    "backupStorage": "pbs-main",
    "backupSize": 4_294_967_296,
    "backupVerify": "ok",
    "backupJobs": [_GUEST_JOB],
    "backupError": "job failed with err -5 - Input/output error",
    "backupErrorTs": 999_000,
}
# A fresh scrub without errors and a vdev without errors: since R-1230 an old scrub and a vdev
# error rate the pool, since R-1570 scrub errors too (test_zfs_rates_*), which these tests of the
# details alone must not see.
_POOL_FIELDS = {
    "fragmentation_percent": 12,
    "scrub": {"state": "FINISHED", "errors": 0, "end": 990_000},
    "vdev_errors": [{"name": "da0", "read": 0, "write": 0, "checksum": 0}],
}
_POOL_SHOWN = {
    "fragmentationPercent": 12,
    "scrub": {"state": "FINISHED", "errors": 0, "end": 990_000},
    "vdevErrors": [{"name": "da0", "read": 0, "write": 0, "checksum": 0}],
}
_PLAIN = {"docker": _ctr(), "proxmox": _VM, "zfs": _pool()}
_NEW_FIELDS = {"docker": _CONTAINER_FIELDS, "proxmox": _GUEST_FIELDS, "zfs": _POOL_FIELDS}


def _without_details(metrics):
    return {key: value for key, value in metrics.items() if key != "_details"}


# Since R-1560 two of the new fields show in the object as well: the compose project as an
# attribute, and the pool's details give its vdev error count as a metric.
_NEW_VALUES = {
    "docker": ("attributes", {"key": "compose_project", "value": "mailcow"}),
    "proxmox": None,
    "zfs": ("metrics", {"key": "errors", "value": 0, "warn": 1, "status": "ok"}),
}


def _with_new_values(kind, metrics):
    """metrics with the object values the new fields of kind add."""
    if _NEW_VALUES[kind] is None:
        return metrics
    field, value = _NEW_VALUES[kind]
    items = [{**item, field: [*item[field], value]} for item in metrics["_objects"]["items"]]
    return {**metrics, "_objects": {**metrics["_objects"], "items": items}}


def _new_row(kind, **fields):
    """The detail row of the regular entry of kind with fields in place of the new ones."""
    return _detail_row(kind, _rate(kind, {**_PLAIN[kind], **fields})[2])


@pytest.mark.parametrize(
    ("kind", "entry", "shown"),
    [
        pytest.param("docker", _ctr(), _CONTAINER_FIELDS, id="docker-running"),
        pytest.param(
            "docker",
            _ctr(state="exited", status="Exited (3) 1 minute ago", exit_code=3),
            _CONTAINER_FIELDS,
            id="docker-crashed",
        ),
        pytest.param("proxmox", _VM, _GUEST_SHOWN, id="proxmox-ok"),
        pytest.param("proxmox", _MISSING_BACKUP, _GUEST_SHOWN, id="proxmox-missing"),
        pytest.param("zfs", _pool(), _POOL_SHOWN, id="zfs-ok"),
        pytest.param(
            "zfs", _pool(health="DEGRADED", capacity_percent=95), _POOL_SHOWN, id="zfs-degraded"
        ),
    ],
)
def test_the_new_fields_go_into_details_only(monkeypatch, kind, entry, shown):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    status, msg, metrics = _rate(kind, {**entry, **_NEW_FIELDS[kind]})
    plain_status, plain_msg, plain = _rate(kind, entry)
    assert (status, msg) == (plain_status, plain_msg)
    assert _without_details(metrics) == _without_details(_with_new_values(kind, plain))
    expected_row = {**_detail_row(kind, plain), **shown}
    assert metrics["_details"] == {**plain["_details"], _DETAIL_LISTS[kind]: [expected_row]}
    assert_every_reader_reads(metrics["_details"])


_SCRUBS_WITHOUT_STATE_OR_ERRORS = [
    "FINISHED",
    ["FINISHED"],
    {"state": "RESILVERING", "errors": 0},
    {"state": "finished", "errors": 0},
    {"state": ["FINISHED"], "errors": 0},
    {"state": {"FINISHED": 1}, "errors": 0},
    {"state": "FINISHED"},
    {"state": "FINISHED", "errors": -1},
    {"state": "FINISHED", "errors": "0"},
    {"state": "FINISHED", "errors": 0.5},
    {"state": "FINISHED", "errors": True},
    {"state": "FINISHED", "errors": _BIG_INT},
]
_VDEV = {"name": "da0", "read": 1, "write": 0, "checksum": 0}
_VDEV_LISTS_WITHOUT_COUNTERS = [
    "da0",
    _VDEV,
    [],
    [42, "da0"],
    [{**_VDEV, "read": -1}],
    [{**_VDEV, "write": "1"}],
    [{**_VDEV, "checksum": 1.5}],
    [{**_VDEV, "read": True}],
    [{**_VDEV, "write": math.nan}],
    [_without(_VDEV, "checksum")],
]
# (kind, field, values the checker cannot use)
_UNUSABLE = [
    ("docker", "compose_project", ["", 42, ["mailcow"], None]),
    ("docker", "compose_service", ["", 42, ["postfix"], None]),
    ("docker", "ports", ["0.0.0.0:80->80/tcp", {"80/tcp": 1}, [], [42, None, ""]]),
    ("docker", "started_at", [0, -1, 1.5, "1700000000", True, math.nan, _BIG_INT]),
    ("proxmox", "backup_storage", ["", 42, ["pbs-main"]]),
    ("proxmox", "backup_size", [0, -1, 1.5, "4096", True, math.inf, _BIG_INT]),
    ("proxmox", "backup_verify", ["", "OK", "ok\n", "ok ", "1ok", "o" * 33, 42, ["ok"]]),
    ("proxmox", "backup_jobs", ["backup-1", {"id": "backup-1"}, 42, None]),
    ("proxmox", "backup_error", ["", 42, ["failed"]]),
    ("proxmox", "backup_error_ts", [0, -1, 1.5, "999000", True, math.nan]),
    ("zfs", "fragmentation_percent", [-1, 101, 12.5, "12", True, None]),
    ("zfs", "scrub", _SCRUBS_WITHOUT_STATE_OR_ERRORS),
    ("zfs", "vdev_errors", _VDEV_LISTS_WITHOUT_COUNTERS),
]


@pytest.mark.parametrize(
    ("kind", "field", "value"),
    [
        pytest.param(kind, field, value, id=f"{field}-{n}")
        for kind, field, values in _UNUSABLE
        for n, value in enumerate(values)
    ],
)
def test_a_new_field_the_checker_cannot_use_is_left_out(monkeypatch, kind, field, value):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    entry = {**_PLAIN[kind], **_NEW_FIELDS[kind]}
    status, msg, metrics = _rate(kind, {**entry, field: value})
    assert (status, msg, metrics) == _rate(kind, _without(entry, field))
    assert_every_reader_reads(metrics["_details"])


def test_the_smallest_and_largest_usable_values_are_kept():
    assert _new_row("docker", started_at=1)["started_at"] == 1
    guest = _new_row("proxmox", backup_size=1, backup_error="x", backup_error_ts=1)
    assert (guest["backupSize"], guest["backupErrorTs"]) == (1, 1)
    vdev = {"name": "da0", "read": 0, "write": 0, "checksum": 0}
    pool = _new_row(
        "zfs",
        fragmentation_percent=0,
        scrub={"state": "FINISHED", "errors": 0, "end": 1},
        vdev_errors=[vdev],
    )
    assert pool["fragmentationPercent"] == 0
    assert pool["scrub"] == {"state": "FINISHED", "errors": 0, "end": 1}
    assert pool["vdevErrors"] == [vdev]
    assert _new_row("zfs", fragmentation_percent=100)["fragmentationPercent"] == 100
    assert _new_row("proxmox", backup_verify="a" + "z" * 31)["backupVerify"] == "a" + "z" * 31


@pytest.mark.parametrize("state", ["SCANNING", "PAUSED", "FINISHED", "CANCELED"])
def test_every_scrub_state_of_the_agent_is_kept(state):
    scrub = {"state": state, "errors": 0}
    assert _new_row("zfs", scrub=scrub)["scrub"] == scrub


@pytest.mark.parametrize("end", [0, -1, 1.5, "990000", True, None, _BIG_INT])
def test_a_scrub_end_that_is_no_time_leaves_only_the_end_out(end):
    scrub = {"state": "CANCELED", "errors": 2, "end": end}
    assert _new_row("zfs", scrub=scrub)["scrub"] == {"state": "CANCELED", "errors": 2}


def test_a_backup_error_time_counts_only_with_an_error():
    guest = _detail_row("proxmox", _rate("proxmox", {**_VM, "backup_error_ts": 999_000})[2])
    assert "backupErrorTs" not in guest and "backupError" not in guest


def test_backup_jobs_keep_only_id_schedule_and_storage():
    jobs = [
        {**_GUEST_JOB, "mailto": "root@example.org", "comment": "nightly", "notes-template": "x"},
        {"id": 42, "schedule": ["21:00"], "storage": ""},
        "backup-2",
        {"id": "backup-3"},
    ]
    shown = _new_row("proxmox", backup_jobs=jobs)["backupJobs"]
    assert shown == [_GUEST_JOB, {}, {"id": "backup-3"}]


def test_an_empty_job_list_stays_the_word_that_no_job_covers_the_guest():
    assert _new_row("proxmox", backup_jobs=[])["backupJobs"] == []


def test_the_detail_lists_keep_the_agent_limits():
    ports = [f"0.0.0.0:{port}->{port}/tcp" for port in range(1, 101)]
    jobs = [{"id": f"backup-{n}"} for n in range(100)]
    vdevs = [{**_VDEV, "name": f"da{n}"} for n in range(100)]
    assert _new_row("docker", ports=ports)["ports"] == ports[:64]
    assert _new_row("proxmox", backup_jobs=jobs)["backupJobs"] == jobs[:64]
    assert _new_row("zfs", vdev_errors=vdevs)["vdevErrors"] == vdevs[:32]


def test_the_limits_count_unusable_entries_too():
    # A broken entry takes its place in the limit instead of letting a later one move up.
    assert "ports" not in _new_row("docker", ports=[42] * 64 + ["0.0.0.0:80->80/tcp"])
    jobs = [{"id": 42}] * 64 + [{"id": "backup-1"}]
    assert _new_row("proxmox", backup_jobs=jobs)["backupJobs"] == [{}] * 64
    # Entries that are no object take a place too, as the unusable ports do.
    assert _new_row("proxmox", backup_jobs=[42] * 64 + [{"id": "backup-1"}])["backupJobs"] == []
    assert "vdevErrors" not in _new_row("zfs", vdev_errors=[42] * 32 + [_VDEV])
    vdevs = [{**_VDEV, "read": -1}] * 32 + [_VDEV]
    assert "vdevErrors" not in _new_row("zfs", vdev_errors=vdevs)


def test_a_vdev_list_keeps_its_usable_entries_in_order():
    vdevs = [{**_VDEV, "name": "da1"}, {**_VDEV, "read": "1"}, 42, {**_VDEV, "name": "da2"}]
    shown = _new_row("zfs", vdev_errors=vdevs)["vdevErrors"]
    assert [vdev["name"] for vdev in shown] == ["da1", "da2"]


@pytest.mark.parametrize("name", ["", 42, None, ["da0"]], ids=["empty", "int", "null", "list"])
def test_a_vdev_without_a_usable_name_is_named_by_a_question_mark(name):
    assert _new_row("zfs", vdev_errors=[{**_VDEV, "name": name}])["vdevErrors"][0]["name"] == "?"
    unnamed = _new_row("zfs", vdev_errors=[_without(_VDEV, "name")])
    assert unnamed["vdevErrors"][0]["name"] == "?"


@pytest.mark.parametrize(
    ("kind", "field", "key"),
    [
        ("docker", "compose_project", "compose_project"),
        ("docker", "compose_service", "compose_service"),
        ("proxmox", "backup_storage", "backupStorage"),
        ("proxmox", "backup_error", "backupError"),
    ],
)
def test_a_long_detail_text_is_cut_on_one_line(kind, field, key):
    assert _new_row(kind, **{field: _LONG_TEXT})[key] == _LONG_SHOWN


def test_long_texts_in_the_detail_lists_are_cut_on_one_line():
    assert _new_row("docker", ports=[_LONG_TEXT])["ports"] == [_LONG_SHOWN]
    job = {"id": _LONG_TEXT, "schedule": _LONG_TEXT, "storage": _LONG_TEXT}
    shown = {"id": _LONG_SHOWN, "schedule": _LONG_SHOWN, "storage": _LONG_SHOWN}
    assert _new_row("proxmox", backup_jobs=[job])["backupJobs"] == [shown]
    vdev = _new_row("zfs", vdev_errors=[{**_VDEV, "name": _LONG_TEXT}])["vdevErrors"][0]
    assert vdev["name"] == _LONG_SHOWN


# --- R-1230: scrub age and vdev errors rate the pool ---
_DAY = 86400
# Late enough for a scrub 400 days before it (_NOW is not).
_SCRUB_NOW = 1_700_000_000.0


def _scrubbed(days_ago, state="FINISHED", **pool):
    return _pool(**pool) | {
        "scrub": {"state": state, "errors": 0, "end": int(_SCRUB_NOW - days_ago * _DAY)}
    }


@pytest.mark.parametrize(
    ("days_ago", "want"),
    [
        (0, "ok"),
        (34.9, "ok"),
        (35, "warning"),
        (59.9, "warning"),
        (60, "critical"),
        (400, "critical"),
    ],
)
def test_zfs_rates_the_age_of_the_last_finished_scrub(monkeypatch, days_ago, want):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(_scrubbed(days_ago)))
    assert status == want
    if want != "ok":
        assert (
            msg
            == f"tank: last scrub {int(days_ago)} days ago (>={35 if want == 'warning' else 60})"
        )


@pytest.mark.parametrize(
    "scrub",
    [
        None,
        {"state": "SCANNING", "errors": 0},
        {"state": "PAUSED", "errors": 0},
        {"state": "CANCELED", "errors": 0, "end": 1},
        {"state": "FINISHED", "errors": 0},
        {"state": "FINISHED", "errors": "0", "end": 1},
    ],
)
def test_zfs_does_not_rate_a_pool_without_a_finished_scrub(monkeypatch, scrub):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    pool = _pool() if scrub is None else _pool() | {"scrub": scrub}
    assert ZfsHealthChecker().evaluate({}, _zfs(pool))[0] == "ok"


@pytest.mark.parametrize("counter", ["read", "write", "checksum"])
def test_zfs_rates_a_vdev_error_as_warning(monkeypatch, counter):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    vdevs = [
        {"name": "da0", "read": 0, "write": 0, "checksum": 0},
        {**_VDEV, "read": 0, counter: 2},
    ]
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(_pool() | {"vdev_errors": vdevs}))
    assert (status, msg) == ("warning", "tank: errors on 1 vdev(s)")


def test_zfs_keeps_the_worst_and_names_each_problem(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    old = _scrubbed(70, name="old") | {"vdev_errors": [_VDEV]}
    degraded = _scrubbed(36, name="tank", health="DEGRADED")
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(degraded, old))
    assert status == "critical"
    assert msg == (
        "tank: DEGRADED; tank: last scrub 36 days ago (>=35); "
        "old: last scrub 70 days ago (>=60); old: errors on 1 vdev(s)"
    )
    status, _, _ = ZfsHealthChecker().evaluate(
        {}, _zfs(_scrubbed(36), _pool(name="b") | {"vdev_errors": [_VDEV]})
    )
    assert status == "warning"


# --- R-1570: scrub errors and a configurable scrub age ---
@pytest.mark.parametrize("state", ["FINISHED", "SCANNING"])
def test_zfs_rates_scrub_errors_as_warning(monkeypatch, state):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    pool = _scrubbed(1, state=state)
    pool["scrub"]["errors"] = 3
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(pool))
    assert (status, msg) == ("warning", "tank: scrub found 3 error(s)")


def test_zfs_scrub_errors_do_not_lower_a_critical(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    pool = _scrubbed(1, health="DEGRADED")
    pool["scrub"]["errors"] = 1
    status, msg, _ = ZfsHealthChecker().evaluate({}, _zfs(pool))
    assert (status, msg) == ("critical", "tank: DEGRADED; tank: scrub found 1 error(s)")


@pytest.mark.parametrize(
    ("days_ago", "want", "limit"),
    [(9.9, "ok", None), (10, "warning", 10), (19.9, "warning", 10), (20, "critical", 20)],
)
def test_zfs_scrub_age_follows_the_config(monkeypatch, days_ago, want, limit):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    config = {"scrub_warn_days": 10, "scrub_crit_days": 20}
    status, msg, _ = ZfsHealthChecker().evaluate(config, _zfs(_scrubbed(days_ago)))
    assert status == want
    if limit is not None:
        assert msg == f"tank: last scrub {int(days_ago)} days ago (>={limit})"


def _marks(metrics: dict) -> list[tuple[str, str, str | None]]:
    return [(i["id"], i["status"], i.get("excluded")) for i in _object_result(metrics)[1]]


def _no_backup(vmid):
    return {"vmid": vmid, "name": f"g{vmid}", "status": "running", "last_backup_ts": None}


def test_proxmox_exclude_vmids_matches_the_whole_vmid_and_an_exception_its_pattern():
    # 100 is not 1000, the masked 30 not 300; a string in the list names no guest (R-1637).
    vms = [_no_backup(v) for v in (100, 1000, 200, 201, 300)]
    config = {"exclude_vmids": [100, "300"], NO_RATING: [("20*", "exc-1"), (mask("30"), "exc-2")]}
    status, msg, metrics = ProxmoxBackupChecker().evaluate(config, _proxmox(*vms))
    assert (status, msg) == ("critical", "No backup: VM 1000 (g1000), VM 300 (g300)")
    assert _marks(metrics) == [
        ("100", NOT_COLLECTED, "exclude_vmids"),
        ("1000", "critical", None),
        ("200", NOT_COLLECTED, "exc-1"),
        ("201", NOT_COLLECTED, "exc-1"),
        ("300", "critical", None),
    ]
    reasons = [i["reason"] for i in _object_result(metrics)[1] if i["status"] == NOT_COLLECTED]
    assert reasons == ["Excluded by setting exclude_vmids"] + ["Excluded by exception"] * 2


def test_proxmox_a_guest_without_vmid_is_excluded_by_no_pattern():
    report = _proxmox(_no_backup("100"), {"vmid": 101, "status": "running", "last_backup_ts": 1})
    status, _, metrics = ProxmoxBackupChecker().evaluate({NO_RATING: [("*", "exc-1")]}, report)
    # Rated as before, and without a key it names no object; the guest with a VMID is excluded.
    assert status == "critical"
    assert _object_result(metrics) == (
        False,
        [
            {
                **_guest_object(101, "VM 101 (?)", NOT_COLLECTED, "Excluded by exception"),
                "excluded": "exc-1",
            }
        ],
    )


def test_docker_ignore_containers_takes_a_name_with_a_wildcard_exactly():
    # "web*" in the list is the name, not a glob; the exception's glob hides by pattern (R-1637).
    names = ("web*", "web1", "db1", "db2", "cache")
    containers = [_ctr(id=f"id-{n}", name=n, state="exited", exit_code=1) for n in names]
    config = {"ignore_containers": ["web*", "db1"], NO_RATING: [("db*", "exc-1")]}
    status, _, metrics = DockerHealthChecker().evaluate(config, _docker(*containers))
    assert status != "ok"
    marks = [
        (i["name"], i["status"] == NOT_COLLECTED, i.get("excluded"))
        for i in _object_result(metrics)[1]
    ]
    assert marks == [
        ("web*", True, "ignore_containers"),
        ("web1", False, None),
        ("db1", True, "ignore_containers"),
        ("db2", True, "exc-1"),
        ("cache", False, None),
    ]
    assert [row["name"] for row in _rows(metrics)] == ["web1", "cache"]


# --- R-1560: the metrics and attributes of pools, guest backups and containers ---
def _encoded(item: dict) -> str:
    return json.dumps([item.get("metrics", []), item.get("attributes", [])], sort_keys=True)


def _values(metrics: dict) -> list[tuple[list[dict], list[dict]]]:
    """The metrics and attributes of each object in order; app.objects must take them as they
    are."""
    block = metrics["_objects"]
    taken = read_objects(block, "srv-1")[1].values()
    assert sorted(map(_encoded, block["items"])) == sorted(map(_encoded, taken)), block
    return [(i["metrics"], i["attributes"]) for i in block["items"]]


def _used(value, status, warn=80, crit=90):
    return {
        "key": "used",
        "value": value,
        "unit": "%",
        "warn": warn,
        "crit": crit,
        "status": status,
    }


def _errors(value, status):
    return {"key": "errors", "value": value, "warn": 1, "status": status}


def _attrs(**values):
    return [{"key": key, "value": value} for key, value in values.items()]


@pytest.mark.parametrize(
    ("capacity", "config", "metric"),
    [
        pytest.param(20, {}, _used(20, "ok"), id="ok"),
        pytest.param(80, {}, _used(80, "warning"), id="at-warn"),
        pytest.param(89.5, {}, _used(89.5, "warning"), id="below-crit"),
        pytest.param(90, {}, _used(90, "critical"), id="at-crit"),
        pytest.param(
            72,
            {"capacity_warn": 70, "capacity_crit": 95},
            _used(72, "warning", 70, 95),
            id="set-in-the-check",
        ),
    ],
)
def test_each_pool_shows_its_fill_level_against_the_pool_limits(capacity, config, metric):
    pool = _pool(capacity_percent=capacity) | {"size": "3.62T"}
    status, _, metrics = ZfsHealthChecker().evaluate(config, _zfs(pool))
    assert status == metric["status"]
    assert _values(metrics) == [([metric], _attrs(health="ONLINE", size="3.62T"))]


@pytest.mark.parametrize("value", _NOT_NUMBERS)
def test_a_fill_level_the_agent_sends_as_no_number_is_no_metric(value):
    # The check rates it as 0; the pool shows no level rather than an invented one.
    _, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(_pool(capacity_percent=value)))
    assert _values(metrics) == [([], _attrs(health="ONLINE"))]


def test_a_pool_shows_health_and_size_only_as_text():
    pool = _pool() | {"health": 7, "size": ["1T"]}
    _, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(pool))
    assert _values(metrics) == [([_used(20, "ok")], [])]


_FRESH_SCRUB = {"state": "FINISHED", "errors": 0, "end": int(_SCRUB_NOW - _DAY)}


@pytest.mark.parametrize(
    ("details", "pool_status", "errors"),
    [
        pytest.param({}, "ok", None, id="no-details"),
        pytest.param({"scrub": _FRESH_SCRUB}, "ok", _errors(0, "ok"), id="scrub-only"),
        pytest.param(
            {
                "vdev_errors": [
                    {"name": "da0", "read": 1, "write": 0, "checksum": 2},
                    {"name": "da1", "read": 0, "write": 3, "checksum": 0},
                ]
            },
            "warning",
            _errors(6, "warning"),
            id="vdev-errors",
        ),
        pytest.param(
            {"vdev_errors": [{"name": "da0", "read": 0, "write": 0, "checksum": 0}]},
            "ok",
            _errors(0, "ok"),
            id="vdev-without-errors",
        ),
        pytest.param(
            {"vdev_errors": [{"name": "da0", "read": "1", "write": 0, "checksum": 0}]},
            "ok",
            None,
            id="unreadable-vdev",
        ),
        # Errors a scrub found rate the pool on their own; the count is that of the vdevs.
        pytest.param(
            {"scrub": {**_FRESH_SCRUB, "errors": 2}},
            "warning",
            _errors(0, "ok"),
            id="scrub-errors",
        ),
    ],
)
def test_a_pool_shows_its_vdev_errors_only_with_its_details(
    monkeypatch, details, pool_status, errors
):
    # Without a scrub and without vdev errors the agent sends a pool as one zpool status could
    # not read: no count is known.
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _SCRUB_NOW)
    _, _, metrics = ZfsHealthChecker().evaluate({}, _zfs(_pool() | details))
    assert _object_result(metrics)[1][0]["status"] == pool_status
    expected = [_used(20, "ok")] + ([errors] if errors else [])
    assert _values(metrics) == [(expected, _attrs(health="ONLINE"))]


def _age(value, status=None, warn=26):
    metric = {"key": "age", "value": value, "unit": "h"}
    if status:
        metric |= {"warn": warn, "status": status}
    return metric


def _backed_up(vmid, hours_ago, **fields):
    last = None if hours_ago is None else _NOW - hours_ago * 3600
    return {"vmid": vmid, "name": f"g{vmid}", "status": "running", "last_backup_ts": last, **fields}


def test_each_guest_shows_the_age_of_its_last_backup_against_the_limit(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    vms = [
        _backed_up(100, 3),
        _backed_up(101, 2.6),  # whole hours, as the message names them
        _backed_up(102, 30),
        _backed_up(103, None),
        _backed_up(104, -0.6),  # ahead of the server's clock
    ]
    _, msg, metrics = ProxmoxBackupChecker().evaluate({}, _proxmox(*vms, cluster_name="pve"))
    assert "VM 102 (g102): 30h old" in msg
    assert [i["status"] for i in _object_result(metrics)[1]] == [
        "ok",
        "ok",
        "warning",
        "critical",
        "ok",
    ]
    assert _values(metrics) == [
        ([_age(3, "ok")], _attrs(vmid="100", cluster="pve")),
        ([_age(3, "ok")], _attrs(vmid="101", cluster="pve")),
        ([_age(30, "warning")], _attrs(vmid="102", cluster="pve")),
        ([], _attrs(vmid="103", cluster="pve")),
        ([_age(0, "ok")], _attrs(vmid="104", cluster="pve")),
    ]


def test_the_backup_age_limit_is_the_one_set_in_the_check(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    config = {"max_backup_age_hours": 48}
    _, _, metrics = ProxmoxBackupChecker().evaluate(config, _proxmox(_backed_up(100, 30)))
    # Without a cluster name the guest names only its VMID.
    assert _values(metrics) == [([_age(30, "ok", warn=48)], _attrs(vmid="100"))]


def test_an_unrated_guest_shows_the_age_of_its_backup_without_the_limit(monkeypatch):
    monkeypatch.setattr("app.checkers.plugins.time.time", lambda: _NOW)
    vms = [
        _backed_up(100, 3),
        _backed_up(200, 40),
        _backed_up(300, 5, status="stopped"),
        _backed_up(301, None, status="stopped"),
    ]
    config = {"exclude_vmids": [100], NO_RATING: [("2*", "exc-1")]}
    _, _, metrics = ProxmoxBackupChecker().evaluate(config, _proxmox(*vms))
    assert {i["status"] for i in _object_result(metrics)[1]} == {NOT_COLLECTED}
    assert _values(metrics) == [
        ([_age(3)], _attrs(vmid="100")),
        ([_age(40)], _attrs(vmid="200")),
        ([_age(5)], _attrs(vmid="300")),
        ([], _attrs(vmid="301")),
    ]


def _state(value):
    return {"key": "state", "value": value}


def _restarts(value):
    return {"key": "restarts", "value": value}


def test_each_container_shows_its_state_and_restart_count():
    containers = [
        _ctr(),
        _ctr(id="b2", name="db", state="Exited", exit_code=1, restart_count=4),
        _ctr(id="c3", name="mail", compose_project="mailcow", image="postfix:3"),
    ]
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(*containers))
    assert [i["status"] for i in _object_result(metrics)[1]] == ["ok", "critical", "ok"]
    assert _values(metrics) == [
        ([_state("running"), _restarts(0)], _attrs(image="nginx:1.27")),
        ([_state("exited"), _restarts(4)], _attrs(image="nginx:1.27")),
        (
            [_state("running"), _restarts(0)],
            _attrs(image="postfix:3", compose_project="mailcow"),
        ),
    ]


def test_a_restarted_container_shows_its_count_without_a_status():
    # The restart is a rise of the count since the last push, not a count over a limit.
    prev = {"containers": [{"id": "abc123def456", "restart_count": 2}]}
    report = _docker(_ctr(restart_count=3))
    _, _, metrics = DockerHealthChecker().evaluate({}, report, prev)
    assert _object_result(metrics)[1][0]["status"] == "warning"
    assert _values(metrics) == [([_state("running"), _restarts(3)], _attrs(image="nginx:1.27"))]


@pytest.mark.parametrize(
    ("fields", "shown"),
    [
        pytest.param({"restart_count": None}, [_state("running")], id="no-count"),
        pytest.param({"restart_count": "3"}, [_state("running")], id="count-as-text"),
        pytest.param({"restart_count": 1.5}, [_state("running")], id="fraction"),
        pytest.param({"restart_count": -1}, [_state("running")], id="negative"),
        pytest.param({"state": None}, [_restarts(0)], id="no-state"),
        pytest.param({"state": ["running"]}, [_restarts(0)], id="state-as-list"),
    ],
)
def test_a_container_value_the_agent_does_not_report_is_no_metric(fields, shown):
    entry = {**_ctr(image=None), **fields}
    _, _, metrics = DockerHealthChecker().evaluate({}, _docker(entry))
    assert _values(metrics) == [(shown, [])]


def test_an_excluded_container_shows_its_values():
    containers = [
        _ctr(name="watchtower", state="exited", exit_code=1),
        _ctr(id="b2", name="db1", restart_count=2, compose_project="app"),
    ]
    config = {"ignore_containers": ["watchtower"], NO_RATING: [("db*", "exc-1")]}
    _, _, metrics = DockerHealthChecker().evaluate(config, _docker(*containers))
    assert {i["status"] for i in _object_result(metrics)[1]} == {NOT_COLLECTED}
    assert _values(metrics) == [
        ([_state("exited"), _restarts(0)], _attrs(image="nginx:1.27")),
        ([_state("running"), _restarts(2)], _attrs(image="nginx:1.27", compose_project="app")),
    ]
