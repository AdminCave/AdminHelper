# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""GET /objects (R-1559): the objects of the checks with their damped state, worst
first, with filters, paging and the time of the check's last run; the ones a setting
excludes last, and each with what keeps it out (R-1636). The metrics and attributes of
the last result, and GET /objects/history (R-1560)."""

import json
from datetime import datetime, timedelta

import pytest

from app.checkers.plugins import DockerHealthChecker, ProxmoxBackupChecker
from app.core.time import iso_utc, utcnow_naive
from app.models import (
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
    MonitorStatusChange,
)
from app.objects import FALLBACK_KIND, NOT_COLLECTED, object_key, read_objects
from app.routers.objects import HISTORY_MAX

T0 = datetime(2026, 11, 19, 12, 0, 0)
MIN = timedelta(minutes=1)


def _check(db, ident, server_id="srv-1", name=None, check_type="ping"):
    db.add(
        MonitorCheck(
            id=ident,
            server_id=server_id,
            name=name or ident,
            check_type=check_type,
            config="{}",
            enabled=True,
        )
    )


def _object(db, check_id, ident, status="ok", *, kind="disk", name=None, **cols):
    server = cols.pop("server", "srv-1")
    values = {
        "check_id": check_id,
        "object_key": object_key(server, kind, ident),
        "kind": kind,
        "name": name or ident,
        "status": status,
        "reason": f"{status} reason",
        "since": T0,
        "bad_since": None,
        "fail_count": 0,
        "stable": True,
        "gone_at": None,
    }
    values.update(cols)
    db.add(MonitorObjectState(**values))


@pytest.fixture()
def objects(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1", name="Disks")
        _check(db, "c2", server_id="srv-2", name="Services")
        db.flush()
        db.add(MonitorState(check_id="c1", status="critical", since=T0, last_check=T0 + 5 * MIN))
        _object(db, "c1", "sda", "critical", bad_since=T0 - MIN, stable=False)
        _object(db, "c1", "sdb")
        _object(db, "c1", "sdc", "warning", gone_at=T0 + MIN)
        _object(db, "c2", "nginx", NOT_COLLECTED, kind="service", server="srv-2")
        db.commit()
    return client, factory


def _keys(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [entry["key"] for entry in response.json()]


def test_an_object_carries_its_state_its_check_and_the_last_run(objects):
    client, _ = objects
    r = client.get("/objects", params={"check_id": "c1"})

    assert r.status_code == 200, r.text
    assert r.json()[0] == {
        "checkId": "c1",
        "checkName": "Disks",
        "serverId": "srv-1",
        "key": "srv-1/disk/sda",
        "kind": "disk",
        "name": "sda",
        # A disk is named by its device path, which its last result did not tell.
        "pattern": None,
        "status": "critical",
        "reason": "critical reason",
        "since": "2026-11-19T12:00:00Z",
        "badSince": "2026-11-19T11:59:00Z",
        "stable": False,
        "goneAt": None,
        "lastCheck": "2026-11-19T12:05:00Z",
        "exception": None,
        "metrics": [],
        "attributes": [],
    }


def test_a_check_without_a_run_has_no_last_check(objects):
    client, _ = objects
    (entry,) = client.get("/objects", params={"check_id": "c2"}).json()
    assert (entry["key"], entry["lastCheck"], entry["serverId"]) == (
        "srv-2/service/nginx",
        None,
        "srv-2",
    )


def test_gone_objects_show_only_on_request(objects):
    client, _ = objects
    assert "srv-1/disk/sdc" not in _keys(client.get("/objects"))

    r = client.get("/objects", params={"include_gone": "true"})
    gone = [entry for entry in r.json() if entry["key"] == "srv-1/disk/sdc"]
    assert [entry["goneAt"] for entry in gone] == ["2026-11-19T12:01:00Z"]


def test_objects_come_worst_first_then_by_name(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        # Names against the severity: the order must come from the status.
        _object(db, "c1", "a-ok")
        _object(db, "c1", "b-collected", NOT_COLLECTED)
        _object(db, "c1", "c-info", "info")
        _object(db, "c1", "d-unknown", "unknown")
        _object(db, "c1", "e-warning", "warning")
        _object(db, "c1", "f-critical", "critical")
        # A status the object vocabulary does not know counts as the worst.
        _object(db, "c1", "g-strange", "strange")
        # Same status: by name, across checks.
        _object(db, "c2", "a-critical", "critical")
        db.commit()

    assert _keys(client.get("/objects")) == [
        "srv-1/disk/a-critical",
        "srv-1/disk/f-critical",
        "srv-1/disk/g-strange",
        "srv-1/disk/e-warning",
        "srv-1/disk/d-unknown",
        "srv-1/disk/c-info",
        "srv-1/disk/b-collected",
        "srv-1/disk/a-ok",
    ]


# --- excluded objects and exceptions (R-1636) -----------------------------------

_SETTING = {
    "source": "setting",
    "effect": "skip",
    "setting": "ignore_devices",
    "id": None,
    "scopeKind": None,
    "reason": None,
    "unstable": None,
}


def _exception(db, ident, scope_kind, **cols):
    values = {"effect": "no_notify", "duration_kind": "permanent", "origin": "api"}
    values.update(cols)
    db.add(MonitorException(id=ident, scope_kind=scope_kind, **values))


def _from_exception(ident, scope_kind, reason=None):
    return {
        "source": "exception",
        "effect": "no_notify",
        "setting": None,
        "id": ident,
        "scopeKind": scope_kind,
        "reason": reason,
        "unstable": None,
    }


def _marks(response) -> list[tuple[str, dict | None]]:
    assert response.status_code == 200, response.text
    return [(entry["key"], entry["exception"]) for entry in response.json()]


def test_an_excluded_object_comes_last_and_names_its_setting(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        db.flush()
        # Its name first and its status above ok: the place comes from the mark alone.
        _object(db, "c1", "a-excluded", NOT_COLLECTED, excluded="ignore_devices")
        _object(db, "c1", "b-collected", NOT_COLLECTED)
        _object(db, "c1", "c-critical", "critical")
        _object(db, "c1", "z-ok")
        db.commit()

    assert _marks(client.get("/objects")) == [
        ("srv-1/disk/c-critical", None),
        ("srv-1/disk/b-collected", None),
        ("srv-1/disk/z-ok", None),
        ("srv-1/disk/a-excluded", _SETTING),
    ]


def test_an_object_names_the_narrowest_exception_in_force_over_its_check(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2", server_id="srv-2")
        _check(db, "c3", server_id="srv-2", check_type="smart")
        _check(db, "c4", server_id=None)
        _check(db, "c5", server_id="srv-3")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c2", "sdb", server="srv-2")
        _object(db, "c3", "sdc", server="srv-2")
        _object(db, "c4", "example.org", kind="dns", server=None)
        _object(db, "c5", "sdd", server="srv-3")
        _exception(db, "e-all", "all")
        _exception(db, "e-srv1", "server", server_id="srv-1")
        # The narrowest in force over c5: nothing is scoped to its check.
        _exception(db, "e-srv3", "server", server_id="srv-3")
        _exception(db, "e-c1", "check", check_id="c1", server_id="srv-1", reason="disk swap")
        _exception(db, "e-smart", "check_type", check_type="smart")
        # Narrower over c2, but none of them is in force.
        _exception(db, "e-ended", "check", check_id="c2", ended_at=T0)
        _exception(db, "e-off", "check", check_id="c2", enabled=False)
        past = {"starts_at": datetime(2020, 1, 1), "ends_at": datetime(2020, 1, 2)}
        _exception(db, "e-past", "check", check_id="c2", duration_kind="once", **past)
        db.commit()

    assert sorted(_marks(client.get("/objects")), key=lambda mark: mark[0]) == [
        ("dns/example.org", _from_exception("e-all", "all")),
        ("srv-1/disk/sda", _from_exception("e-c1", "check", "disk swap")),
        ("srv-2/disk/sdb", _from_exception("e-all", "all")),
        ("srv-2/disk/sdc", _from_exception("e-smart", "check_type")),
        ("srv-3/disk/sdd", _from_exception("e-srv3", "server")),
    ]


def test_an_object_names_an_active_tag_or_conditional_exception_only(client_db):
    # P2b (R-1885): a tag takes in the servers that carry it, a check type with a tag
    # those of its type among them; a conditional one marks while its condition holds.
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2", server_id="srv-2")
        _check(db, "c3", server_id="srv-3", check_type="smart")
        _check(db, "c4", server_id="srv-4")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c2", "sdb", server="srv-2")
        _object(db, "c3", "sdc", server="srv-3")
        _object(db, "c4", "sdd", server="srv-4")
        db.add(MonitorServerTag(server_id="srv-1", tag="db"))
        db.add(MonitorServerTag(server_id="srv-3", tag="db"))
        _exception(db, "e-tag", "tag", tag="db")
        _exception(db, "e-smart-db", "check_type", check_type="smart", tag="db")
        _exception(db, "e-ping-web", "check_type", check_type="ping", tag="web")

        def when(check_id, key):
            return {
                "cond_check_id": check_id,
                "cond_object_key": key,
                "cond_field": "status",
                "cond_value": "ok",
            }

        # c4 ran just now: its condition reads a fresh value.
        db.add(MonitorState(check_id="c4", status="ok", last_check=utcnow_naive()))
        # Its object is not there: the exception rests and marks nothing.
        _exception(db, "e-rests", "check", check_id="c2", server_id="srv-2", **when("c2", "x"))
        _exception(
            db, "e-holds", "check", check_id="c4", server_id="srv-4", **when("c4", "srv-4/disk/sdd")
        )
        db.commit()

    assert sorted(_marks(client.get("/objects")), key=lambda mark: mark[0]) == [
        ("srv-1/disk/sda", _from_exception("e-tag", "tag")),
        ("srv-2/disk/sdb", None),
        ("srv-3/disk/sdc", _from_exception("e-smart-db", "check_type")),
        ("srv-4/disk/sdd", _from_exception("e-holds", "check")),
    ]


def test_the_setting_beats_an_exception_over_the_check(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        db.flush()
        _object(db, "c1", "sda", NOT_COLLECTED, excluded="ignore_devices")
        _object(db, "c1", "sdb")
        _exception(db, "e-c1", "check", check_id="c1")
        db.commit()

    assert _marks(client.get("/objects")) == [
        ("srv-1/disk/sdb", _from_exception("e-c1", "check")),
        ("srv-1/disk/sda", _SETTING),
    ]


def test_an_exception_keeps_the_status_and_the_place_of_its_object(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "b-critical", "critical")
        _object(db, "c2", "a-ok")
        _exception(db, "e-c1", "check", check_id="c1")
        db.commit()

    entries = client.get("/objects").json()
    assert [(e["key"], e["status"], e["exception"] is not None) for e in entries] == [
        ("srv-1/disk/b-critical", "critical", True),
        ("srv-1/disk/a-ok", "ok", False),
    ]


def test_the_objects_of_a_check_not_rated_come_last_with_their_values(client_db):
    # R-1903: shown is no rating of any kind; the rows keep it for conditions and the end.
    client, factory = client_db
    since = utcnow_naive() - timedelta(hours=3)
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2", server_id="srv-2")
        db.flush()
        _object(db, "c1", "a-critical", "critical", reason="97 %", since=since, bad_since=since)
        _object(db, "c1", "b-setting", NOT_COLLECTED, excluded="ignore_devices")
        _object(db, "c2", "y-critical", "critical", server="srv-2")
        _object(db, "c2", "z-ok", server="srv-2")
        _check(db, "c3", server_id=None)
        db.flush()
        _object(db, "c3", "x-central", "critical", server=None)
        rated = {"key": "used", "value": 97, "unit": "%", "warn": 80, "crit": 90, "below": False}
        shared = {"key": "size", "value": 500, "unit": "B"}
        values = [{**rated, "status": "critical"}, shared]
        _values(db, "c1", {"srv-1/disk/a-critical": {"metrics": values}})
        begun = since + timedelta(hours=1)
        _exception(db, "calm", "server", server_id="srv-1", effect="no_rating", created_at=begun)
        db.commit()

    entries = client.get("/objects").json()
    mark = {**_from_exception("calm", "server"), "effect": "no_rating"}
    assert [(e["key"], e["status"], e["exception"]) for e in entries] == [
        ("disk/x-central", "critical", None),
        ("srv-2/disk/y-critical", "critical", None),
        ("srv-2/disk/z-ok", "ok", None),
        ("srv-1/disk/a-critical", NOT_COLLECTED, mark),
        ("srv-1/disk/b-setting", NOT_COLLECTED, _SETTING),
    ]
    shown = entries[3]
    assert (shown["reason"], shown["badSince"]) == ("Not rated by exception", None)
    assert shown["since"] == iso_utc(begun)
    used, size = shown["metrics"]
    assert (used["value"], used["unit"], size["value"]) == (97, "%", 500)
    assert [used[k] for k in ("warn", "crit", "below", "status")] == [None] * 4

    # The order is the same over the pages.
    pages = [client.get("/objects", params={"limit": 2, "offset": at}).json() for at in (0, 2, 4)]
    assert [e["key"] for page in pages for e in page] == [e["key"] for e in entries]


def test_paging_counts_excluded_objects_and_marks_the_page(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        db.flush()
        _object(db, "c1", "sda", NOT_COLLECTED, excluded="ignore_devices")
        _object(db, "c1", "sdb", "warning")
        _object(db, "c1", "sdc")
        _exception(db, "e-c1", "check", check_id="c1")
        db.commit()

    r = client.get("/objects", params={"limit": 2, "offset": 1})
    assert _marks(r) == [
        ("srv-1/disk/sdc", _from_exception("e-c1", "check")),
        ("srv-1/disk/sda", _SETTING),
    ]
    assert r.headers["X-Total-Count"] == "3"


@pytest.mark.parametrize(
    "params, keys",
    [
        ({"server_id": "srv-2"}, ["srv-2/service/nginx"]),
        ({"check_id": "c1"}, ["srv-1/disk/sda", "srv-1/disk/sdb"]),
        ({"kind": "service"}, ["srv-2/service/nginx"]),
        ({"server_id": "srv-1", "kind": "service"}, []),
        (
            {"server_id": "srv-1", "include_gone": "true"},
            ["srv-1/disk/sda", "srv-1/disk/sdc", "srv-1/disk/sdb"],
        ),
    ],
    ids=["server", "check", "kind", "combined", "server-with-gone"],
)
def test_filters_narrow_the_objects(objects, params, keys):
    client, _ = objects
    assert _keys(client.get("/objects", params=params)) == keys


def test_without_a_filter_every_object_that_is_not_gone(objects):
    client, _ = objects
    assert _keys(client.get("/objects")) == [
        "srv-1/disk/sda",
        "srv-2/service/nginx",
        "srv-1/disk/sdb",
    ]


def test_paging_slices_and_counts_the_filtered_objects(objects):
    client, _ = objects
    r = client.get("/objects", params={"limit": 1, "offset": 1})
    assert _keys(r) == ["srv-2/service/nginx"]
    assert r.headers["X-Total-Count"] == "3"

    r = client.get("/objects", params={"check_id": "c1", "include_gone": "true", "limit": 2})
    assert _keys(r) == ["srv-1/disk/sda", "srv-1/disk/sdc"]
    assert r.headers["X-Total-Count"] == "3"

    r = client.get("/objects")
    assert r.headers["X-Total-Count"] == "3"


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 1001}, {"offset": -1}, {"include_gone": "maybe"}],
    ids=["limit-0", "limit-over", "offset-negative", "gone-not-bool"],
)
def test_bad_query_values_are_refused(objects, params):
    client, _ = objects
    assert client.get("/objects", params=params).status_code == 422


def test_a_central_check_has_no_server(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1", server_id=None, name="DNS")
        _check(db, "c2", name="Disks")
        db.flush()
        _object(db, "c1", "example.org", kind="dns", server=None)
        _object(db, "c2", "sda")
        db.commit()

    r = client.get("/objects", params={"kind": "dns"})
    (entry,) = r.json()
    assert (entry["key"], entry["serverId"], entry["checkName"]) == ("dns/example.org", None, "DNS")
    # A server filter keeps the server's objects and leaves the central check out.
    assert _keys(client.get("/objects", params={"server_id": "srv-1"})) == ["srv-1/disk/sda"]


def test_objects_need_the_internal_key(client_db, monkeypatch):
    from app.core import auth
    from app.main import app

    app.dependency_overrides.pop(auth.require_internal)
    monkeypatch.setattr(auth, "INTERNAL_API_KEY", "internal-secret")
    client, _ = client_db

    history = {"check_id": "c1", "key": "srv-1/disk/sda"}
    for path, params in (("/objects", {}), ("/objects/history", history)):
        assert client.get(path, params=params).status_code == 401
        assert (
            client.get(path, params=params, headers={"X-Internal-Key": "wrong"}).status_code == 401
        )
        # Paired: the right key passes.
        right = {"X-Internal-Key": "internal-secret"}
        assert client.get(path, params=params, headers=right).status_code == 200


def test_compose_containers_and_cluster_guests_get_host_kind_and_stable_id_keys():
    docker = {
        "docker": {
            "available": True,
            "error": None,
            "containers": [
                {
                    "id": "abc123def456",
                    "name": "shop-web-2",
                    "state": "running",
                    "compose_project": "shop",
                    "compose_service": "web",
                    "compose_number": 2,
                }
            ],
        }
    }
    proxmox = {
        "proxmox": {
            "available": True,
            "error": None,
            "cluster_name": "pve-c1",
            "vms": [{"vmid": 100, "status": "stopped"}],
        }
    }
    _, _, containers = DockerHealthChecker().evaluate({}, docker)
    _, _, guests = ProxmoxBackupChecker().evaluate({}, proxmox)
    _, by_key = read_objects(containers["_objects"], "srv-1")
    assert list(by_key) == ["srv-1/container/shop/web/2"]
    assert by_key["srv-1/container/shop/web/2"]["stable"] is True
    _, by_key = read_objects(guests["_objects"], "srv-1")
    assert list(by_key) == ["srv-1/guest-backup/pve-c1/100"]
    assert by_key["srv-1/guest-backup/pve-c1/100"]["stable"] is True


# --- object exceptions and checks a skip keeps from running (R-1637) ---------------


def _no_rating(ident, unstable, reason=None, scope_kind="object"):
    return {
        "source": "exception",
        "effect": "no_rating",
        "setting": None,
        "id": ident,
        "scopeKind": scope_kind,
        "reason": reason,
        "unstable": unstable,
    }


def test_an_object_a_no_rating_exception_excludes_comes_last_and_names_it(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1", check_type="smart_health")
        _check(db, "c2", check_type="agent_resources")
        db.flush()
        _object(db, "c1", "sda", NOT_COLLECTED, excluded="exc-disk")
        _object(db, "c1", "sdb", "critical")
        _object(db, "c2", "srv-data", NOT_COLLECTED, kind="mount", excluded="exc-mount")
        rule = {"scope_kind": "object", "effect": "no_rating", "reason": "spare"}
        _exception(db, "exc-disk", check_id="c1", object_kind="disk", object_pattern="sda", **rule)
        _exception(
            db, "exc-mount", check_id="c2", object_kind="mount", object_pattern="srv-*", **rule
        )
        # Over c1 as well: the exception the object was excluded by names why it is out.
        _exception(db, "e-c1", "check", check_id="c1")
        db.commit()

    assert _marks(client.get("/objects")) == [
        ("srv-1/disk/sdb", _from_exception("e-c1", "check")),
        ("srv-1/disk/sda", _no_rating("exc-disk", True, "spare")),
        ("srv-1/mount/srv-data", _no_rating("exc-mount", False, "spare")),
    ]


def test_an_object_a_skip_takes_out_shows_no_values(client_db):
    # R-1903: not checked, as an object of a check that does not run; a no_rating keeps them.
    client, factory = client_db
    values = {
        f"srv-1/disk/{name}": {
            "metrics": [{"key": "temp", "value": 40}],
            "attributes": [{"key": "model", "value": "X"}],
        }
        for name in ("sda", "sdb")
    }
    with factory() as db:
        _check(db, "c1", check_type="smart_health")
        db.flush()
        db.add(MonitorState(check_id="c1", status="ok", object_values=json.dumps(values)))
        for name, effect in (("sda", "skip"), ("sdb", "no_rating")):
            _object(db, "c1", name, NOT_COLLECTED, excluded=f"exc-{effect}")
            _exception(
                db,
                f"exc-{effect}",
                "object",
                effect=effect,
                check_id="c1",
                object_kind="disk",
                object_pattern=name,
            )
        db.commit()

    sda, sdb = client.get("/objects").json()
    assert (sda["status"], sda["reason"]) == (NOT_COLLECTED, "Not checked by exception")
    assert (sda["metrics"], sda["attributes"]) == ([], [])
    assert (sda["exception"]["effect"], sda["exception"]["scopeKind"]) == ("skip", "object")
    assert [m["value"] for m in sdb["metrics"]] == [40]
    assert sdb["exception"]["effect"] == "no_rating"


def test_a_guest_a_cluster_exception_excludes_names_that_scope(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1", check_type="proxmox_backup")
        db.flush()
        _object(db, "c1", "101", NOT_COLLECTED, kind="guest-backup", excluded="exc-pve")
        _exception(
            db,
            "exc-pve",
            "cluster",
            effect="no_rating",
            cluster="pve",
            object_kind="guest-backup",
            object_pattern="101",
            reason="spare",
        )
        db.commit()

    assert _marks(client.get("/objects")) == [
        ("srv-1/guest-backup/101", _no_rating("exc-pve", None, "spare", scope_kind="cluster")),
    ]


def test_an_object_names_the_exception_it_was_excluded_by_until_its_check_runs_again(client_db):
    # Ending an exception starts no run: the stored state is the one of the last run.
    client, factory = client_db
    with factory() as db:
        _check(db, "c1", check_type="docker_health")
        db.flush()
        _object(db, "c1", "web", NOT_COLLECTED, kind="container", excluded="exc-ended")
        # Ended rows are purged after a retention: the mark alone is left.
        _object(db, "c1", "db", NOT_COLLECTED, kind="container", excluded="exc-purged")
        _exception(
            db,
            "exc-ended",
            "object",
            effect="no_rating",
            check_id="c1",
            object_kind="container",
            object_pattern="web",
            ended_at=T0,
        )
        db.commit()

    assert _marks(client.get("/objects")) == [
        ("srv-1/container/db", _no_rating("exc-purged", True)),
        ("srv-1/container/web", _no_rating("exc-ended", True)),
    ]


def test_the_objects_of_a_check_a_skip_keeps_from_running_show_not_collected_last(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "a-ok")
        _object(db, "c1", "b-critical", "critical", bad_since=T0)
        _object(db, "c1", "c-excluded", NOT_COLLECTED, excluded="ignore_devices")
        _object(db, "c2", "z-ok", since=T0 + 20 * MIN)
        skip_at = T0 + 10 * MIN
        _exception(db, "e-skip", "check", effect="skip", check_id="c1", created_at=skip_at)
        # A no_notify over the same check: the skip says more.
        _exception(db, "e-c1", "check", check_id="c1", reason="swap")
        db.commit()

    skip = {**_from_exception("e-skip", "check"), "effect": "skip"}
    entries = client.get("/objects").json()
    assert [
        (e["key"], e["status"], e["reason"], e["since"], e["badSince"], e["exception"])
        for e in entries
    ] == [
        ("srv-1/disk/z-ok", "ok", "ok reason", iso_utc(T0 + 20 * MIN), None, None),
        *[
            (
                f"srv-1/disk/{name}",
                NOT_COLLECTED,
                "Not checked by exception",
                iso_utc(skip_at),
                None,
                skip,
            )
            for name in ("a-ok", "b-critical", "c-excluded")
        ],
    ]


def test_a_skip_not_in_force_leaves_the_objects_their_state(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "sda", "critical")
        _object(db, "c2", "sdb", "warning")
        _exception(db, "e-ended", "check", effect="skip", check_id="c1", ended_at=T0)
        _exception(db, "e-off", "check", effect="skip", check_id="c2", enabled=False)
        db.commit()

    entries = client.get("/objects").json()
    assert [(e["key"], e["status"], e["reason"], e["exception"]) for e in entries] == [
        ("srv-1/disk/sda", "critical", "critical reason", None),
        ("srv-1/disk/sdb", "warning", "warning reason", None),
    ]


# --- metrics and attributes (R-1560) ---

USED = {"key": "used", "value": 91.5, "unit": "%", "warn": 80, "crit": 90, "status": "critical"}
MODEL = {"key": "model", "value": "WDC WD40"}


def _values(db, check_id, values):
    db.add(
        MonitorState(
            check_id=check_id,
            status="ok",
            since=T0,
            last_check=T0,
            # None stays None: the NULL column, not the JSON text "null".
            object_values=values
            if values is None or isinstance(values, str)
            else json.dumps(values),
        )
    )


def _shown(client, **params) -> dict[tuple[str, str], tuple[list, list]]:
    r = client.get("/objects", params=params)
    assert r.status_code == 200, r.text
    return {(e["checkId"], e["key"]): (e["metrics"], e["attributes"]) for e in r.json()}


def test_an_object_carries_the_metrics_and_attributes_of_the_last_result(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c1", "sdb")
        _object(db, "c1", "sdc")
        sdb = {"metrics": [{"key": "uptime", "value": 7}, {"key": "state", "value": "idle"}]}
        _values(
            db,
            "c1",
            {
                "srv-1/disk/sda": {"metrics": [USED], "attributes": [MODEL]},
                "srv-1/disk/sdb": {**sdb, "attributes": []},
            },
        )
        db.commit()

    sparse = {"unit": None, "warn": None, "crit": None, "below": None, "status": None}
    assert _shown(client) == {
        ("c1", "srv-1/disk/sda"): ([{**USED, "below": None}], [MODEL]),
        # An unset field is null; a whole number stays one.
        ("c1", "srv-1/disk/sdb"): (
            [{"key": "uptime", "value": 7, **sparse}, {"key": "state", "value": "idle", **sparse}],
            [],
        ),
        # The last result named no values for it.
        ("c1", "srv-1/disk/sdc"): ([], []),
    }
    (sdb_entry,) = [e for e in client.get("/objects").json() if e["key"].endswith("sdb")]
    assert isinstance(sdb_entry["metrics"][0]["value"], int)


def test_each_object_shows_the_values_of_its_own_check(client_db):
    # Two checks on one server can name the same object key.
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c2", "sda")
        _values(db, "c1", {"srv-1/disk/sda": {"metrics": [USED], "attributes": []}})
        _values(db, "c2", {"srv-1/disk/sda": {"metrics": [], "attributes": [MODEL]}})
        db.commit()

    shown = _shown(client)
    assert shown[("c1", "srv-1/disk/sda")] == ([{**USED, "below": None}], [])
    assert shown[("c2", "srv-1/disk/sda")] == ([], [MODEL])


@pytest.mark.parametrize(
    "stored",
    ["{not json", "[1, 2]", "null", '{"srv-1/disk/sda": "text"}', None],
    ids=["unreadable", "a-list", "null", "entry-not-an-object", "no-values"],
)
def test_stored_values_the_listing_cannot_read_show_empty_lists(client_db, stored):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c2", "sdb")
        _values(db, "c1", stored)
        # Paired: the readable values of another check on the same page still show.
        _values(db, "c2", {"srv-1/disk/sdb": {"metrics": [], "attributes": [MODEL]}})
        db.commit()

    assert _shown(client) == {
        ("c1", "srv-1/disk/sda"): ([], []),
        ("c2", "srv-1/disk/sdb"): ([], [MODEL]),
    }


def test_a_skip_in_force_leaves_the_values_out(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        _object(db, "c1", "sda")
        _object(db, "c2", "sdb")
        _values(db, "c1", {"srv-1/disk/sda": {"metrics": [USED], "attributes": [MODEL]}})
        _values(db, "c2", {"srv-1/disk/sdb": {"metrics": [USED], "attributes": [MODEL]}})
        _exception(db, "e-skip", "check", effect="skip", check_id="c1")
        # Paired: an ended skip leaves the values of its check.
        _exception(db, "e-ended", "check", effect="skip", check_id="c2", ended_at=T0)
        db.commit()

    assert _shown(client) == {
        ("c2", "srv-1/disk/sdb"): ([{**USED, "below": None}], [MODEL]),
        ("c1", "srv-1/disk/sda"): ([], []),
    }


# --- GET /objects/history (R-1560) ---

SDA = "srv-1/disk/sda"


def _change(db, check_id, key, at, old="ok", new="warning", origin="state"):
    db.add(
        MonitorStatusChange(
            check_id=check_id,
            object_key=key,
            old_status=old,
            new_status=new,
            at=at,
            origin=origin,
        )
    )


@pytest.fixture()
def history(client_db):
    client, factory = client_db
    with factory() as db:
        _check(db, "c1")
        _check(db, "c2")
        db.flush()
        db.commit()
    return client, factory


def _history(client, **params) -> list[dict]:
    r = client.get("/objects/history", params={"check_id": "c1", "key": SDA, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_history_holds_the_changes_of_the_object_newest_first(history):
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        _change(db, "c1", SDA, now - timedelta(days=2), "ok", "warning")
        _change(db, "c1", SDA, now - timedelta(hours=1), "warning", "critical")
        _change(db, "c1", SDA, now - timedelta(days=1), "critical", "warning")
        # Not this object: another of the check, the check itself, the same key of another.
        _change(db, "c1", "srv-1/disk/sdb", now - timedelta(hours=2))
        _change(db, "c1", None, now - timedelta(hours=2))
        _change(db, "c2", SDA, now - timedelta(hours=2))
        db.commit()

    assert _history(client) == [
        {
            "at": iso_utc(now - timedelta(hours=1)),
            "oldStatus": "warning",
            "newStatus": "critical",
        },
        {"at": iso_utc(now - timedelta(days=1)), "oldStatus": "critical", "newStatus": "warning"},
        {"at": iso_utc(now - timedelta(days=2)), "oldStatus": "ok", "newStatus": "warning"},
    ]


def test_the_history_reaches_back_the_days_asked_for(history):
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        for days in (0.5, 6, 8, 29, 31, 89, 91):
            _change(db, "c1", SDA, now - timedelta(days=days), "ok", f"d{days}")
        db.commit()

    def reached(**params):
        return [entry["newStatus"] for entry in _history(client, **params)]

    assert reached() == ["d0.5", "d6", "d8", "d29"]
    assert reached(days=7) == ["d0.5", "d6"]
    assert reached(days=1) == ["d0.5"]
    assert reached(days=90) == ["d0.5", "d6", "d8", "d29", "d31", "d89"]


def test_the_history_holds_at_most_its_limit_the_newest(history):
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        for n in range(HISTORY_MAX + 1):
            _change(db, "c1", SDA, now - timedelta(minutes=n), "ok", f"n{n}")
        db.commit()

    entries = _history(client)
    assert len(entries) == HISTORY_MAX == 500
    assert (entries[0]["newStatus"], entries[-1]["newStatus"]) == ("n0", f"n{HISTORY_MAX - 1}")


def test_changes_at_the_same_time_come_last_written_first(history):
    client, factory = history
    at = utcnow_naive() - timedelta(hours=1)
    with factory() as db:
        _change(db, "c1", SDA, at, "ok", "warning")
        db.flush()
        _change(db, "c1", SDA, at, "warning", "critical")
        db.commit()

    assert [e["newStatus"] for e in _history(client)] == ["critical", "warning"]


def test_an_unknown_object_has_no_history(history):
    client, factory = history
    with factory() as db:
        _change(db, "c1", SDA, utcnow_naive() - timedelta(hours=1))
        db.commit()

    assert _history(client, key="srv-1/disk/none") == []
    assert _history(client, check_id="unknown") == []
    # Paired: the known object has one.
    assert len(_history(client)) == 1


def test_the_history_of_the_object_of_a_check_without_objects_is_the_checks(history):
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        _object(db, "c1", "c1", "critical", kind=FALLBACK_KIND)
        _change(db, "c1", None, now - timedelta(hours=1), "warning", "critical")
        # One change taken over from the alert log: a row per notified rule.
        for seconds in (0, 5, 30):
            at = now - timedelta(days=1, seconds=seconds)
            _change(db, "c1", None, at, "ok", "warning", origin="alert_log")
        # The same change two minutes before is a change of its own.
        at = now - timedelta(days=1, minutes=2)
        _change(db, "c1", None, at, "ok", "warning", origin="alert_log")
        # Not the check's own: an object of the check, another check, past the days.
        _change(db, "c1", SDA, now - timedelta(days=3))
        _change(db, "c2", None, now - timedelta(hours=2))
        _change(db, "c1", None, now - timedelta(days=31), "ok", "critical")
        db.commit()

    assert _history(client, key=object_key("srv-1", FALLBACK_KIND, "c1")) == [
        {"at": iso_utc(now - timedelta(hours=1)), "oldStatus": "warning", "newStatus": "critical"},
        {"at": iso_utc(now - timedelta(days=1)), "oldStatus": "ok", "newStatus": "warning"},
        {
            "at": iso_utc(now - timedelta(days=1, minutes=2)),
            "oldStatus": "ok",
            "newStatus": "warning",
        },
    ]
    # Paired: the same key of a check without that object reads the rows under the key.
    assert _history(client, check_id="c2", key=object_key("srv-1", FALLBACK_KIND, "c2")) == []


def test_the_history_of_the_object_of_a_check_starts_when_its_objects_went(history):
    # R-1896: a change of the check from while it had objects of its own was theirs.
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        _object(db, "c1", "c1", "critical", kind=FALLBACK_KIND)
        _object(db, "c1", "sda", gone_at=now - timedelta(days=2))
        _change(db, "c1", None, now - timedelta(days=1), "ok", "critical")
        _change(db, "c1", None, now - timedelta(days=3), "ok", "warning")
        db.commit()
    key = object_key("srv-1", FALLBACK_KIND, "c1")
    assert _history(client, key=key) == [
        {"at": iso_utc(now - timedelta(days=1)), "oldStatus": "ok", "newStatus": "critical"},
    ]

    # A gone row is deleted after 30 days: then the last change of one of the objects.
    with factory() as db:
        db.query(MonitorObjectState).filter_by(kind="disk").delete()
        _change(db, "c1", SDA, now - timedelta(days=2))
        db.commit()
    assert [e["newStatus"] for e in _history(client, key=key)] == ["critical"]

    # Paired: without either, the check's changes of the days are the object's.
    with factory() as db:
        db.query(MonitorStatusChange).filter(MonitorStatusChange.object_key.isnot(None)).delete()
        db.commit()
    assert [e["newStatus"] for e in _history(client, key=key)] == ["critical", "warning"]


def test_the_history_of_the_object_of_a_check_next_to_others_starts_with_its_problem(history):
    client, factory = history
    now = utcnow_naive()
    bad_since = now - timedelta(days=2)
    with factory() as db:
        _object(db, "c1", "c1", "critical", kind=FALLBACK_KIND, bad_since=bad_since)
        _object(db, "c1", "sda")
        _change(db, "c1", None, now - timedelta(days=1), "warning", "critical")
        _change(db, "c1", None, bad_since, "ok", "warning")
        _change(db, "c1", None, now - timedelta(days=3), "ok", "critical")
        # Neither a later change of an object nor one that went cuts it short.
        _object(db, "c1", "sdb", gone_at=now - timedelta(hours=2))
        _change(db, "c1", SDA, now - timedelta(hours=1))
        db.commit()
    key = object_key("srv-1", FALLBACK_KIND, "c1")
    assert [(e["oldStatus"], e["newStatus"]) for e in _history(client, key=key)] == [
        ("warning", "critical"),
        ("ok", "warning"),
    ]


def test_the_history_of_the_object_of_a_check_holds_at_most_its_limit(history):
    client, factory = history
    now = utcnow_naive()
    with factory() as db:
        _object(db, "c1", "c1", kind=FALLBACK_KIND)
        for n in range(HISTORY_MAX + 1):
            _change(db, "c1", None, now - timedelta(minutes=n), "ok", f"n{n}")
        db.commit()

    entries = _history(client, key=object_key("srv-1", FALLBACK_KIND, "c1"))
    assert len(entries) == HISTORY_MAX
    assert (entries[0]["newStatus"], entries[-1]["newStatus"]) == ("n0", f"n{HISTORY_MAX - 1}")


@pytest.mark.parametrize(
    "params",
    [
        {"check_id": "c1", "key": SDA, "days": 0},
        {"check_id": "c1", "key": SDA, "days": 91},
        {"check_id": "c1", "key": SDA, "days": "x"},
        {"check_id": "c1"},
        {"key": SDA},
        {"check_id": "c" * 256, "key": SDA},
        {"check_id": "c1", "key": "k" * 201},
    ],
    ids=["days-0", "days-over", "days-not-int", "no-key", "no-check", "check-long", "key-long"],
)
def test_bad_history_queries_are_refused(history, params):
    client, _ = history
    assert client.get("/objects/history", params=params).status_code == 422


def test_an_object_carries_the_pattern_that_names_it_alone(client_db):
    # What the desktop puts into an object exception (arch-monitoring-neu-p2b): the name
    # its kind is matched by, with the wildcards masked.
    client, factory = client_db
    with factory() as db:
        for ident, check_type in (
            ("m1", "agent_resources"),
            ("d1", "smart_health"),
            ("b1", "proxmox_backup"),
            ("p1", "ping"),
        ):
            _check(db, ident, check_type=check_type)
        db.flush()
        _object(db, "m1", "a", kind="mount", name="/srv/a*b")
        _object(db, "d1", "sda", kind="disk", name="Samsung SSD")
        _object(db, "d1", "sdb", kind="disk", name="Old HDD")
        _object(db, "b1", "101", kind="guest-backup", name="web")
        _object(db, "p1", "p1", kind=FALLBACK_KIND)
        device = {"key": "device", "value": "/dev/sd[a]"}
        _values(db, "d1", {"srv-1/disk/sda": {"metrics": [], "attributes": [device]}})
        vmid = {"key": "vmid", "value": "101"}
        _values(db, "b1", {"srv-1/guest-backup/101": {"metrics": [], "attributes": [vmid]}})
        db.commit()

    patterns = {e["key"]: e["pattern"] for e in client.get("/objects").json()}

    assert patterns == {
        "srv-1/mount/a": "/srv/a[*]b",
        "srv-1/disk/sda": "/dev/sd[[]a]",
        "srv-1/disk/sdb": None,  # no device known: no pattern that would name it
        "srv-1/guest-backup/101": "101",
        f"srv-1/{FALLBACK_KIND}/p1": None,
    }


# object_values holds every object of a check: the listing reads it once per check of the
# page instead of with each object row, and the check listings and /status leave it out
# (R-1956).
def test_object_values_are_read_once_per_check_and_only_by_the_objects(client_db, db_engine):
    from sqlalchemy import event

    client, factory = client_db
    with factory() as db:
        for check_id in ("c1", "c2"):
            _check(db, check_id)
            db.flush()
            for disk in ("sda", "sdb", "sdc"):
                _object(db, check_id, f"{check_id}-{disk}")
            _values(db, check_id, {f"srv-1/disk/{check_id}-sda": {"metrics": [USED]}})
        db.commit()

    seen: list[str] = []

    def count(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(db_engine, "before_cursor_execute", count)
    try:
        shown = _shown(client)
        reads = [s for s in seen if "object_values" in s]
        assert len(reads) == 1, reads
        assert "monitor_object_state" not in reads[0]
        seen.clear()
        for path in ("/checks", "/status"):
            assert client.get(path).status_code == 200
        assert [s for s in seen if "object_values" in s] == []
    finally:
        event.remove(db_engine, "before_cursor_execute", count)
    metrics, attributes = shown[("c1", "srv-1/disk/c1-sda")]
    assert [(m["key"], m["value"]) for m in metrics] == [("used", 91.5)] and attributes == []
    assert shown[("c2", "srv-1/disk/c2-sdb")] == ([], [])
