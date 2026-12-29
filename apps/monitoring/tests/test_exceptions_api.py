# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The exception API (R-1636, ADR 0004 §7): create, full update, end instead of delete,
the list with and without ended ones and its filters, every refused combination (422),
the retention of ended exceptions, and an exception made here muting a check; the skip
and the no_rating on objects (R-1637), and a skip switching its check; the skip with a
duration, or of a check type, a server or a tag (R-1903); the scopes rule
and tag, the bound and the conditional exception, the review mark and what the list says
of each one: its state, the objects it takes in and why it is up for review
(docs/features/arch-monitoring-neu-p2b.md)."""

import json
import re
from datetime import datetime, timedelta

import pytest

from app import scheduler as sched
from app.alerter import muted_reason
from app.core.time import utcnow_naive
from app.exception_scope import OBJECT_KINDS, check_runs, check_skips
from app.models import (
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
)

from ._helpers import seed_bell_check


def _check(factory, check_id="c1", server_id="srv-1", check_type="ping"):
    with factory() as db:
        db.add(
            MonitorCheck(
                id=check_id,
                name=check_id,
                server_id=server_id,
                check_type=check_type,
                config="{}",
                interval="5m",
                severity="critical",
            )
        )
        db.commit()


def _payload(**over):
    p = {
        "scope_kind": "check_type",
        "scope_value": "ping",
        "effect": "no_notify",
        "duration_kind": "permanent",
    }
    p.update(over)
    return p


# A condition on the service k1 of c1 (srv-1); the router wants it present there.
_COND = {"check_id": "c1", "object_key": "k1", "field": "status", "value": "ok"}


def _row(factory, exception_id):
    with factory() as db:
        row = db.get(MonitorException, exception_id)
        db.expunge(row)
        return row


def test_crud_roundtrip(client_db):
    client, _ = client_db
    created = client.post("/exceptions", json=_payload(reason="flaky ping"))
    assert created.status_code == 201
    body = created.json()
    eid = body["id"]
    expected = {
        "scopeKind": "check_type",
        "scopeValue": "ping",
        "serverId": None,
        "objectKind": None,
        "objectPattern": None,
        "unstable": False,
        "effect": "no_notify",
        "durationKind": "permanent",
        "reason": "flaky ping",
        "enabled": True,
        "origin": "api",
        "updatedAt": None,
        "endedAt": None,
        "ruleKey": None,
        "tag": None,
        "boundMetric": None,
        "boundValue": None,
        "condition": None,
        "reviewedAt": None,
        "reviewedBy": None,
        "reviewedById": None,
        "state": "active",
        "stateReason": None,
        # No check of the type has an object: nothing it is about.
        "affected": 0,
        "reviewReason": "no_object",
    }
    assert {k: body[k] for k in expected} == expected
    assert body["createdAt"]
    assert [e["id"] for e in client.get("/exceptions").json()] == [eid]

    weekly = _payload(
        scope_kind="server",
        scope_value="srv-2",
        duration_kind="weekly",
        weekdays=[6, 6, 0],
        start_time="02:00",
        duration_minutes=60,
        timezone="Europe/Berlin",
    )
    updated = client.put(f"/exceptions/{eid}", json=weekly)
    assert updated.status_code == 200
    body = updated.json()
    assert (body["scopeKind"], body["scopeValue"], body["serverId"]) == ("server", "srv-2", "srv-2")
    assert (body["weekdays"], body["startTime"], body["durationMinutes"]) == ([0, 6], "02:00", 60)
    assert body["updatedAt"]
    assert body["reason"] is None  # a full update: what the payload leaves out is gone

    assert client.delete(f"/exceptions/{eid}").status_code == 204
    assert client.get("/exceptions").json() == []
    ended = client.get("/exceptions", params={"include_ended": True}).json()
    assert [e["id"] for e in ended] == [eid]
    assert ended[0]["endedAt"]

    assert client.put(f"/exceptions/{eid}", json=_payload()).status_code == 409
    assert client.delete(f"/exceptions/{eid}").status_code == 409
    assert client.put("/exceptions/nope", json=_payload()).status_code == 404
    assert client.delete("/exceptions/nope").status_code == 404


def test_a_check_exception_carries_the_checks_server(client_db):
    client, factory = client_db
    _check(factory)
    body = client.post("/exceptions", json=_payload(scope_kind="check", scope_value="c1")).json()
    assert (body["scopeKind"], body["scopeValue"], body["serverId"]) == ("check", "c1", "srv-1")
    row = _row(factory, body["id"])
    assert (row.check_id, row.check_type, row.server_id) == ("c1", None, "srv-1")


def test_a_new_scope_clears_the_old_one(client_db):
    client, factory = client_db
    _check(factory)
    eid = client.post("/exceptions", json=_payload(scope_kind="check", scope_value="c1")).json()[
        "id"
    ]
    client.put(f"/exceptions/{eid}", json=_payload(scope_kind="all", scope_value=""))
    row = _row(factory, eid)
    assert (row.scope_kind, row.check_id, row.check_type, row.server_id) == (
        "all",
        None,
        None,
        None,
    )


def test_filters_and_order(client_db):
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _check(factory, "c2", "srv-2")
    with factory() as db:
        for eid, minute, scope in (
            ("e-c2", 3, {"scope_kind": "check", "check_id": "c2", "server_id": "srv-2"}),
            ("e-s1", 1, {"scope_kind": "server", "server_id": "srv-1"}),
            ("e-c1", 2, {"scope_kind": "check", "check_id": "c1", "server_id": "srv-1"}),
            ("e-all", 0, {"scope_kind": "all"}),
        ):
            db.add(
                MonitorException(
                    id=eid,
                    effect="no_notify",
                    duration_kind="permanent",
                    origin="api",
                    created_at=datetime(2026, 11, 25, 12, minute),
                    **scope,
                )
            )
        db.commit()

    def listed(**params):
        return [e["id"] for e in client.get("/exceptions", params=params).json()]

    assert listed() == ["e-all", "e-s1", "e-c1", "e-c2"]
    assert listed(server_id="srv-1") == ["e-s1", "e-c1"]
    assert listed(check_id="c2") == ["e-c2"]
    assert listed(server_id="srv-1", check_id="c2") == []

    # limit and offset page the filtered list; X-Total-Count counts all of it (R-2135).
    page = client.get("/exceptions", params={"limit": 2, "offset": 1})
    assert [e["id"] for e in page.json()] == ["e-s1", "e-c1"]
    assert page.headers["X-Total-Count"] == "4"
    page = client.get("/exceptions", params={"server_id": "srv-1", "limit": 1})
    assert [e["id"] for e in page.json()] == ["e-s1"]
    assert page.headers["X-Total-Count"] == "2"
    assert client.get("/exceptions").headers["X-Total-Count"] == "4"


@pytest.mark.parametrize(
    "over",
    [
        {"effect": "no_rating", "scope_kind": "all", "scope_value": None},
        {"effect": "mute_me"},
        {"scope_kind": "object"},
        {"scope_kind": "rule"},
        {"scope_kind": "tag", "scope_value": None},
        {"scope_kind": "tag", "scope_value": "x" * 101},
        {"scope_kind": "server", "scope_value": "srv-1", "tag": "web"},
        {"tag": "x" * 101},
        {"rule_key": "slow"},
        {"bound_metric": "size"},
        {"bound_value": 5},
        {"condition": _COND},
        {"scope_kind": "all", "scope_value": "", "condition": _COND},
        {"scope_kind": "tag", "scope_value": "web", "condition": _COND},
        {"condition": {**_COND, "field": ""}},
        {"scope_kind": "cluster"},
        {"duration_kind": "sometimes"},
        {"scope_kind": "check", "scope_value": "c-unknown"},
        {"scope_kind": "check", "scope_value": None},
        {"scope_kind": "check_type", "scope_value": "nope"},
        {"scope_kind": "server", "scope_value": ""},
        {"scope_kind": "all", "scope_value": "srv-1"},
        {"reason": "x" * 501},
        {"duration_kind": "once"},
        {
            "duration_kind": "once",
            "starts_at": "2026-11-25T14:00:00",
            "ends_at": "2026-11-25T13:00:00",
        },
        {"duration_kind": "weekly", "start_time": "02:00", "duration_minutes": 60},
        {"duration_kind": "weekly", "weekdays": [7], "start_time": "02:00", "duration_minutes": 60},
        {"duration_kind": "weekly", "weekdays": [1], "start_time": "24:00", "duration_minutes": 60},
        {
            "duration_kind": "weekly",
            "weekdays": [1],
            "start_time": "02:00",
            "duration_minutes": 1441,
        },
        {"timezone": "Mars/Olympus"},
    ],
    ids=[
        "no_rating_on_all",
        "effect_mute_me",
        "scope_object",
        "scope_rule",
        "tag_without_value",
        "tag_101",
        "tag_on_a_server",
        "tag_101_on_a_check_type",
        "rule_key_without_scope_rule",
        "bound_on_a_check_type",
        "bound_value_without_metric",
        "condition_on_a_check_type",
        "condition_on_all",
        "condition_on_a_tag",
        "condition_without_field",
        "scope_cluster",
        "duration_unknown",
        "check_unknown",
        "check_without_value",
        "check_type_unknown",
        "server_without_value",
        "all_with_value",
        "reason_501",
        "once_without_end",
        "once_end_before_start",
        "weekly_without_weekdays",
        "weekly_weekday_7",
        "weekly_start_24",
        "weekly_over_a_day",
        "timezone_unknown",
    ],
)
def test_refused(client_db, over):
    client, factory = client_db
    _check(factory)
    assert client.post("/exceptions", json=_payload(**over)).status_code == 422
    eid = client.post("/exceptions", json=_payload(reason="kept")).json()["id"]
    assert client.put(f"/exceptions/{eid}", json=_payload(**over)).status_code == 422
    rows = client.get("/exceptions", params={"include_ended": True}).json()
    assert [(e["id"], e["scopeKind"], e["reason"]) for e in rows] == [(eid, "check_type", "kept")]


def test_accepted_edges(client_db):
    client, _ = client_db
    assert client.post("/exceptions", json=_payload(reason="x" * 500)).status_code == 201
    every = client.post("/exceptions", json=_payload(scope_kind="all", scope_value=""))
    assert every.status_code == 201
    assert every.json()["scopeValue"] is None


def test_once_without_start_starts_now(client_db):
    client, _ = client_db
    before = utcnow_naive().replace(microsecond=0)
    body = client.post(
        "/exceptions",
        json=_payload(duration_kind="once", ends_at=(before + timedelta(hours=2)).isoformat()),
    ).json()
    after = utcnow_naive()
    starts = datetime.fromisoformat(body["startsAt"]).replace(tzinfo=None)
    assert before <= starts <= after


def test_only_the_fields_of_the_duration_are_kept(client_db):
    client, factory = client_db
    stray = {
        "starts_at": "2026-11-25T12:00:00",
        "ends_at": "2026-11-25T14:00:00",
        "weekdays": [1],
        "start_time": "02:00",
        "duration_minutes": 60,
    }
    eid = client.post("/exceptions", json=_payload(**stray)).json()["id"]
    row = _row(factory, eid)
    fields = (row.starts_at, row.ends_at, row.weekdays, row.start_time, row.duration_minutes)
    assert fields == (None, None, None, None, None)
    client.put(f"/exceptions/{eid}", json=_payload(duration_kind="once", **stray))
    row = _row(factory, eid)
    assert (row.starts_at, row.weekdays, row.start_time) == (datetime(2026, 11, 25, 12), None, None)


def test_an_exception_made_here_mutes_the_check(client_db):
    client, factory = client_db
    _check(factory)

    def reason():
        with factory() as db:
            return muted_reason(db, db.get(MonitorCheck, "c1"), utcnow_naive())

    eid = client.post("/exceptions", json=_payload(scope_kind="check", scope_value="c1")).json()[
        "id"
    ]
    assert reason() == "exception"
    client.put(
        f"/exceptions/{eid}", json=_payload(scope_kind="check", scope_value="c1", enabled=False)
    )
    assert reason() is None
    client.put(f"/exceptions/{eid}", json=_payload(scope_kind="check", scope_value="c1"))
    assert reason() == "exception"
    client.delete(f"/exceptions/{eid}")
    assert reason() is None


def test_a_window_made_here_is_one_of_the_facade(client_db):
    client, _ = client_db
    now = utcnow_naive()
    window = _payload(
        scope_kind="server",
        scope_value="srv-1",
        duration_kind="once",
        starts_at=now.isoformat(),
        ends_at=(now + timedelta(hours=1)).isoformat(),
    )
    wid = client.post("/exceptions", json=window).json()["id"]
    client.post("/exceptions", json=_payload(scope_kind="server", scope_value="srv-1"))
    assert [(m["id"], m["serverId"]) for m in client.get("/maintenance").json()] == [(wid, "srv-1")]


def _as(actor_id, name):
    return {"X-AH-Actor-Id": actor_id, "X-AH-Actor-Name": name}


def test_the_trail_names_who_created_changed_and_ended(client_db):
    client, _ = client_db
    created = client.post("/exceptions", json=_payload(), headers=_as("user:1", "j%C3%BCrgen"))
    eid = created.json()["id"]
    assert (created.json()["createdBy"], created.json()["createdById"]) == ("jürgen", "user:1")

    updated = client.put(
        f"/exceptions/{eid}", json=_payload(), headers=_as("user:2", "anna")
    ).json()
    assert (updated["updatedBy"], updated["updatedById"]) == ("anna", "user:2")
    assert (updated["createdBy"], updated["createdById"]) == ("jürgen", "user:1")

    client.delete(f"/exceptions/{eid}", headers=_as("api_key:5", "deploy"))
    ended = client.get("/exceptions", params={"include_ended": True}).json()[0]
    assert (ended["endedBy"], ended["endedById"]) == ("deploy", "api_key:5")
    assert (ended["updatedBy"], ended["createdBy"]) == ("anna", "jürgen")


def test_ending_an_exception_the_system_ended_meanwhile_keeps_the_system_end(
    client_db, monkeypatch
):
    from app.routers import exceptions as router

    client, factory = client_db
    eid = client.post("/exceptions", json=_payload()).json()["id"]
    before = router._before

    def system_ends_first(db, row):
        # The system ends it after _open read it open, before the user's end is written.
        with factory() as other:
            other.get(MonitorException, eid).ended_at = utcnow_naive()
            other.get(MonitorException, eid).ended_by = "system"
            other.get(MonitorException, eid).ended_reason = "bound_missing"
            other.commit()
        return before(db, row)

    monkeypatch.setattr(router, "_before", system_ends_first)
    deleted = client.delete(f"/exceptions/{eid}", headers=_as("user:1", "anna"))
    assert deleted.status_code == 409
    row = client.get("/exceptions", params={"include_ended": True}).json()[0]
    assert (row["endedBy"], row["endedById"], row["stateReason"]) == (
        "system",
        None,
        "bound_missing",
    )


def test_without_actor_headers_the_trail_stays_empty(client_db):
    client, _ = client_db
    eid = client.post("/exceptions", json=_payload()).json()["id"]
    client.put(f"/exceptions/{eid}", json=_payload())
    client.delete(f"/exceptions/{eid}")
    row = client.get("/exceptions", params={"include_ended": True}).json()[0]
    trail = ("createdBy", "createdById", "updatedBy", "updatedById", "endedBy", "endedById")
    assert [row[k] for k in trail] == [None] * 6
    assert row["updatedAt"] and row["endedAt"]


def test_history_cleanup_removes_exceptions_ended_over_90_days_ago(client_db):
    _, factory = client_db  # client_db points SessionLocal at the test database
    assert sched.EXCEPTION_ENDED_RETENTION_DAYS == 90
    now = utcnow_naive()
    with factory() as db:
        for eid, ended in (
            ("old", now - timedelta(days=91)),
            ("recent", now - timedelta(days=89)),
            ("open", None),
        ):
            db.add(
                MonitorException(
                    id=eid,
                    scope_kind="all",
                    effect="no_notify",
                    duration_kind="permanent",
                    origin="api",
                    ended_at=ended,
                )
            )
        db.commit()

    sched._run_history_cleanup()

    with factory() as db:
        assert sorted(e.id for e in db.query(MonitorException)) == ["open", "recent"]


# --- skip and no_rating (R-1637) ----------------------------------------------
# A skip keeps its check from running, a no_rating keeps objects of a check from being
# rated (ADR 0004 §7); both stand until they are ended, each with its one scope.

_ONCE = {
    "duration_kind": "once",
    "starts_at": "2026-11-25T12:00:00",
    "ends_at": "2026-11-25T14:00:00",
}
_WEEKLY = {
    "duration_kind": "weekly",
    "weekdays": [1],
    "start_time": "02:00",
    "duration_minutes": 60,
}


def _skip(check_id="c1", **over):
    return {**_payload(scope_kind="check", scope_value=check_id, effect="skip"), **over}


def _no_rating(check_id="m1", kind="mount", pattern="/data*", **over):
    return {
        **_payload(
            scope_kind="object",
            scope_value=check_id,
            object_kind=kind,
            object_pattern=pattern,
            effect="no_rating",
        ),
        **over,
    }


def _cluster(cluster="pve", vmid="101", **over):
    return {
        **_payload(
            scope_kind="cluster",
            scope_value=cluster,
            object_kind="guest-backup",
            object_pattern=vmid,
            effect="no_rating",
        ),
        **over,
    }


def _checks(factory):
    """c1, c2: ping checks; m1, m2: agent_resources checks, whose objects are mounts."""
    for cid, check_type in (
        ("c1", "ping"),
        ("c2", "ping"),
        ("m1", "agent_resources"),
        ("m2", "agent_resources"),
    ):
        _check(factory, cid, check_type=check_type)


def _scheduler_calls(monkeypatch):
    from app import exception_sync
    from app.routers import exceptions as exceptions_router

    calls = []
    for module in (exceptions_router, exception_sync):
        monkeypatch.setattr(module, "add_check", lambda c, *_: calls.append(("add", c)))
        monkeypatch.setattr(module, "remove_check", lambda c: calls.append(("remove", c)))
    return calls


def _runs(factory, check_id="c1"):
    with factory() as db:
        return check_runs(db, db.get(MonitorCheck, check_id))


def _present(factory, check_id, kind, name, *, key=None, metrics=None, attributes=None, gone=False):
    """An object of ``check_id`` and, in MonitorState.object_values, its metrics and
    attributes as its check's last result left them (app.objects)."""
    key = key or f"{kind}:{name}"
    with factory() as db:
        db.add(
            MonitorObjectState(
                check_id=check_id,
                object_key=key,
                kind=kind,
                name=name,
                status="ok",
                reason="",
                since=datetime(2026, 11, 25, 12, 0),
                fail_count=0,
                stable=True,
                gone_at=datetime(2026, 11, 26, 12, 0) if gone else None,
            )
        )
        state = db.get(MonitorState, check_id)
        if state is None:
            state = MonitorState(check_id=check_id, status="ok", object_values="{}")
            db.add(state)
        values = json.loads(state.object_values or "{}")
        values[key] = {
            "metrics": [{"key": k, "value": v} for k, v in (metrics or {}).items()],
            "attributes": [{"key": k, "value": v} for k, v in (attributes or {}).items()],
        }
        state.object_values = json.dumps(values)
        db.commit()
    return key


@pytest.mark.parametrize(
    "body",
    [
        _payload(scope_kind="all", scope_value=None, effect="skip"),
        _payload(scope_kind="rule", scope_value="m1", rule_key="x", effect="skip"),
        _payload(scope_kind="server", scope_value="srv-1", effect="skip", condition=_COND),
        _skip("c-unknown"),
        _skip(object_kind="mount", object_pattern="/data"),
        _skip(condition=_COND),
        _payload(scope_kind="check", scope_value="m1", effect="no_rating", bound_metric="size"),
        _payload(scope_kind="check", scope_value="m1", effect="no_rating", object_kind="mount"),
        _payload(scope_kind="rule", scope_value="m1", effect="no_notify"),
        _payload(scope_kind="rule", scope_value="m1", effect="no_rating"),
        _no_rating(pattern="/data", effect="no_notify", bound_metric="size"),
        _no_rating(effect="skip", condition=_COND),
        _no_rating(pattern="/data", effect="skip", bound_metric="size"),
        _no_rating(kind=None),
        _no_rating(pattern=None),
        _no_rating(pattern=""),
        _no_rating(pattern="x" * 256),
        _no_rating(pattern="/data*", bound_metric="size"),
        _no_rating(pattern="/data", bound_metric=""),
        _no_rating(pattern="/data", bound_metric="size", bound_value=True),
        _no_rating(pattern="/data", bound_metric="size", bound_value=[500]),
        _no_rating(pattern="/data", bound_metric="size", bound_value="x" * 201),
        _no_rating(kind="volume"),
        _no_rating(kind="disk"),
        _no_rating("c1"),
        _no_rating("c-unknown"),
        _payload(object_kind="mount", object_pattern="/data"),
        _payload(scope_kind="check", scope_value="m1", object_pattern="/data"),
        _cluster(object_kind=None),
        _cluster(vmid=None),
        _cluster(object_kind="mount", object_pattern="/data"),
        _cluster(cluster=None),
        _cluster(cluster="x" * 256),
        _cluster(effect="no_notify"),
        _cluster(effect="skip"),
        _cluster(bound_metric="size"),
        _cluster(tag="web"),
        _cluster(rule_key="x"),
    ],
    ids=[
        "skip_on_all",
        "skip_on_a_rule",
        "skip_on_a_server_with_a_condition",
        "skip_of_an_unknown_check",
        "skip_with_object_fields",
        "skip_with_a_condition",
        "no_rating_on_a_check_bound",
        "no_rating_on_a_check_with_an_object_kind",
        "rule_no_notify_without_a_rule",
        "rule_without_key",
        "bound_object_no_notify",
        "object_skip_with_a_condition",
        "object_skip_bound",
        "object_without_kind",
        "object_without_pattern",
        "object_pattern_empty",
        "object_pattern_256",
        "bound_with_a_wildcard",
        "bound_metric_empty",
        "bound_value_bool",
        "bound_value_list",
        "bound_value_201",
        "object_kind_unknown",
        "object_kind_of_another_check_type",
        "object_of_a_check_without_objects",
        "object_of_an_unknown_check",
        "check_type_with_object_fields",
        "check_with_a_pattern",
        "cluster_without_kind",
        "cluster_without_pattern",
        "cluster_of_another_kind",
        "cluster_without_name",
        "cluster_name_256",
        "cluster_no_notify",
        "cluster_skip",
        "cluster_bound",
        "cluster_with_a_tag",
        "cluster_with_a_rule",
    ],
)
def test_refused_standing(client_db, body):
    client, factory = client_db
    _checks(factory)
    # The mount a binding could take its value from: what is refused is the request.
    _present(factory, "m1", "mount", "/data", metrics={"size": 500})
    assert client.post("/exceptions", json=body).status_code == 422
    assert client.get("/exceptions", params={"include_ended": True}).json() == []


@pytest.mark.parametrize("kind", sorted(OBJECT_KINDS))
def test_a_no_rating_names_objects_of_its_checks_kind(client_db, kind):
    client, factory = client_db
    _check(factory, "o1", "srv-2", OBJECT_KINDS[kind].check_type)

    r = client.post("/exceptions", json=_no_rating("o1", kind, "sd[a-c]"))

    assert r.status_code == 201, r.text
    body = r.json()
    keys = ("scopeKind", "scopeValue", "serverId", "objectKind", "objectPattern", "effect")
    assert [body[k] for k in keys] == ["object", "o1", "srv-2", kind, "sd[a-c]", "no_rating"]
    # Disks and containers come and go by name: the desktop says so (spec, R-1637).
    assert body["unstable"] is (kind in ("disk", "container"))
    row = _row(factory, body["id"])
    assert (row.check_id, row.check_type, row.object_kind, row.object_pattern) == (
        "o1",
        None,
        kind,
        "sd[a-c]",
    )


def test_accepted_standing_edges(client_db, monkeypatch):
    client, factory = client_db
    _checks(factory)
    _scheduler_calls(monkeypatch)
    skip = client.post("/exceptions", json=_skip())
    assert skip.status_code == 201, skip.text
    assert [skip.json()[k] for k in ("objectKind", "objectPattern", "unstable")] == [
        None,
        None,
        False,
    ]
    long = client.post("/exceptions", json=_no_rating(pattern="x" * 255))
    assert long.status_code == 201, long.text
    # The pattern of a no_rating may change, its check and effect stay.
    changed = client.put(f"/exceptions/{long.json()['id']}", json=_no_rating(pattern="/srv/*"))
    assert changed.status_code == 200, changed.text
    assert changed.json()["objectPattern"] == "/srv/*"


def test_a_check_takes_one_skip_in_force(client_db, monkeypatch):
    client, factory = client_db
    _check(factory)
    _scheduler_calls(monkeypatch)
    first = client.post("/exceptions", json=_skip()).json()["id"]

    assert client.post("/exceptions", json=_skip()).status_code == 409

    # One switched off stands in nobody's way, until it is switched on.
    off = client.post("/exceptions", json=_skip(enabled=False))
    assert off.status_code == 201, off.text
    off_id = off.json()["id"]
    assert client.put(f"/exceptions/{off_id}", json=_skip()).status_code == 409
    assert _row(factory, off_id).enabled is False
    # The one in force may change itself.
    assert client.put(f"/exceptions/{first}", json=_skip(reason="disk swap")).status_code == 200
    client.delete(f"/exceptions/{first}")
    assert client.put(f"/exceptions/{off_id}", json=_skip()).status_code == 200


def test_a_skip_switches_its_check_as_its_own_switch_does(client_db, monkeypatch):
    client, factory = client_db
    _check(factory)
    earlier = datetime(2026, 11, 1, 12, 0)
    with factory() as db:
        db.add(MonitorState(check_id="c1", status="critical", fail_count=4, ok_count=1))
        db.query(MonitorCheck).filter_by(id="c1").update({"updated_at": earlier})
        db.commit()
    calls = _scheduler_calls(monkeypatch)

    eid = client.post("/exceptions", json=_skip(), headers=_as("u-1", "alice")).json()["id"]

    assert calls == [("remove", "c1")]
    assert not _runs(factory)
    assert client.get("/checks/c1").json()["enabled"] is False
    # Another reason, the check stays off: nothing to switch.
    client.put(f"/exceptions/{eid}", json=_skip(reason="disk swap"))
    assert calls == [("remove", "c1")]

    client.put(f"/exceptions/{eid}", json=_skip(enabled=False))

    assert calls == [("remove", "c1"), ("add", "c1")]
    assert _runs(factory)
    with factory() as db:
        # Running again, it starts fresh (R-1571), and its change counts as a run for the
        # scheduler's lag (main.py).
        state = db.get(MonitorState, "c1")
        assert (state.status, state.fail_count, state.ok_count) == ("unknown", 0, 0)
        assert db.get(MonitorCheck, "c1").updated_at > earlier

    client.put(f"/exceptions/{eid}", json=_skip())
    client.delete(f"/exceptions/{eid}", headers=_as("u-2", "bob"))

    assert calls == [("remove", "c1"), ("add", "c1"), ("remove", "c1"), ("add", "c1")]
    assert _runs(factory)
    row = _row(factory, eid)
    assert (row.created_by_id, row.created_by, row.ended_by_id, row.ended_by) == (
        "u-1",
        "alice",
        "u-2",
        "bob",
    )


def test_a_skip_on_a_check_the_system_switched_off_switches_nothing(client_db, monkeypatch):
    client, factory = client_db
    _check(factory)
    with factory() as db:
        db.query(MonitorCheck).filter_by(id="c1").update({"enabled": False})
        db.commit()
    calls = _scheduler_calls(monkeypatch)

    eid = client.post("/exceptions", json=_skip()).json()["id"]
    client.delete(f"/exceptions/{eid}")

    assert calls == []
    assert not _runs(factory)


def test_a_skip_sends_the_all_clear_of_its_checks_alarm(client_db, monkeypatch):
    client, factory = client_db
    posts = []

    def post(payload, label):
        posts.append(payload)
        return True

    monkeypatch.setattr("app.alerter.post_hub_event", post)
    _scheduler_calls(monkeypatch)
    seed_bell_check(
        factory, status="critical", notified_status="critical", hub_status="critical",
        hub_sent_at=datetime(2026, 11, 20, 12, 0),
    )  # fmt: skip

    eid = client.post("/exceptions", json=_skip("chk-bell")).json()["id"]

    assert [(p["incident_key"], p["new_status"]) for p in posts] == [("check:chk-bell", "ok")]
    with factory() as db:
        state = db.get(MonitorState, "chk-bell")
        assert (state.hub_status, state.notified_status) == ("ok", "ok")
    client.delete(f"/exceptions/{eid}")
    assert len(posts) == 1


# --- a skip with a duration, or of a check type, a server or a tag (R-1903) ---------
# It holds its checks through their mark (app.exception_sync), before the answer.


def _now(**over):
    """A once running now."""
    now = utcnow_naive()
    ends = (now + timedelta(hours=1)).isoformat()
    return {"duration_kind": "once", "starts_at": now.isoformat(), "ends_at": ends, **over}


def _wide(kind, value, **over):
    return _payload(scope_kind=kind, scope_value=value, effect="skip", **over)


_HOLDING = {
    "once": lambda: _skip(**_now()),
    "check_type": lambda: _wide("check_type", "ping"),
    "check_type_with_a_tag": lambda: _wide("check_type", "ping", tag="web"),
    "server": lambda: _wide("server", "srv-1"),
    "server_once": lambda: _wide("server", "srv-1", **_now()),
    "tag": lambda: _wide("tag", "web"),
}


@pytest.mark.parametrize("form", _HOLDING)
def test_a_timed_or_wide_skip_stops_its_checks_and_gives_them_back(client_db, monkeypatch, form):
    client, factory = client_db
    _check(factory)
    _check(factory, "far", server_id="srv-2", check_type="http")
    with factory() as db:
        db.add(MonitorServerTag(server_id="srv-1", tag="web"))
        db.commit()
    calls = _scheduler_calls(monkeypatch)

    r = client.post("/exceptions", json=_HOLDING[form]())
    assert r.status_code == 201, r.text
    assert calls == [("remove", "c1")]
    assert client.get("/checks/c1").json()["enabled"] is False
    assert client.get("/checks/far").json()["enabled"] is True

    eid = r.json()["id"]
    body = {**_HOLDING[form](), "enabled": False}
    assert client.put(f"/exceptions/{eid}", json=body).status_code == 200
    assert calls == [("remove", "c1"), ("add", "c1")]
    assert client.put(f"/exceptions/{eid}", json=_HOLDING[form]()).status_code == 200
    assert client.delete(f"/exceptions/{eid}").status_code == 204
    assert calls == [("remove", "c1"), ("add", "c1")] * 2
    assert client.get("/checks/c1").json()["enabled"] is True


@pytest.mark.parametrize("duration", [_ONCE, _WEEKLY], ids=["once", "weekly"])
def test_a_skip_may_be_timed(client_db, monkeypatch, duration):
    client, factory = client_db
    _check(factory)
    _scheduler_calls(monkeypatch)
    r = client.post("/exceptions", json=_skip(**duration))
    assert r.status_code == 201, r.text
    assert r.json()["durationKind"] == duration["duration_kind"]


def test_a_permanent_skip_made_timed_and_back_keeps_its_check_stopped(client_db, monkeypatch):
    client, factory = client_db
    _check(factory)
    calls = _scheduler_calls(monkeypatch)
    eid = client.post("/exceptions", json=_skip()).json()["id"]

    assert client.put(f"/exceptions/{eid}", json=_skip(**_now())).status_code == 200
    assert (calls[-1], _runs(factory)) == (("remove", "c1"), False)
    assert client.put(f"/exceptions/{eid}", json=_skip()).status_code == 200
    assert (calls[-1], _runs(factory)) == (("remove", "c1"), False)
    client.delete(f"/exceptions/{eid}")
    assert (calls[-1], _runs(factory)) == (("add", "c1"), True)


def test_a_window_and_the_switch_of_a_check_stand_side_by_side(client_db, monkeypatch):
    client, factory = client_db
    _check(factory)
    calls = _scheduler_calls(monkeypatch)
    own = client.post("/exceptions", json=_skip()).json()["id"]
    window = client.post("/exceptions", json=_skip(**_now()))
    assert window.status_code == 201, window.text

    client.delete(f"/exceptions/{own}")
    assert (calls, _runs(factory)) == ([("remove", "c1")], False)
    client.delete(f"/exceptions/{window.json()['id']}")
    assert (calls, _runs(factory)) == ([("remove", "c1"), ("add", "c1")], True)


def test_a_wide_skip_closes_the_alarm_through_the_catch_up_only(client_db, monkeypatch):
    # The request sends nothing itself: a hub that hangs would hold it once per check.
    from app.bell_catch_up import catch_up_bell

    client, factory = client_db
    posts = []
    monkeypatch.setattr("app.alerter.post_hub_event", lambda p, label: posts.append(p) or True)
    monkeypatch.setattr("app.alerter.SERVER_HUB_URL", "http://hub:8080")
    monkeypatch.setattr("app.alerter.INTERNAL_API_KEY", "secret")
    _scheduler_calls(monkeypatch)
    seed_bell_check(
        factory, status="critical", notified_status="critical", hub_status="critical",
        hub_sent_at=datetime(2026, 11, 20, 12, 0),
    )  # fmt: skip

    assert client.post("/exceptions", json=_wide("server", "srv-1")).status_code == 201
    assert posts == []
    catch_up_bell()
    assert [(p["incident_key"], p["new_status"]) for p in posts] == [("check:chk-bell", "ok")]


def test_a_sync_that_fails_does_not_fail_the_request(client_db, monkeypatch):
    # The exception is stored: an error answer would make the caller store it twice.
    from app import exception_sync

    client, factory = client_db
    _check(factory)
    _scheduler_calls(monkeypatch)
    hurried = []
    monkeypatch.setattr(exception_sync, "hurry_exception_sync", lambda: hurried.append(True))

    def boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(exception_sync, "settle", boom)
    assert client.post("/exceptions", json=_wide("server", "srv-1")).status_code == 201
    assert hurried == [True]


def test_a_no_rating_or_no_notify_leaves_the_scheduler_alone(client_db, monkeypatch):
    client, factory = client_db
    _checks(factory)
    calls = _scheduler_calls(monkeypatch)
    for body in (_no_rating(), _payload(scope_kind="check", scope_value="c1")):
        eid = client.post("/exceptions", json=body).json()["id"]
        assert client.put(f"/exceptions/{eid}", json={**body, "enabled": False}).status_code == 200
        assert client.delete(f"/exceptions/{eid}").status_code == 204
    assert calls == []
    assert _runs(factory, "c1") and _runs(factory, "m1")


@pytest.mark.parametrize(
    "made,changed",
    [
        (_skip(), _skip(effect="no_notify")),
        (_skip(), _skip("c2")),
        (_skip(), _wide("server", "c1")),
        (_wide("server", "web"), _wide("tag", "web")),
        (_wide("tag", "web"), _wide("tag", "db")),
        (_no_rating(), _no_rating("m2")),
        (_no_rating(), _payload(scope_kind="check", scope_value="m1")),
        (_payload(), _skip()),
        (_payload(), _no_rating()),
        (_cluster(), _cluster("lab")),
        (_cluster("m1"), _no_rating("m1")),
        (_no_rating("m1"), _cluster("m1")),
    ],
    ids=[
        "skip_to_no_notify",
        "skip_to_another_check",
        "skip_to_a_server_of_its_checks_id",
        "server_skip_to_a_tag_of_its_name",
        "tag_skip_to_another_tag",
        "no_rating_to_another_check",
        "no_rating_to_no_notify",
        "no_notify_to_skip",
        "no_notify_to_no_rating",
        "cluster_to_another",
        "cluster_to_a_check_of_its_name",
        "check_to_a_cluster_of_its_name",
    ],
)
def test_an_exception_keeps_its_effect_and_a_standing_one_its_check(
    client_db, monkeypatch, made, changed
):
    client, factory = client_db
    _checks(factory)
    calls = _scheduler_calls(monkeypatch)
    eid = client.post("/exceptions", json=made).json()["id"]
    before = (client.get("/exceptions").json(), list(calls))

    assert client.put(f"/exceptions/{eid}", json=changed).status_code == 422

    assert (client.get("/exceptions").json(), calls) == before


# --- rule, tag, bound, conditional; review and state (arch-monitoring-neu-p2b) ------


@pytest.mark.parametrize(
    "body", [_no_rating(**_ONCE), _no_rating(**_WEEKLY)], ids=["once", "weekly"]
)
def test_a_no_rating_may_be_timed(client_db, body):
    client, factory = client_db
    _checks(factory)
    r = client.post("/exceptions", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["durationKind"] == body["duration_kind"]


def _probe(factory, check_id="p1", server_id="srv-1"):
    with factory() as db:
        db.add(
            MonitorCheck(
                id=check_id,
                name=check_id,
                server_id=server_id,
                check_type="probe",
                config=json.dumps(
                    {
                        "rules": [
                            {"field": "latency", "level": "warning", "key": "slow"},
                            {"field": "code", "level": "critical"},
                        ]
                    }
                ),
                interval="5m",
                severity="critical",
            )
        )
        db.commit()


def _rule(check_id="p1", key="slow", **over):
    return {
        **_payload(scope_kind="rule", scope_value=check_id, rule_key=key, effect="no_rating"),
        **over,
    }


@pytest.mark.parametrize("key", ["slow", "code.critical"])
def test_a_rule_exception_names_a_rule_of_its_probe(client_db, key):
    client, factory = client_db
    _probe(factory)
    r = client.post("/exceptions", json=_rule(key=key))
    assert r.status_code == 201, r.text
    body = r.json()
    keys = ("scopeKind", "scopeValue", "serverId", "ruleKey", "effect")
    assert [body[k] for k in keys] == ["rule", "p1", "srv-1", key, "no_rating"]
    row = _row(factory, body["id"])
    assert (row.check_id, row.rule_key, row.server_id) == ("p1", key, "srv-1")


@pytest.mark.parametrize(
    "body,detail",
    [
        (_rule(key="latency.warning"), "Unknown rule"),  # the rule has a key of its own
        (_rule(key="nope"), "Unknown rule"),
        (_rule("c1"), "Rules belong to probe checks"),
        (_rule("p-unknown"), "Unknown check"),
    ],
    ids=["named_by_field_but_keyed", "unknown_rule", "not_a_probe", "unknown_check"],
)
def test_a_rule_exception_is_refused(client_db, body, detail):
    client, factory = client_db
    _probe(factory)
    _check(factory)
    r = client.post("/exceptions", json=body)
    assert (r.status_code, r.json()["detail"]) == (422, detail)


def test_a_tag_exception_names_its_tag_alone(client_db):
    client, factory = client_db
    body = client.post("/exceptions", json=_payload(scope_kind="tag", scope_value="web")).json()
    assert (body["scopeKind"], body["scopeValue"], body["tag"], body["serverId"]) == (
        "tag",
        "web",
        "web",
        None,
    )
    row = _row(factory, body["id"])
    assert (row.tag, row.check_id, row.check_type, row.server_id) == ("web", None, None, None)

    narrowed = client.post("/exceptions", json=_payload(tag="web")).json()
    assert (narrowed["scopeKind"], narrowed["scopeValue"], narrowed["tag"]) == (
        "check_type",
        "ping",
        "web",
    )
    # A full update without the tag widens it to the type again.
    widened = client.put(f"/exceptions/{narrowed['id']}", json=_payload()).json()
    assert widened["tag"] is None


# --- bound to a value (ADR 0004 §6.5) -------------------------------------------


def _bound(check_id="m1", kind="mount", pattern="/data", metric="size", **over):
    return _no_rating(check_id, kind, pattern, bound_metric=metric, **over)


def test_a_binding_stores_the_value_the_object_reports(client_db):
    client, factory = client_db
    _checks(factory)
    _present(factory, "m1", "mount", "/data", metrics={"size": 500, "fs": "ext4"})

    r = client.post("/exceptions", json=_bound())
    assert r.status_code == 201, r.text
    assert (r.json()["boundMetric"], r.json()["boundValue"]) == ("size", 500)
    assert _row(factory, r.json()["id"]).bound_value == "500"

    text = client.post("/exceptions", json=_bound(metric="fs", bound_value="ext4"))
    assert text.status_code == 201, text.text
    assert text.json()["boundValue"] == "ext4"
    assert _row(factory, text.json()["id"]).bound_value == '"ext4"'


@pytest.mark.parametrize(
    "body,status",
    [
        (_bound(pattern="/missing"), 422),
        (_bound(pattern="/gone"), 422),
        (_bound(pattern="/bare"), 422),
        (_bound(metric="inodes"), 422),
        (_bound(bound_value=400), 409),
        (_bound(bound_value="500"), 409),
        (_bound("m2"), 422),
    ],
    ids=[
        "no_such_object",
        "object_gone",
        "object_without_values",
        "metric_not_reported",
        "other_value_sent",
        "value_sent_as_text",
        "object_of_another_check",
    ],
)
def test_a_binding_is_refused_without_the_value(client_db, body, status):
    client, factory = client_db
    _checks(factory)
    _present(factory, "m1", "mount", "/data", metrics={"size": 500})
    _present(factory, "m1", "mount", "/gone", metrics={"size": 1}, gone=True)
    _present(factory, "m1", "mount", "/bare")

    assert client.post("/exceptions", json=body).status_code == status
    assert client.get("/exceptions", params={"include_ended": True}).json() == []


def test_a_binding_needs_an_object_that_reports_while_excluded(client_db):
    # An excluded service reports no metrics: a binding there ended with the first result
    # (bound_missing), so none is made.
    client, factory = client_db
    _check(factory, "o1", check_type="service_process")
    _present(factory, "o1", "service", "nginx", metrics={"size": 500})

    assert client.post("/exceptions", json=_bound("o1", "service", "nginx")).status_code == 422
    assert client.post("/exceptions", json=_no_rating("o1", "service", "nginx")).status_code == 201


def test_a_binding_holds_a_disk_by_its_device(client_db):
    # An excluded disk still reports its sectors (smart.py): "8 reallocated sectors
    # accepted" (ADR 0004 §6.5) binds them, by the device the checker matches it by.
    client, factory = client_db
    _check(factory, "d1", check_type="smart_health")
    _present(
        factory,
        "d1",
        "disk",
        "/dev/sda (WDC)",
        key="wwn-1",
        metrics={"temp": 34, "realloc": 8, "pending": 0},
        attributes={"device": "/dev/sda"},
    )

    r = client.post("/exceptions", json=_bound("d1", "disk", "/dev/sda", "realloc"))
    assert r.status_code == 201, r.text
    assert (r.json()["boundMetric"], r.json()["boundValue"]) == ("realloc", 8)
    assert r.json()["objectPattern"] == "/dev/sda"


def test_a_binding_matches_a_guest_by_its_vmid(client_db):
    client, factory = client_db
    _check(factory, "b1", check_type="proxmox_backup")
    for storage in ("local", "nas"):
        _present(
            factory,
            "b1",
            "guest-backup",
            f"web ({storage})",
            key=f"101@{storage}",
            metrics={"keep": 7 if storage == "local" else 3},
            attributes={"vmid": "101"},
        )
    _present(factory, "b1", "guest-backup", "db", metrics={"keep": 5}, attributes={"vmid": "102"})

    assert (
        client.post("/exceptions", json=_bound("b1", "guest-backup", "102", "keep")).json()[
            "boundValue"
        ]
        == 5
    )
    # Two objects by that name that tell two values: which one is meant is not known.
    split = client.post("/exceptions", json=_bound("b1", "guest-backup", "101", "keep"))
    assert split.status_code == 422


def test_a_full_update_keeps_the_bound_value(client_db):
    client, factory = client_db
    _checks(factory)
    key = _present(factory, "m1", "mount", "/data", metrics={"size": 500, "used": 10})
    _present(factory, "m1", "mount", "/srv", metrics={"size": 900})
    eid = client.post("/exceptions", json=_bound()).json()["id"]
    with factory() as db:
        state = db.get(MonitorState, "m1")
        values = json.loads(state.object_values)
        values[key]["metrics"] = [{"key": "size", "value": 600}, {"key": "used", "value": 20}]
        state.object_values = json.dumps(values)
        db.commit()

    kept = client.put(f"/exceptions/{eid}", json=_bound(reason="disk swap"))
    assert kept.status_code == 200, kept.text
    assert (kept.json()["boundValue"], kept.json()["reason"]) == (500, "disk swap")
    assert client.put(f"/exceptions/{eid}", json=_bound(bound_value=500)).status_code == 200
    assert client.put(f"/exceptions/{eid}", json=_bound(bound_value=600)).status_code == 409
    # Another metric or object binds anew, to what it reports now.
    assert client.put(f"/exceptions/{eid}", json=_bound(metric="used")).json()["boundValue"] == 20
    assert client.put(f"/exceptions/{eid}", json=_bound(pattern="/srv")).json()["boundValue"] == 900
    unbound = client.put(f"/exceptions/{eid}", json=_no_rating(pattern="/srv")).json()
    assert (unbound["boundMetric"], unbound["boundValue"]) == (None, None)
    assert _row(factory, eid).bound_value is None


# --- conditional (ADR 0004 §6.4, §15) --------------------------------------------


def test_a_condition_reads_an_object_on_the_server_of_its_exception(client_db):
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _present(factory, "c1", "service", "k1", key="k1")
    cond = {"check_id": "c1", "object_key": "k1", "field": "status", "value": "ok"}

    on_check = client.post(
        "/exceptions", json=_payload(scope_kind="check", scope_value="c1", condition=cond)
    )
    assert on_check.status_code == 201, on_check.text
    assert on_check.json()["condition"] == {
        "checkId": "c1",
        "objectKey": "k1",
        "field": "status",
        "value": "ok",
    }
    row = _row(factory, on_check.json()["id"])
    assert (row.cond_check_id, row.cond_object_key, row.cond_field, row.cond_value) == (
        "c1",
        "k1",
        "status",
        "ok",
    )
    on_server = client.post(
        "/exceptions", json=_payload(scope_kind="server", scope_value="srv-1", condition=cond)
    )
    assert on_server.status_code == 201, on_server.text

    # A full update without the condition drops it.
    plain = client.put(
        f"/exceptions/{on_check.json()['id']}", json=_payload(scope_kind="check", scope_value="c1")
    )
    assert plain.json()["condition"] is None
    row = _row(factory, on_check.json()["id"])
    assert (row.cond_check_id, row.cond_object_key, row.cond_field, row.cond_value) == (None,) * 4


@pytest.mark.parametrize(
    "scope,cond,detail",
    [
        (
            {"scope_kind": "check", "scope_value": "c2"},
            {"check_id": "c1", "object_key": "k1"},
            "The condition object lies on another server",
        ),
        (
            {"scope_kind": "server", "scope_value": "srv-2"},
            {"check_id": "c1", "object_key": "k1"},
            "The condition object lies on another server",
        ),
        (
            {"scope_kind": "check", "scope_value": "c1"},
            {"check_id": "c1", "object_key": "nope"},
            "Unknown condition object",
        ),
        (
            {"scope_kind": "check", "scope_value": "c1"},
            {"check_id": "c1", "object_key": "gone"},
            "Unknown condition object",
        ),
        (
            {"scope_kind": "check", "scope_value": "c1"},
            {"check_id": "c-unknown", "object_key": "k1"},
            "Unknown condition object",
        ),
        (
            {"scope_kind": "check", "scope_value": "z1"},
            {"check_id": "z1", "object_key": "k1"},
            "A condition needs an exception on one server",
        ),
    ],
    ids=[
        "object_of_another_server",
        "server_without_the_object",
        "unknown_object",
        "object_gone",
        "unknown_check",
        "check_without_server",
    ],
)
def test_a_condition_is_refused_off_its_server(client_db, scope, cond, detail):
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _check(factory, "c2", "srv-2")
    _check(factory, "z1", None)
    _present(factory, "c1", "service", "k1", key="k1")
    _present(factory, "c1", "service", "gone", key="gone", gone=True)
    _present(factory, "z1", "service", "k1", key="k1")
    body = _payload(**scope, condition={**cond, "field": "status", "value": "ok"})

    r = client.post("/exceptions", json=body)

    assert (r.status_code, r.json()["detail"]) == (422, detail)
    assert client.get("/exceptions", params={"include_ended": True}).json() == []


@pytest.mark.parametrize(
    "scope",
    [
        {"scope_kind": "check_type", "scope_value": "ping"},
        {"scope_kind": "tag", "scope_value": "web"},
        {"scope_kind": "all", "scope_value": ""},
        _cluster(),
    ],
    ids=["check_type", "tag", "all", "cluster"],
)
def test_a_scope_without_one_server_refuses_a_condition_by_itself(client_db, scope):
    # The scope alone refuses it (schemas.CONDITION_SCOPES), not the missing server the
    # router finds after: the condition object is a valid one on srv-1.
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _present(factory, "c1", "service", "k1", key="k1")

    r = client.post("/exceptions", json={**_payload(**scope), "condition": _COND})

    assert r.status_code == 422
    assert [e["msg"] for e in r.json()["detail"]] == [
        "Value error, condition only with scope check, object, rule, server"
    ]


# --- review and what the list says ----------------------------------------------


def test_a_review_marks_who_and_when_and_settles_the_review(client_db):
    client, _ = client_db
    eid = client.post("/exceptions", json=_payload()).json()["id"]
    assert client.get("/exceptions").json()[0]["reviewReason"] == "no_object"
    before = utcnow_naive().replace(microsecond=0)

    r = client.post(f"/exceptions/{eid}/review", headers=_as("user:3", "carla"))

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["reviewedBy"], body["reviewedById"], body["reviewReason"]) == (
        "carla",
        "user:3",
        None,
    )
    assert datetime.fromisoformat(body["reviewedAt"]).replace(tzinfo=None) >= before
    # A review is no change: the trail of changes stays as it was.
    assert (body["updatedAt"], body["updatedBy"]) == (None, None)
    assert client.get("/exceptions").json()[0]["reviewReason"] is None

    assert client.post("/exceptions/nope/review").status_code == 404
    client.delete(f"/exceptions/{eid}")
    assert client.post(f"/exceptions/{eid}/review").status_code == 409


def test_the_list_says_state_objects_and_review_of_each(client_db):
    client, factory = client_db
    _checks(factory)
    _present(factory, "m1", "mount", "/data")
    _present(factory, "m1", "mount", "/srv")
    _present(factory, "c1", "check", "c1", key="c1")
    old = utcnow_naive() - timedelta(days=91)
    with factory() as db:
        for eid, over in (
            ("e1-off", {"enabled": False}),
            ("e2-migrated", {"origin": "migration"}),
            ("e3-old", {"created_at": old}),
            ("e4-old-reviewed", {"created_at": old, "reviewed_at": utcnow_naive()}),
            ("e5-old-weekly", {"created_at": old, "duration_kind": "weekly", "weekdays": "[0]",
                               "start_time": "00:00", "duration_minutes": 1440,
                               "timezone": "UTC"}),
        ):  # fmt: skip
            db.add(
                MonitorException(
                    **{
                        "id": eid,
                        "scope_kind": "object",
                        "check_id": "m1",
                        "server_id": "srv-1",
                        "object_kind": "mount",
                        "object_pattern": "/*",
                        "effect": "no_rating",
                        "duration_kind": "permanent",
                        "origin": "api",
                        "created_at": utcnow_naive(),
                        **over,
                    }
                )
            )
        db.commit()
    data = client.post(
        "/exceptions", json=_no_rating(pattern="/data", effect="no_rating", reason="one")
    ).json()["id"]
    whole = client.post("/exceptions", json=_payload(scope_kind="check", scope_value="c1")).json()[
        "id"
    ]

    listed = {
        e["id"]: (e["state"], e["stateReason"], e["affected"], e["reviewReason"])
        for e in client.get("/exceptions").json()
    }

    assert listed == {
        "e1-off": ("resting", "disabled", 2, None),
        "e2-migrated": ("active", None, 2, "migrated"),
        "e3-old": ("active", None, 2, "permanent_old"),
        "e4-old-reviewed": ("active", None, 2, None),
        "e5-old-weekly": listed["e5-old-weekly"][:2] + (2, None),
        data: ("active", None, 1, None),
        whole: ("active", None, 1, None),
    }


def test_the_list_rests_a_condition_whose_value_is_too_old(client_db):
    # arch-monitoring-neu-p2b T14 (ADR 0004 §6.4): the list reads a condition as the alerter
    # does; a value older than two runs of its check plus an agent run counts as none.
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _present(factory, "c1", "service", "k1", key="k1")

    def ran(ago):
        with factory() as db:
            db.get(MonitorState, "c1").last_check = utcnow_naive() - ago
            db.commit()

    def listed():
        (row,) = client.get("/exceptions").json()
        return row["state"], row["stateReason"]

    ran(timedelta(0))
    cond = {"check_id": "c1", "object_key": "k1", "field": "status", "value": "ok"}
    made = client.post(
        "/exceptions", json=_payload(scope_kind="check", scope_value="c1", condition=cond)
    )
    assert made.status_code == 201, made.text
    assert listed() == ("active", None)
    ran(timedelta(minutes=2 * 5 + 5, seconds=1))
    assert listed() == ("resting", "condition_no_data")


def test_the_list_puts_up_a_condition_whose_object_is_gone(client_db):
    # R-1908: its condition reads no object any more, so it rests for good
    # (condition_no_data); the list puts it up for review until someone reviews it.
    client, factory = client_db
    _check(factory, "c1", "srv-1")
    _present(factory, "c1", "service", "k1", key="k1")
    _present(factory, "c1", "service", "k2", key="k2")
    made = client.post(
        "/exceptions", json=_payload(scope_kind="check", scope_value="c1", condition=_COND)
    )
    assert made.status_code == 201, made.text
    eid = made.json()["id"]
    assert client.get("/exceptions").json()[0]["reviewReason"] is None

    with factory() as db:
        db.get(MonitorObjectState, ("c1", "k1")).gone_at = utcnow_naive()
        db.commit()
    (row,) = client.get("/exceptions").json()
    assert (row["state"], row["stateReason"], row["reviewReason"]) == (
        "resting",
        "condition_no_data",
        "condition_gone",
    )

    assert client.post(f"/exceptions/{eid}/review").status_code == 200
    assert client.get("/exceptions").json()[0]["reviewReason"] is None


# --- a no_rating rates its check again at once (R-1917) -------------------------
# Made, changed or ended, it rates the check from its server's last report before the
# answer: no recovery hold, and a problem it ends goes without a notification.


def _failed_services():
    return {
        "systemd": {
            "failed": ["nginx.service"],
            "enabled_inactive": [],
            "all_services": [
                {"unit": "nginx.service", "active_state": "failed", "result": "exit-code"},
                {"unit": "ssh.service", "active_state": "active"},
            ],
        }
    }


def _service_check(factory):
    with factory() as db:
        db.add(
            MonitorCheck(
                id="svc",
                name="services",
                server_id="srv-1",
                check_type="service_process",
                config=json.dumps({"mode": "auto"}),
                interval="5m",
                severity="critical",
                consecutive_fails=1,
                consecutive_oks=3,
            )
        )
        db.commit()


def _service_states(factory):
    with factory() as db:
        state = db.get(MonitorState, "svc")
        objects = {
            o.name: (o.status, o.excluded)
            for o in db.query(MonitorObjectState).filter(MonitorObjectState.check_id == "svc")
        }
        return state.status, state.notified_status, objects


def test_a_skip_of_an_object_takes_it_out_at_once_and_gives_it_back(client_db, monkeypatch):
    # R-1903: as a no_rating of it, and the check goes on with the others. The list older
    # desktops read and send back does not know it: a round trip leaves it standing.
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _reported_problem(client, factory)

    body = _no_rating("svc", "service", "nginx.service", effect="skip")
    r = client.post("/exceptions", json=body)
    assert r.status_code == 201, r.text
    assert (r.json()["affected"], r.json()["state"]) == (1, "active")
    eid = r.json()["id"]
    status, notified, objects = _service_states(factory)
    assert (status, notified, objects["nginx.service"]) == ("ok", "ok", ("not_collected", eid))
    assert _runs(factory, "svc")

    config = client.get("/checks/svc").json()["config"]
    assert "nginx.service" not in config.get("ignore", [])
    assert client.put("/checks/svc", json={"config": config}).status_code == 200
    assert _row(factory, eid).ended_at is None

    assert client.delete(f"/exceptions/{eid}").status_code == 204
    status, _, objects = _service_states(factory)
    assert (status, objects["nginx.service"]) == ("critical", ("critical", None))
    assert [a[0] for a in sent] == ["svc"]


@pytest.mark.parametrize(
    "scope",
    [
        {"scope_kind": "check", "scope_value": "svc"},
        {"scope_kind": "check_type", "scope_value": "service_process"},
        {"scope_kind": "server", "scope_value": "srv-1"},
        {"scope_kind": "tag", "scope_value": "lab"},
    ],
    ids=lambda s: s["scope_kind"],
)
def test_a_no_rating_of_whole_checks_changes_what_is_shown_and_reported(
    client_db, monkeypatch, scope
):
    # R-1903: at once, and only that: the state stays rated, so its end shows it at once.
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _reported_problem(client, factory)
    with factory() as db:
        db.add(MonitorServerTag(server_id="srv-1", tag="lab"))
        db.commit()

    def shown():
        rows = [client.get("/checks/svc").json(), client.get("/checks").json()[0]]
        rows += [client.get("/status").json()[0], client.get("/status/server/srv-1").json()[0]]
        states = {(r["state"]["status"], r["state"]["message"], r["enabled"]) for r in rows}
        assert len(states) == 1
        summary = client.get("/status/summary").json()
        assert summary["total"] == 1
        return *states.pop(), (summary["ok"], summary["critical"])

    before = shown()
    assert (before[0], before[3]) == ("critical", (0, 1))

    r = client.post("/exceptions", json=_payload(**scope, effect="no_rating"))
    assert r.status_code == 201, r.text
    assert (r.json()["affected"], r.json()["state"]) == (1, "active")
    assert shown() == ("ok", "Not rated by exception", True, (1, 0))
    assert client.get("/status").json()[0]["mutedReason"] == "exception"
    status, notified, objects = _service_states(factory)
    assert (status, notified, objects["nginx.service"]) == ("critical", "ok", ("critical", None))

    assert client.delete(f"/exceptions/{r.json()['id']}").status_code == 204
    assert shown() == before
    assert sent == []

    # A check without a server is none of its own: it counts as ever.
    with factory() as db:
        db.add(MonitorCheck(id="far", name="far", check_type="http", config="{}", interval="5m"))
        db.flush()
        db.add(MonitorState(check_id="far", status="critical"))
        db.commit()
    r = client.post("/exceptions", json=_payload(**scope, effect="no_rating"))
    summary = client.get("/status/summary").json()
    assert (summary["total"], summary["ok"], summary["critical"]) == (2, 1, 1)
    assert client.delete(f"/exceptions/{r.json()['id']}").status_code == 204

    # One that is switched off as well shows the state it stopped with, as without one.
    client.post("/exceptions", json=_payload(**scope, effect="no_rating"))
    assert client.post("/checks/svc/toggle").json()["state"]["status"] == "critical"


def _alerts(monkeypatch):
    from app.routers import exceptions as exceptions_router

    sent = []
    monkeypatch.setattr(exceptions_router, "dispatch_alert_bg", lambda *a: sent.append(a))
    return sent


def _reported_problem(client, factory):
    _service_check(factory)
    assert client.post("/agent/srv-1/report", json=_failed_services()).status_code == 200
    with factory() as db:
        # As the alerter leaves it once it sent the alert.
        db.get(MonitorState, "svc").notified_status = "critical"
        db.commit()
    status, _, objects = _service_states(factory)
    assert status == "critical"
    assert objects["nginx.service"] == ("critical", None)


def test_a_no_rating_ends_the_problem_at_once_and_quietly(client_db, monkeypatch):
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _reported_problem(client, factory)

    r = client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service"))
    assert r.status_code == 201, r.text

    status, notified, objects = _service_states(factory)
    # No recovery hold (consecutive_oks 3) and no recovery notification.
    assert status == "ok"
    assert notified == "ok"
    assert objects["nginx.service"] == ("not_collected", r.json()["id"])
    assert sent == []


@pytest.mark.parametrize("act", ["review", "change"])
def test_settling_a_migrated_no_rating_in_list_mode_ends_the_problem_at_once_and_quietly(
    client_db, monkeypatch, act
):
    # In the list mode a migrated one holds only from there on (from_unread_list).
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _service_check(factory)
    body = _no_rating("svc", "service", "nginx.service")
    eid = client.post("/exceptions", json=body).json()["id"]
    with factory() as db:
        check = db.get(MonitorCheck, "svc")
        check.config = json.dumps({"mode": "list", "services": ["nginx.service", "ssh.service"]})
        db.get(MonitorException, eid).origin = "migration"
        db.commit()
    assert client.post("/agent/srv-1/report", json=_failed_services()).status_code == 200
    with factory() as db:
        db.get(MonitorState, "svc").notified_status = "critical"
        db.commit()
    assert _service_states(factory)[0] == "critical"

    if act == "review":
        r = client.post(f"/exceptions/{eid}/review")
    else:
        r = client.put(f"/exceptions/{eid}", json=body)

    assert r.status_code == 200, r.text
    assert _service_states(factory)[:2] == ("ok", "ok")
    assert sent == []


def test_ending_the_no_rating_brings_the_problem_back_at_once(client_db, monkeypatch):
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _reported_problem(client, factory)
    eid = client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service")).json()[
        "id"
    ]

    assert client.delete(f"/exceptions/{eid}").status_code == 204

    status, _, objects = _service_states(factory)
    assert status == "critical"
    assert objects["nginx.service"] == ("critical", None)
    # A problem that comes back is reported as any other.
    assert [a[0] for a in sent] == ["svc"]


def test_changing_the_no_rating_rates_again(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _reported_problem(client, factory)
    eid = client.post("/exceptions", json=_no_rating("svc", "service", "ssh*")).json()["id"]
    assert _service_states(factory)[0] == "critical"

    r = client.put(f"/exceptions/{eid}", json=_no_rating("svc", "service", "nginx*"))
    assert r.status_code == 200, r.text

    assert _service_states(factory)[0] == "ok"


def test_without_a_report_the_next_one_rates(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _reported_problem(client, factory)
    from app.routers import agent as agent_router

    sent = []
    monkeypatch.setattr(agent_router, "dispatch_alert_bg", lambda *a: sent.append(a))
    monkeypatch.setattr(agent_router, "_last_reports", {})

    client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service"))
    assert _service_states(factory)[0] == "critical"

    client.post("/agent/srv-1/report", json=_failed_services())
    # The agent's next report rates with the exception, as quietly as the request would have:
    # no recovery hold and no recovery notification (R-1903).
    status, notified, objects = _service_states(factory)
    assert objects["nginx.service"][0] == "not_collected"
    assert (status, notified, sent) == ("ok", "ok", [])


def test_a_stale_report_is_not_rated_again(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _reported_problem(client, factory)
    from app.routers import agent as agent_router

    received, report, prevs = agent_router._last_reports["srv-1"]
    # The agent went quiet: its last report says nothing about the host now.
    agent_router._last_reports["srv-1"] = (received - timedelta(minutes=16), report, prevs)

    client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service"))

    assert _service_states(factory)[0] == "critical"


def test_a_report_that_did_not_rate_the_check_is_not_used(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _reported_problem(client, factory)
    with factory() as db:
        # As a throttled collector leaves it: the last report spared the check.
        db.get(MonitorState, "svc").last_check -= timedelta(minutes=5)
        db.commit()

    client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service"))

    assert _service_states(factory)[0] == "critical"


def test_a_failing_rating_keeps_the_answer(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _reported_problem(client, factory)
    from app.routers import agent as agent_router

    def boom(*args, **kwargs):
        raise RuntimeError("checker broke")

    monkeypatch.setattr(agent_router, "_evaluate_push_check", boom)

    created = client.post("/exceptions", json=_no_rating("svc", "service", "nginx.service"))
    assert created.status_code == 201
    eid = created.json()["id"]
    changed = client.put(f"/exceptions/{eid}", json=_no_rating("svc", "service", "nginx*"))
    assert changed.status_code == 200
    assert client.delete(f"/exceptions/{eid}").status_code == 204
    with factory() as db:
        assert db.query(MonitorException).count() == 1


# --- the guests of a cluster (R-1535) --------------------------------------------


def _backup_check(factory, check_id, server_id, **over):
    with factory() as db:
        db.add(
            MonitorCheck(
                id=check_id,
                name=check_id,
                server_id=server_id,
                check_type="proxmox_backup",
                config="{}",
                interval="5m",
                severity="critical",
                consecutive_fails=1,
                **over,
            )
        )
        db.commit()


def _report_guests(client, server_id, cluster, *vmids):
    """A report of guests that run and have no backup, each a problem of its check."""
    from app.core.auth import require_agent
    from app.main import app

    app.dependency_overrides[require_agent] = lambda: server_id
    proxmox = {
        "vms": [
            {"vmid": vmid, "name": f"vm{vmid}", "status": "running", "last_backup_ts": None}
            for vmid in vmids
        ]
    }
    if cluster is not None:
        proxmox["cluster_name"] = cluster
    r = client.post(f"/agent/{server_id}/report", json={"proxmox": proxmox})
    assert r.status_code == 200, r.text


def _guest_marks(factory, check_id):
    """The status of the check, and of each guest (by VMID) what excluded it."""
    with factory() as db:
        objects = db.query(MonitorObjectState).filter(MonitorObjectState.check_id == check_id)
        state = db.get(MonitorState, check_id)
        return state.status, {int(re.search(r"\d+$", o.object_key)[0]): o.excluded for o in objects}


def _two_clusters(client, factory):
    """Two nodes of the cluster pve, one of lab and one outside, each with a guest 101; the
    second node of pve has 201 too."""
    for check_id, server_id in (("b1", "n1"), ("b2", "n2"), ("b3", "l1"), ("b4", "s1")):
        _backup_check(factory, check_id, server_id)
    _report_guests(client, "n1", "pve", 101)
    _report_guests(client, "n2", "pve", 101, 201)
    _report_guests(client, "l1", "lab", 101)
    _report_guests(client, "s1", None, 101)


def test_a_cluster_exception_takes_the_guest_out_on_every_node_at_once(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _two_clusters(client, factory)
    assert _guest_marks(factory, "b1") == ("critical", {101: None})

    r = client.post("/exceptions", json=_cluster(reason="test box"))

    assert r.status_code == 201, r.text
    body = r.json()
    eid = body["id"]
    shown = ("scopeKind", "scopeValue", "serverId", "objectKind", "objectPattern", "unstable")
    assert [body[k] for k in shown] == ["cluster", "pve", None, "guest-backup", "101", False]
    assert (body["state"], body["affected"], body["reviewReason"]) == ("active", 2, None)
    assert _guest_marks(factory, "b1") == ("ok", {101: eid})
    assert _guest_marks(factory, "b2") == ("critical", {101: eid, 201: None})
    # The VMID of another cluster, or of a host that names none, is another guest.
    assert _guest_marks(factory, "b3") == ("critical", {101: None})
    assert _guest_marks(factory, "b4") == ("critical", {101: None})


def test_a_long_cluster_name_matches_the_exception_made_from_its_object(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _backup_check(factory, "b1", "n1")
    _report_guests(client, "n1", "c" * 300, 101)
    with factory() as db:
        values = json.loads(db.get(MonitorState, "b1").object_values)
    ((shown,),) = [
        [a["value"] for a in v["attributes"] if a["key"] == "cluster"] for v in values.values()
    ]

    r = client.post("/exceptions", json=_cluster(shown))

    assert r.status_code == 201, r.text
    # The key of so long a name ends in no VMID, so _guest_marks cannot read it.
    with factory() as db:
        (guest,) = db.query(MonitorObjectState).filter(MonitorObjectState.check_id == "b1")
        assert (db.get(MonitorState, "b1").status, guest.excluded) == ("ok", r.json()["id"])


def test_a_cluster_exception_takes_in_a_node_that_reports_later(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    # Nothing it is about yet: it stands and says so.
    body = client.post("/exceptions", json=_cluster()).json()
    assert (body["affected"], body["reviewReason"]) == (0, "no_object")

    _backup_check(factory, "b1", "n1")
    _report_guests(client, "n1", "pve", 101)

    assert _guest_marks(factory, "b1") == ("ok", {101: body["id"]})
    (listed,) = client.get("/exceptions").json()
    assert (listed["affected"], listed["reviewReason"]) == (1, None)


def test_changing_and_ending_a_cluster_exception_rates_every_node_again(client_db, monkeypatch):
    client, factory = client_db
    sent = _alerts(monkeypatch)
    _two_clusters(client, factory)
    eid = client.post("/exceptions", json=_cluster()).json()["id"]

    changed = client.put(f"/exceptions/{eid}", json=_cluster(vmid="*"))
    assert changed.status_code == 200, changed.text
    assert changed.json()["affected"] == 3
    assert _guest_marks(factory, "b2") == ("ok", {101: eid, 201: eid})
    assert _guest_marks(factory, "b3") == ("critical", {101: None})

    sent.clear()
    assert client.delete(f"/exceptions/{eid}").status_code == 204
    assert _guest_marks(factory, "b1") == ("critical", {101: None})
    assert _guest_marks(factory, "b2") == ("critical", {101: None, 201: None})
    # A problem that comes back is reported as any other, of each check.
    assert sorted(a[0] for a in sent) == ["b1", "b2"]


def test_an_object_exception_comes_before_the_one_of_the_cluster(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _two_clusters(client, factory)
    whole = client.post("/exceptions", json=_cluster()).json()["id"]
    own = client.post("/exceptions", json=_no_rating("b1", "guest-backup", "101")).json()["id"]

    assert _guest_marks(factory, "b1") == ("ok", {101: own})

    assert client.delete(f"/exceptions/{own}").status_code == 204
    assert _guest_marks(factory, "b1") == ("ok", {101: whole})


def test_a_node_whose_rating_fails_leaves_the_others_rated(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _two_clusters(client, factory)
    from app.routers import agent as agent_router

    evaluate = agent_router._evaluate_push_check

    def fail_first(db, check, *args, **kwargs):
        if check.id == "b1":
            raise RuntimeError("checker broke")
        return evaluate(db, check, *args, **kwargs)

    monkeypatch.setattr(agent_router, "_evaluate_push_check", fail_first)

    r = client.post("/exceptions", json=_cluster())

    assert r.status_code == 201, r.text
    assert _guest_marks(factory, "b1") == ("critical", {101: None})
    assert _guest_marks(factory, "b2")[1][101] == r.json()["id"]


def test_a_cluster_exception_rates_no_check_that_does_not_run(client_db, monkeypatch):
    client, factory = client_db
    _alerts(monkeypatch)
    _two_clusters(client, factory)
    with factory() as db:
        db.get(MonitorCheck, "b1").enabled = False
        db.commit()

    eid = client.post("/exceptions", json=_cluster()).json()["id"]

    assert _guest_marks(factory, "b1") == ("critical", {101: None})
    assert _guest_marks(factory, "b2")[1][101] == eid


# --- Two skips at once (R-2137) ----------------------------------------------------


def _meet_first(monkeypatch, module, name):
    """Each of two threads waits at its first call of module.name until the other comes
    too, at most two seconds: without a lock both read before either writes. With the
    lock the second thread comes only after the first has finished, so the two seconds
    running out is the normal case, not a failure; what the test checks comes after."""
    import threading

    barrier = threading.Barrier(2)
    seen = threading.local()
    real = getattr(module, name)

    def meet(*args, **kwargs):
        if not getattr(seen, "met", False):
            seen.met = True
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, meet)


def _at_once(*calls):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result() for f in [pool.submit(call) for call in calls]]


def _skips(factory, check_id="c1"):
    """The skips in force on the check."""
    with factory() as db:
        return len(check_skips(db, check_id))


@pytest.fixture()
def racing_client(client_db, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("the row lock needs Postgres")
    from fastapi.testclient import TestClient

    c, factory = client_db
    return TestClient(c.app, raise_server_exceptions=False), factory


def test_two_skips_at_once_leave_one_in_force(racing_client, monkeypatch):
    from app.routers import exceptions as exceptions_router

    c, factory = racing_client
    _check(factory)
    _scheduler_calls(monkeypatch)
    _meet_first(monkeypatch, exceptions_router, "check_skips")

    codes = sorted(
        r.status_code for r in _at_once(*[lambda: c.post("/exceptions", json=_skip())] * 2)
    )

    assert codes == [201, 409]
    assert _skips(factory) == 1


def test_a_toggle_answers_with_what_it_did_not_with_a_later_one(client_db, monkeypatch):
    from app.core.actor import Actor
    from app.routers import checks as checks_router

    c, factory = client_db
    _check(factory)

    def switched_on_again(db, check):
        # Another toggle that lands between the commit of this one and its answer.
        with factory() as other:
            checks_router.start_check(other, other.get(MonitorCheck, check.id), Actor("b", None))
            other.commit()

    monkeypatch.setattr(checks_router, "_schedule", switched_on_again)

    answer = c.post("/checks/c1/toggle")

    assert answer.status_code == 200
    assert answer.json()["enabled"] is False


def test_two_toggles_at_once_never_leave_two_skips(racing_client, monkeypatch):
    from app.routers import checks as checks_router

    c, factory = racing_client
    _check(factory)
    monkeypatch.setattr(checks_router, "add_check", lambda *a, **k: None)
    monkeypatch.setattr(checks_router, "remove_check", lambda *a, **k: None)
    _meet_first(monkeypatch, checks_router, "check_runs")

    answers = _at_once(*[lambda: c.post("/checks/c1/toggle")] * 2)

    assert [r.status_code for r in answers] == [200, 200]
    # One switched it off, the other, after it, on again.
    assert sorted(r.json()["enabled"] for r in answers) == [False, True]
    assert _skips(factory) == 0
