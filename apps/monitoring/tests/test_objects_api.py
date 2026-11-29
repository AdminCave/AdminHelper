# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""GET /objects (R-1559): the objects of the checks with their damped state, worst
first, with filters, paging and the time of the check's last run; the ones a setting
excludes last, and each with what keeps it out (R-1636)."""

from datetime import datetime, timedelta

import pytest

from app.checkers.plugins import DockerHealthChecker, ProxmoxBackupChecker
from app.core.time import iso_utc
from app.models import MonitorCheck, MonitorException, MonitorObjectState, MonitorState
from app.objects import NOT_COLLECTED, object_key, read_objects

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
        "status": "critical",
        "reason": "critical reason",
        "since": "2026-11-19T12:00:00Z",
        "badSince": "2026-11-19T11:59:00Z",
        "stable": False,
        "goneAt": None,
        "lastCheck": "2026-11-19T12:05:00Z",
        "exception": None,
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

    assert client.get("/objects").status_code == 401
    assert client.get("/objects", headers={"X-Internal-Key": "wrong"}).status_code == 401
    # Paired: the right key passes.
    assert client.get("/objects", headers={"X-Internal-Key": "internal-secret"}).status_code == 200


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


def _no_rating(ident, unstable, reason=None):
    return {
        "source": "exception",
        "effect": "no_rating",
        "setting": None,
        "id": ident,
        "scopeKind": "object",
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
