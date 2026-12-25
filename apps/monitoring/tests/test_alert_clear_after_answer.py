# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""R-2510: a route or sync that deletes checks sends the all-clears of their open alarms
after its answer is out (R-1622, R-2136): the tag routes, the tag sync, the cleanup of a
server the inventory no longer lists, and taking a standard template's update. The hub
may take seconds for each one; the caller must not wait for it."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid

import pytest
from fastapi import BackgroundTasks
from sqlalchemy.orm import sessionmaker

from app import alerter, builtin_templates, tag_sync, template_sync
from app.models import (
    MonitorCheck,
    MonitorSeedState,
    MonitorState,
    MonitorTemplate,
    MonitorTemplateTagAssignment,
)
from app.routers import templates as templates_router
from app.schemas import TemplateTagAssign
from app.tag_sync import sync_tag_assignments
from app.template_sync import apply_template

PING = {
    "def_id": "ping",
    "name": "Ping {{server_name}}",
    "check_type": "ping",
    "config": {"host": "{{hostname}}"},
    "interval": "5m",
    "severity": "critical",
}
HTTP = {**PING, "def_id": "http", "name": "HTTP {{server_name}}", "check_type": "http",
        "config": {"url": "https://{{hostname}}"}}  # fmt: skip
INVENTORY = [{"id": "srv-1", "hostname": "web01.example", "name": "Web 01", "tags": ["web"]}]


@pytest.fixture()
def db(monkeypatch, db_engine):
    session = sessionmaker(bind=db_engine)()
    session.add(MonitorSeedState(slug=template_sync.OVERRIDE_BASELINE_KEY))
    session.commit()
    monkeypatch.setattr(template_sync, "add_check", lambda *args, **kwargs: None)
    monkeypatch.setattr(template_sync, "remove_check", lambda *args, **kwargs: None)
    monkeypatch.setattr(tag_sync, "_missing_since", {})
    monkeypatch.setattr(tag_sync, "ORPHAN_GRACE_SECONDS", 0)
    monkeypatch.setattr(tag_sync, "fetch_inventory", lambda: INVENTORY)
    yield session
    session.close()


@pytest.fixture()
def hub(monkeypatch):
    """A hub that keeps (new_status, title) of each POST in ``posts``; with ``gate``
    cleared a POST waits for it (at most 30 s), as a slow hub does."""
    hub = type("Hub", (), {})()
    hub.posts = []
    hub.gate = threading.Event()
    hub.gate.set()

    def post(payload, label):
        hub.gate.wait(30)
        hub.posts.append((payload["new_status"], payload["title"]))
        return True

    monkeypatch.setattr(alerter, "post_hub_event", post)
    return hub


def _critical_ping(db):
    """The bell shows critical of the ping check; the other checks show nothing."""
    for check in db.query(MonitorCheck).filter(MonitorCheck.template_def_id == "ping"):
        state = db.get(MonitorState, check.id)
        state.status = state.notified_status = state.hub_status = "critical"
    db.commit()


def _template(db, *defs, **columns):
    tpl = MonitorTemplate(
        id=str(uuid.uuid4()), name="Linux Base", check_definitions=json.dumps(list(defs)),
        alert_definitions="[]", **columns,
    )  # fmt: skip
    db.add(tpl)
    db.commit()
    return tpl


def _tagged(db):
    """A template bound to the tag web whose checks the tag sync put on srv-1."""
    tpl = _template(db, PING, HTTP)
    db.add(MonitorTemplateTagAssignment(id=str(uuid.uuid4()), template_id=tpl.id, tag="web"))
    db.commit()
    assert sync_tag_assignments(db)["created"] == 1
    _critical_ping(db)
    return tpl


def _closed(hub):
    return [(status, title.endswith(": check deleted")) for status, title in hub.posts]


def _after_the_answer(hub, tasks):
    assert hub.posts == []
    asyncio.run(tasks())
    assert _closed(hub) == [("ok", True)]


def test_unbinding_a_tag_sends_the_all_clears_after_the_answer(db, hub):
    tpl = _tagged(db)
    tasks = BackgroundTasks()

    templates_router.unassign_template_tag(tpl.id, "web", tasks, db)

    assert db.query(MonitorCheck).count() == 0
    _after_the_answer(hub, tasks)


def test_the_tag_sync_route_sends_the_all_clears_after_the_answer(db, hub):
    tpl = _tagged(db)
    db.query(MonitorTemplateTagAssignment).filter_by(template_id=tpl.id).delete()
    db.commit()
    tasks = BackgroundTasks()

    result = templates_router.trigger_tag_sync(tasks, db)

    assert result["removed"] == 1
    _after_the_answer(hub, tasks)


def test_binding_a_tag_goes_through_the_same_background_task(db, hub, monkeypatch):
    # The bind route syncs as well; what a sync removes goes after its answer too. A
    # server that changed its tag leaves the binding's reach while the route runs.
    tpl = _tagged(db)
    other = _template(db, HTTP)
    monkeypatch.setattr(tag_sync, "fetch_inventory", lambda: [{**INVENTORY[0], "tags": ["db"]}])
    tasks = BackgroundTasks()

    templates_router.assign_template_tag(other.id, TemplateTagAssign(tag="db"), tasks, db)

    assert db.query(MonitorCheck).filter_by(template_id=tpl.id).count() == 0
    _after_the_answer(hub, tasks)


def test_the_cleanup_of_a_server_gone_from_the_inventory_does_not_wait_for_the_hub(db, hub):
    # R-1697, R-2004: a server the inventory no longer lists is cleaned up by the sync;
    # the hub calls run in a thread, so a hub that does not answer holds nothing up.
    # A manual assignment: the sync removes only tag ones itself, and without waiting
    # for the hub that is the route's business (the tests above).
    apply_template(db, _template(db, PING, HTTP), "srv-1", "web01.example", "Web 01")
    _critical_ping(db)
    hub.gate.clear()

    result = sync_tag_assignments(db, [{"id": "srv-2", "hostname": "h", "name": "H", "tags": []}])

    assert result is not None
    assert hub.posts == []  # the sync returned while the hub still waits
    assert db.query(MonitorCheck).count() == 0
    hub.gate.set()
    deadline = time.monotonic() + 30
    while not hub.posts and time.monotonic() < deadline:
        time.sleep(0.01)
    assert _closed(hub) == [("ok", True)]


def test_taking_a_standard_update_sends_the_all_clears_after_the_answer(db, hub, monkeypatch):
    shipped = {
        "slug": "linux-test",
        "version": 2,
        "check_definitions": [HTTP],
        "alert_definitions": [],
    }
    monkeypatch.setattr(builtin_templates, "BUILTIN_TEMPLATES", [shipped])
    tpl = _template(db, PING, HTTP, builtin_slug="linux-test", builtin_version=1)
    apply_template(db, tpl, "srv-1", "web01.example", "Web 01")
    _critical_ping(db)
    tasks = BackgroundTasks()

    result = templates_router.take_builtin_update(tpl.id, tasks, db)

    assert result["syncResult"]["deleted"] == 1
    _after_the_answer(hub, tasks)
