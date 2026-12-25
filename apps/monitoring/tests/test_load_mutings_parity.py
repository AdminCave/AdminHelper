# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""load_mutings answers for each time what load_muting answers for it (R-2507). It loads
the exceptions, their objects and tags once for all times, so a condition that is fresh
at one time and stale at another is where the two could part."""

import json
from datetime import datetime, timedelta

from sqlalchemy.orm import sessionmaker

from app.exception_scope import load_muting, load_mutings
from app.models import (
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
)

NOW = datetime(2026, 11, 25, 13, 0)
TIMES = [NOW, NOW + timedelta(minutes=30), NOW + timedelta(days=1)]
CHECKS = [("c1", "srv-1"), ("c2", "srv-1"), ("c3", "srv-1"), ("c4", "srv-2"), ("c5", None)]


def _check(db, id, interval="5m"):
    db.add(
        MonitorCheck(
            id=id,
            server_id="srv-1",
            name=id,
            check_type="ping",
            config="{}",
            interval=interval,
            severity="critical",
            enabled=True,
        )
    )


def _object(db, check_id):
    db.add(
        MonitorObjectState(
            check_id=check_id,
            object_key="obj",
            kind="service",
            name="obj",
            status="critical",
            reason="",
            since=NOW,
            fail_count=0,
            stable=True,
        )
    )


def _exc(id, scope_kind, **kw):
    columns = {"effect": "no_notify", "duration_kind": "permanent", "enabled": True}
    return MonitorException(id=id, scope_kind=scope_kind, origin="api", **columns | kw)


def _when(check_id, field, value):
    return {
        "server_id": "srv-1",
        "cond_check_id": check_id,
        "cond_object_key": "obj",
        "cond_field": field,
        "cond_value": value,
    }


def _seed(db):
    # Read at NOW: "fast" is stale half an hour later, "slow" only the next day.
    _check(db, "fast")
    _check(db, "slow", interval="1h")
    for id in ("c1", "c2", "c3"):
        _check(db, id)
    db.flush()
    _object(db, "fast")
    _object(db, "slow")
    values = json.dumps({"obj": {"metrics": [{"key": "days", "value": 5}]}})
    db.add_all(
        MonitorState(check_id=c, status="ok", last_check=NOW, object_values=values)
        for c in ("fast", "slow")
    )
    db.add(MonitorServerTag(server_id="srv-1", tag="db"))
    tomorrow = {"starts_at": TIMES[2], "ends_at": TIMES[2] + timedelta(hours=1)}
    db.add_all(
        [
            _exc("by-status", "check", check_id="c1", **_when("fast", "status", "critical")),
            _exc("by-value", "check", check_id="c2", **_when("slow", "days", "5")),
            _exc("by-tag", "tag", tag="db"),
            _exc("window", "check", check_id="c3", duration_kind="once", **tomorrow),
        ]
    )
    db.commit()


def _answers(muting, now_utc):
    over = {}
    for check_id, server_id in CHECKS:
        found = muting.over(check_id, "ping", server_id, now_utc)
        over[check_id] = found.id if found else None
    return sorted(e.id for e in muting.exceptions), over


def test_load_mutings_answers_like_load_muting_at_each_time(db_engine):
    with sessionmaker(bind=db_engine)() as db:
        _seed(db)

        mutings = load_mutings(db, TIMES)

        assert set(mutings) == set(TIMES)
        together = [_answers(mutings[t], t) for t in TIMES]
        assert together == [_answers(load_muting(db, t), t) for t in TIMES]
        # Each time has an answer of its own, so one answer for all times would fail.
        assert [ids for ids, _ in together] == [
            ["by-status", "by-tag", "by-value"],
            ["by-tag", "by-value"],
            ["by-tag", "window"],
        ]
        assert together[0][1] == {
            "c1": "by-status",
            "c2": "by-value",
            "c3": "by-tag",
            "c4": None,
            "c5": None,
        }
