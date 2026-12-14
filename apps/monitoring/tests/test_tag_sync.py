# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tag-sync reconciliation (T10): template→tag bindings materialize into
per-server assignments (source='tag'), stale materialized rows are removed,
tag membership never touches manual assignments, a renamed server reaches all
its assignments and their checks (R-0420), and an unavailable hub inventory
changes nothing (None ≠ empty list)."""

import json
import logging
import uuid
from datetime import datetime

import httpx
import pytest
from fastapi import BackgroundTasks
from sqlalchemy.orm import sessionmaker

from app import tag_sync as tag_sync_mod
from app.core.actor import Actor
from app.models import (
    MonitorAgentLiveness,
    MonitorCheck,
    MonitorException,
    MonitorServerTag,
    MonitorTemplate,
    MonitorTemplateAssignment,
    MonitorTemplateTagAssignment,
)
from app.routers import checks as checks_router
from app.schemas import CheckUpdate
from app.tag_sync import fetch_inventory, sync_tag_assignments
from app.template_sync import apply_template


@pytest.fixture()
def db(monkeypatch, db_engine):
    # apply/remove_template mutate the scheduler — neutralize like test_template_sync.
    import app.template_sync as ts

    monkeypatch.setattr(ts, "add_check", lambda *a, **k: None)
    monkeypatch.setattr(ts, "remove_check", lambda *a, **k: None)
    # So does a user's change through the check routes.
    monkeypatch.setattr(checks_router, "add_check", lambda *a, **k: None)
    monkeypatch.setattr(checks_router, "remove_check", lambda *a, **k: None)
    # Each test starts without a missing server; the cleanup tests clean up at once, the
    # grace of R-2004 has its own test that sets it.
    monkeypatch.setattr(tag_sync_mod, "_missing_since", {})
    monkeypatch.setattr(tag_sync_mod, "ORPHAN_GRACE_SECONDS", 0)

    session = sessionmaker(bind=db_engine)()
    try:
        yield session
    finally:
        session.close()


def _template(db, tid="tpl-1", defs=None):
    db.add(
        MonitorTemplate(
            id=tid,
            name="T",
            check_definitions=json.dumps(defs or []),
            alert_definitions="[]",
        )
    )
    db.commit()
    return tid


def _bind(db, tid, tag):
    db.add(MonitorTemplateTagAssignment(id=str(uuid.uuid4()), template_id=tid, tag=tag))
    db.commit()


def _srv(sid, tags):
    return {"id": sid, "hostname": f"h-{sid}", "name": f"n-{sid}", "tags": tags}


def _assignments(db):
    return {(a.template_id, a.server_id): a for a in db.query(MonitorTemplateAssignment).all()}


def test_materializes_assignments_for_tagged_servers(db):
    tid = _template(
        db,
        defs=[
            {
                "def_id": "d1",
                "name": "Ping {{hostname}}",
                "check_type": "ping",
                "config": {"target": "{{hostname}}"},
                "interval": "5m",
                "severity": "critical",
                "consecutive_fails": 3,
                "enabled": True,
            }
        ],
    )
    _bind(db, tid, "web")

    result = sync_tag_assignments(db, [_srv("srv-1", ["web"]), _srv("srv-2", ["db"])])
    assert result == {"created": 1, "removed": 0, "refreshed": 0}

    rows = _assignments(db)
    assert set(rows) == {(tid, "srv-1")}
    assert rows[(tid, "srv-1")].source == "tag"
    # apply_template materialized the checks with substituted variables.
    check = db.query(MonitorCheck).filter_by(server_id="srv-1").one()
    assert check.name == "Ping h-srv-1"

    # Idempotent second run.
    assert sync_tag_assignments(db, [_srv("srv-1", ["web"]), _srv("srv-2", ["db"])]) == {
        "created": 0,
        "removed": 0,
        "refreshed": 0,
    }


def test_removes_stale_materialized_assignment(db):
    tid = _template(db)
    _bind(db, tid, "web")
    sync_tag_assignments(db, [_srv("srv-1", ["web"])])
    assert (tid, "srv-1") in _assignments(db)

    # Server loses the tag -> materialized row disappears.
    result = sync_tag_assignments(db, [_srv("srv-1", [])])
    assert result == {"created": 0, "removed": 1, "refreshed": 0}
    assert _assignments(db) == {}


def test_manual_assignment_is_never_touched(db):
    tid = _template(db)
    # Names as in the inventory: a rename does reach manual rows (tested below).
    db.add(
        MonitorTemplateAssignment(
            id="man-1",
            template_id=tid,
            server_id="srv-1",
            server_hostname="h-srv-1",
            server_name="n-srv-1",
            source="manual",
        )
    )
    db.commit()

    # Desired pair already covered manually -> no duplicate, no conversion.
    _bind(db, tid, "web")
    assert sync_tag_assignments(db, [_srv("srv-1", ["web"])]) == {
        "created": 0,
        "removed": 0,
        "refreshed": 0,
    }
    assert _assignments(db)[(tid, "srv-1")].source == "manual"

    # Binding gone, server untagged -> the manual row still stays.
    db.query(MonitorTemplateTagAssignment).delete()
    db.commit()
    assert sync_tag_assignments(db, [_srv("srv-1", [])]) == {
        "created": 0,
        "removed": 0,
        "refreshed": 0,
    }
    assert (tid, "srv-1") in _assignments(db)


def test_unavailable_inventory_changes_nothing(db, monkeypatch):
    import app.tag_sync as tag_sync_mod

    tid = _template(db)
    _bind(db, tid, "web")
    sync_tag_assignments(db, [_srv("srv-1", ["web"])])

    # Hub down: fetch yields None -> sync must be a no-op returning None —
    # NOT tear down the materialized assignments like an empty inventory would.
    monkeypatch.setattr(tag_sync_mod, "fetch_inventory", lambda: None)
    assert sync_tag_assignments(db) is None
    assert (tid, "srv-1") in _assignments(db)


def test_binding_for_deleted_template_is_skipped(db, monkeypatch, caplog):
    tid = _template(db)
    _bind(db, tid, "web")
    # The template goes between reading the bindings and loading it. Deleting the row
    # cannot stage that: the foreign key cascades the binding away with it.
    real_get = db.get
    monkeypatch.setattr(
        db, "get", lambda model, ident, **kw: None if ident == tid else real_get(model, ident, **kw)
    )
    assert db.query(MonitorTemplateTagAssignment).filter_by(template_id=tid).count() == 1

    # Skipped, not tried: applying a missing template would fail into the logged
    # catch-all and end with the same counts.
    with caplog.at_level(logging.ERROR, logger="monitor.tag_sync"):
        assert sync_tag_assignments(db, [_srv("srv-1", ["web"])]) == {
            "created": 0,
            "removed": 0,
            "refreshed": 0,
        }
    assert _assignments(db) == {}
    assert caplog.records == []


def test_malformed_inventory_entries_are_ignored(db):
    tid = _template(db)
    _bind(db, tid, "web")
    inventory = ["not-a-dict", {"tags": ["web"]}, _srv("srv-1", ["web"])]
    assert sync_tag_assignments(db, inventory) == {"created": 1, "removed": 0, "refreshed": 0}
    assert set(_assignments(db)) == {(tid, "srv-1")}


# --- a renamed server reaches its existing assignments (R-0420) -----------------

PING_DEF = {
    "def_id": "ping",
    "name": "Ping {{server_name}}",
    "check_type": "ping",
    "config": {"host": "{{hostname}}"},
    "interval": "5m",
    "severity": "critical",
}


def _renamed(sid, tags):
    return {"id": sid, "hostname": "web02.example", "name": "Web 02", "tags": tags}


def _apply(db, tid, server_id, hostname, name):
    apply_template(db, db.get(MonitorTemplate, tid), server_id, hostname, name)


def test_renamed_server_refreshes_its_tag_and_manual_assignments(db):
    tagged = _template(db, "tpl-tag", [PING_DEF])
    manual = _template(db, "tpl-man", [PING_DEF])
    _bind(db, tagged, "web")
    sync_tag_assignments(db, [_srv("srv-1", ["web"])])
    _apply(db, manual, "srv-1", "h-srv-1", "n-srv-1")

    result = sync_tag_assignments(db, [_renamed("srv-1", ["web"])])

    assert result == {"created": 0, "removed": 0, "refreshed": 2}
    rows = _assignments(db)
    for tid in (tagged, manual):
        row = rows[(tid, "srv-1")]
        assert (row.server_hostname, row.server_name) == ("web02.example", "Web 02")
        check = db.query(MonitorCheck).filter_by(template_id=tid).one()
        assert check.name == "Ping Web 02"
        assert json.loads(check.config) == {"host": "web02.example"}
    assert (rows[(tagged, "srv-1")].source, rows[(manual, "srv-1")].source) == ("tag", "manual")

    # Idempotent second run.
    assert sync_tag_assignments(db, [_renamed("srv-1", ["web"])]) == {
        "created": 0,
        "removed": 0,
        "refreshed": 0,
    }


def test_rename_keeps_a_name_the_user_changed(db):
    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-1", "h-srv-1", "n-srv-1")
    cid = db.query(MonitorCheck).one().id
    checks_router.update_check(cid, CheckUpdate(name="My ping"), BackgroundTasks(), db, Actor())

    assert sync_tag_assignments(db, [_renamed("srv-1", [])])["refreshed"] == 1

    check = db.get(MonitorCheck, cid)
    assert check.name == "My ping"
    assert json.loads(check.config) == {"host": "web02.example"}
    assert json.loads(check.overridden_fields) == ["name"]


@pytest.mark.parametrize(
    ("hostname", "name", "check_name", "config"),
    [
        ("old.example", "New", "Ping New", {"host": "old.example"}),
        ("new.example", "Old", "Ping Old", {"host": "new.example"}),
    ],
    ids=["name-only", "hostname-only"],
)
def test_rename_of_one_field_alone_refreshes_the_assignment(db, hostname, name, check_name, config):
    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-1", "old.example", "Old")

    inventory = [{"id": "srv-1", "hostname": hostname, "name": name, "tags": []}]
    assert sync_tag_assignments(db, inventory) == {"created": 0, "removed": 0, "refreshed": 1}

    row = _assignments(db)[(tid, "srv-1")]
    assert (row.server_hostname, row.server_name) == (hostname, name)
    check = db.query(MonitorCheck).one()
    assert check.name == check_name
    assert json.loads(check.config) == config


def test_server_missing_from_the_inventory_is_cleaned_up(db):
    """R-1697: the hub's one cleanup call after a deletion may have failed; the sync clears
    what is left of a server the inventory no longer lists, manual rows included."""
    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-9", "old.example", "Old")
    _apply(db, tid, "srv-1", "h.example", "H")
    db.add(MonitorAgentLiveness(server_id="srv-9", last_report_at=datetime(2026, 1, 1)))
    db.commit()

    assert sync_tag_assignments(db, [_renamed("srv-1", [])]) == {
        "created": 0,
        "removed": 0,
        "refreshed": 1,
    }
    assert set(_assignments(db)) == {(tid, "srv-1")}
    assert [c.server_id for c in db.query(MonitorCheck).all()] == ["srv-1"]
    assert db.query(MonitorAgentLiveness).count() == 0


def test_server_left_only_in_an_exception_is_cleaned_up(db):
    """R-1636: an exception of a deleted server counts as what is left of it, an ended one
    too; an exception of all servers names none."""
    db.add(
        MonitorException(
            id="e-9",
            scope_kind="server",
            server_id="srv-9",
            effect="no_notify",
            duration_kind="permanent",
            origin="api",
            ended_at=datetime(2026, 1, 1),
        )
    )
    db.add(
        MonitorException(
            id="e-all",
            scope_kind="all",
            effect="no_notify",
            duration_kind="permanent",
            origin="api",
        )
    )
    db.commit()

    sync_tag_assignments(db, [_renamed("srv-1", [])])

    assert [e.id for e in db.query(MonitorException)] == ["e-all"]


@pytest.mark.parametrize("inventory", [[], None], ids=["empty", "unavailable"])
def test_empty_or_unavailable_inventory_cleans_up_nothing(db, monkeypatch, inventory):
    import app.tag_sync as tag_sync_mod

    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-9", "old.example", "Old")
    monkeypatch.setattr(tag_sync_mod, "fetch_inventory", lambda: inventory)

    sync_tag_assignments(db)

    assert (tid, "srv-9") in _assignments(db)
    assert db.query(MonitorCheck).count() == 1


def test_failed_orphan_cleanup_does_not_stop_the_next(db, monkeypatch, caplog):
    import app.tag_sync as tag_sync_mod
    from app.server_cleanup import cleanup_server

    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-8", "a.example", "A")
    _apply(db, tid, "srv-9", "b.example", "B")

    def flaky(session, server_id, **kwargs):
        if server_id == "srv-8":
            raise RuntimeError("boom")
        return cleanup_server(session, server_id, **kwargs)

    monkeypatch.setattr(tag_sync_mod, "cleanup_server", flaky)
    with caplog.at_level(logging.ERROR, logger="monitor.tag_sync"):
        sync_tag_assignments(db, [_srv("srv-1", [])])

    assert set(_assignments(db)) == {(tid, "srv-8")}
    assert "srv-8" in caplog.text


def test_orphan_cleanup_does_not_wait_for_the_hub(db, monkeypatch):
    """R-1763: the all-clears of a deleted server go to the hub without holding up the sync."""
    import threading
    from types import SimpleNamespace

    from app import alerter, server_cleanup

    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-9", "old.example", "Old")
    clear = SimpleNamespace(check=SimpleNamespace(id="c-9"), shown="critical", msg="gone")
    monkeypatch.setattr(server_cleanup, "deleted_all_clear", lambda session, check: clear)
    sync_returned = threading.Event()
    hub_answered = threading.Event()
    waited_for_the_sync: list[bool] = []

    def hung_hub(*args, **kwargs):
        # Without the fix the sync itself waits here, so the 30 s run out before it returns.
        waited_for_the_sync.append(sync_returned.wait(30))
        hub_answered.set()
        return True

    monkeypatch.setattr(alerter, "emit_to_hub", hung_hub)

    sync_tag_assignments(db, [_srv("srv-1", [])])
    sync_returned.set()

    assert hub_answered.wait(30)
    assert waited_for_the_sync == [True]
    assert db.query(MonitorCheck).count() == 0


def test_failed_all_clears_of_an_orphan_are_logged(monkeypatch, caplog):
    import app.tag_sync as tag_sync_mod

    def broken(clears):
        raise RuntimeError("hub gone")

    monkeypatch.setattr(tag_sync_mod, "send_all_clears", broken)
    with caplog.at_level(logging.ERROR, logger="monitor.tag_sync"):
        tag_sync_mod._send_clears([object()])

    assert "all-clears of a deleted server failed" in caplog.text


def test_unavailable_inventory_refreshes_nothing(db, monkeypatch):
    import app.tag_sync as tag_sync_mod

    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-1", "old.example", "Old")

    monkeypatch.setattr(tag_sync_mod, "fetch_inventory", lambda: None)
    assert sync_tag_assignments(db) is None
    row = _assignments(db)[(tid, "srv-1")]
    assert (row.server_hostname, row.server_name) == ("old.example", "Old")
    assert json.loads(db.query(MonitorCheck).one().config) == {"host": "old.example"}


def test_failed_refresh_keeps_the_old_names_and_the_sync_goes_on(db, monkeypatch):
    import app.tag_sync as tag_sync_mod

    tid = _template(db, defs=[PING_DEF])
    _bind(db, tid, "web")
    _apply(db, tid, "srv-1", "old.example", "Old")

    def boom(*_a, **_k):
        raise RuntimeError("sync failed")

    monkeypatch.setattr(tag_sync_mod, "sync_assignment", boom)
    # srv-2 is new: its assignment is created although the refresh of srv-1 fails.
    result = sync_tag_assignments(db, [_renamed("srv-1", ["web"]), _srv("srv-2", ["web"])])

    assert result == {"created": 1, "removed": 0, "refreshed": 0}
    rows = _assignments(db)
    assert (rows[(tid, "srv-1")].server_hostname, rows[(tid, "srv-1")].server_name) == (
        "old.example",
        "Old",
    )
    assert (tid, "srv-2") in rows


def test_failed_refresh_does_not_stop_the_refresh_of_the_next_assignment(db, monkeypatch):
    import app.tag_sync as tag_sync_mod

    tid = _template(db, defs=[PING_DEF])
    old = {"srv-1": ("old1.example", "Old 1"), "srv-2": ("old2.example", "Old 2")}
    new = {"srv-1": ("new1.example", "New 1"), "srv-2": ("new2.example", "New 2")}
    for sid, (hostname, name) in old.items():
        _apply(db, tid, sid, hostname, name)

    real_sync = tag_sync_mod.sync_assignment
    failed = []

    def fail_first(db_, template, assignment, **_kw):
        if not failed:
            failed.append(assignment.server_id)
            raise RuntimeError("sync failed")
        real_sync(db_, template, assignment)

    monkeypatch.setattr(tag_sync_mod, "sync_assignment", fail_first)
    inventory = [{"id": sid, "hostname": h, "name": n, "tags": []} for sid, (h, n) in new.items()]
    assert sync_tag_assignments(db, inventory) == {"created": 0, "removed": 0, "refreshed": 1}

    # Whichever pair the sync reaches first fails and keeps its old names and
    # checks; the one after it is refreshed all the same.
    (failed_sid,) = failed
    (refreshed_sid,) = set(old) - {failed_sid}
    rows = _assignments(db)
    for sid, (hostname, name) in (
        (failed_sid, old[failed_sid]),
        (refreshed_sid, new[refreshed_sid]),
    ):
        row = rows[(tid, sid)]
        assert (row.server_hostname, row.server_name) == (hostname, name)
        check = db.query(MonitorCheck).filter_by(server_id=sid).one()
        assert check.name == f"Ping {name}"
        assert json.loads(check.config) == {"host": hostname}


# --- server tags (R-1885) -------------------------------------------------------


def _tags(db):
    return {(t.server_id, t.tag) for t in db.query(MonitorServerTag).all()}


def test_stores_the_tags_of_each_server(db):
    sync_tag_assignments(db, [_srv("srv-1", ["web", "db"]), _srv("srv-2", [])])

    assert _tags(db) == {("srv-1", "web"), ("srv-1", "db")}


def test_changed_tags_replace_the_stored_ones(db):
    sync_tag_assignments(db, [_srv("srv-1", ["web", "db"]), _srv("srv-2", ["web"])])

    sync_tag_assignments(db, [_srv("srv-1", ["db", "prod"]), _srv("srv-2", [])])

    assert _tags(db) == {("srv-1", "db"), ("srv-1", "prod")}


def test_malformed_tags_are_not_stored(db):
    sync_tag_assignments(
        db,
        [
            _srv("srv-1", ["ok", "ok", 7, "", "x" * 101, "x" * 100]),
            _srv("srv-2", "web"),
            {"id": "srv-3", "hostname": "h", "name": "n"},
        ],
    )

    assert _tags(db) == {("srv-1", "ok"), ("srv-1", "x" * 100)}


@pytest.mark.parametrize("inventory", [[], None], ids=["empty", "unavailable"])
def test_empty_or_unavailable_inventory_keeps_the_tags(db, monkeypatch, inventory):
    import app.tag_sync as tag_sync_mod

    sync_tag_assignments(db, [_srv("srv-1", ["web"])])
    monkeypatch.setattr(tag_sync_mod, "fetch_inventory", lambda: inventory)

    sync_tag_assignments(db)

    assert _tags(db) == {("srv-1", "web")}


def test_server_missing_from_the_inventory_loses_its_tags(db):
    sync_tag_assignments(db, [_srv("srv-1", ["web"]), _srv("srv-9", ["web", "db"])])

    sync_tag_assignments(db, [_srv("srv-1", ["web"])])

    assert _tags(db) == {("srv-1", "web")}


def test_cleanup_server_drops_the_tags_of_the_server(db):
    from app.server_cleanup import cleanup_server

    sync_tag_assignments(db, [_srv("srv-1", ["web"]), _srv("srv-9", ["web", "db"])])

    cleanup_server(db, "srv-9")

    assert _tags(db) == {("srv-1", "web")}


def test_failed_tag_store_is_logged_and_the_sync_goes_on(db, monkeypatch, caplog):
    import app.tag_sync as tag_sync_mod

    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-9", "old.example", "Old")

    def broken(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tag_sync_mod, "MonitorServerTag", broken)
    with caplog.at_level(logging.ERROR, logger="monitor.tag_sync"):
        sync_tag_assignments(db, [_srv("srv-1", ["web"])])

    assert "storing the server tags failed" in caplog.text
    assert _tags(db) == set()
    assert _assignments(db) == {}


def _hub(monkeypatch, handler):
    """Point fetch_inventory at a hub that answers with `handler`. The request goes through
    a real httpx client on a MockTransport, with the arguments fetch_inventory passes, so a
    redirect is followed or not exactly as it would be on the wire."""
    monkeypatch.setattr(tag_sync_mod, "SERVER_HUB_URL", "https://hub.example")
    monkeypatch.setattr(tag_sync_mod, "INTERNAL_API_KEY", "internal-key")
    requests: list[httpx.Request] = []

    def _answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    def _get(url, *, headers, timeout, follow_redirects):
        with httpx.Client(
            transport=httpx.MockTransport(_answer), follow_redirects=follow_redirects
        ) as client:
            return client.get(url, headers=headers, timeout=timeout)

    monkeypatch.setattr(tag_sync_mod.httpx, "get", _get)
    return requests


def test_fetch_inventory_returns_the_list_and_sends_the_internal_key(monkeypatch):
    inventory = [{"id": "srv-1", "name": "web01"}]
    requests = _hub(monkeypatch, lambda request: httpx.Response(200, json=inventory))

    assert fetch_inventory() == inventory
    assert [str(r.url) for r in requests] == ["https://hub.example/api/internal/servers"]
    assert requests[0].headers["X-Internal-Key"] == "internal-key"


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(lambda request: httpx.Response(500, json=[]), id="status-500"),
        pytest.param(lambda request: httpx.Response(200, json={"detail": "x"}), id="not-a-list"),
        pytest.param(lambda request: httpx.Response(200, text="not json"), id="not-json"),
        pytest.param(
            # The target answers 200 with a list: followed, the redirect would yield one.
            lambda request: (
                httpx.Response(200, json=[{"id": "srv-9"}])
                if request.url.host == "other.example"
                else httpx.Response(302, headers={"Location": "https://other.example/"})
            ),
            id="redirect-not-followed",
        ),
    ],
)
def test_fetch_inventory_is_unknown_not_empty_on_a_bad_answer(monkeypatch, answer):
    # None means "unknown", so the sync leaves every assignment alone; [] would tear them down.
    _hub(monkeypatch, answer)

    assert fetch_inventory() is None


def test_fetch_inventory_is_unknown_when_the_hub_is_unreachable(monkeypatch):
    def _refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _hub(monkeypatch, _refuse)

    assert fetch_inventory() is None


@pytest.mark.parametrize(
    "url,key", [("", "internal-key"), ("https://hub.example", "")], ids=["no-url", "no-key"]
)
def test_fetch_inventory_without_hub_url_or_key_sends_nothing(monkeypatch, url, key):
    requests = _hub(monkeypatch, lambda request: httpx.Response(200, json=[]))
    monkeypatch.setattr(tag_sync_mod, "SERVER_HUB_URL", url)
    monkeypatch.setattr(tag_sync_mod, "INTERNAL_API_KEY", key)

    assert fetch_inventory() is None
    assert requests == []


def test_server_missing_is_cleaned_up_only_after_the_grace(db, monkeypatch):
    """R-2004: one inventory without a server deletes nothing; it goes once it has been
    missing for the grace, and an inventory that lists it again restarts the wait."""
    clock = [1000.0]
    monkeypatch.setattr(tag_sync_mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(tag_sync_mod, "ORPHAN_GRACE_SECONDS", 24 * 3600)
    tid = _template(db, defs=[PING_DEF])
    _apply(db, tid, "srv-9", "old.example", "Old")
    without, with_it = [_srv("srv-1", [])], [_srv("srv-1", []), _srv("srv-9", [])]

    sync_tag_assignments(db, without)
    clock[0] += 23 * 3600
    sync_tag_assignments(db, without)
    assert (tid, "srv-9") in _assignments(db)

    sync_tag_assignments(db, with_it)
    clock[0] += 2 * 3600
    sync_tag_assignments(db, without)
    assert (tid, "srv-9") in _assignments(db)

    clock[0] += 24 * 3600
    sync_tag_assignments(db, without)
    assert (tid, "srv-9") not in _assignments(db)
    assert db.query(MonitorCheck).count() == 0
