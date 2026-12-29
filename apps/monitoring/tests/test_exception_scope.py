# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""When an exception applies and which one wins (R-1636, ADR 0004 §7): the duration
kinds, ended and disabled rows, the scopes, and the rank object > rule > check > check
type > server > tag > all. Object patterns and whether a check runs (R-1637). The state
of an exception with its window, condition and end, and the readers built on it (P2b,
R-1885)."""

import json
from datetime import datetime, timedelta
from fnmatch import fnmatchcase

import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.check_configs import CONFIG_MODELS
from app.exception_scope import (
    OBJECT_KINDS,
    SCOPE_RANK,
    Observed,
    check_runs,
    cluster_checks,
    composed_config,
    condition_met,
    conditions_gone,
    count_affected,
    covers,
    exception_state,
    in_force,
    is_maintenance_shaped,
    list_entries,
    load_list_exceptions,
    load_muting,
    load_no_notify,
    load_no_rating,
    load_observed,
    load_own_skips,
    load_rating_exceptions,
    load_skips,
    load_tags,
    mask,
    match_name,
    narrowest,
    object_pattern,
    review_reason,
    running_now,
    runs,
    split_list,
    unmask,
    value_text,
)
from app.models import (
    MonitorAgentLiveness,
    MonitorCheck,
    MonitorException,
    MonitorObjectState,
    MonitorServerTag,
    MonitorState,
)

NOW = datetime(2026, 11, 25, 13, 0)  # a Wednesday, 13:00 UTC


def exc(id="e1", scope_kind="all", **kw) -> MonitorException:
    defaults = {
        "effect": "no_notify",
        "duration_kind": "permanent",
        "enabled": True,
        "origin": "api",
    }
    defaults.update(kw)
    return MonitorException(id=id, scope_kind=scope_kind, **defaults)


def once(start: datetime, end: datetime, **kw) -> MonitorException:
    return exc(duration_kind="once", starts_at=start, ends_at=end, **kw)


def weekly(weekdays: list[int], start_time: str, minutes: int, tz: str = "UTC", **kw):
    return exc(
        duration_kind="weekly",
        weekdays=json.dumps(weekdays),
        start_time=start_time,
        duration_minutes=minutes,
        timezone=tz,
        **kw,
    )


def when(check_id: str, key: str, field: str, value: str) -> dict:
    """The columns of a condition: the exception applies while the object ``key`` of
    ``check_id`` reports ``value`` in ``field``."""
    return {
        "cond_check_id": check_id,
        "cond_object_key": key,
        "cond_field": field,
        "cond_value": value,
    }


def _check(db, id, server_id="srv-1", check_type="ping", enabled=True, interval="5m"):
    db.add(
        MonitorCheck(
            id=id,
            server_id=server_id,
            name=id,
            check_type=check_type,
            config="{}",
            interval=interval,
            severity="critical",
            enabled=enabled,
        )
    )


def _object(db, check_id, key, status="ok", gone_at=None, kind="service", name=None):
    db.add(
        MonitorObjectState(
            check_id=check_id,
            object_key=key,
            kind=kind,
            name=name or key,
            status=status,
            reason="",
            since=NOW,
            fail_count=0,
            stable=True,
            gone_at=gone_at,
        )
    )


class TestInForce:
    def test_permanent_always(self):
        assert in_force(exc(), NOW)

    def test_once_inside_and_end_exclusive(self):
        e = once(datetime(2026, 11, 25, 12, 0), datetime(2026, 11, 25, 14, 0))
        assert in_force(e, NOW)
        assert not in_force(e, datetime(2026, 11, 25, 14, 0))
        assert not in_force(e, datetime(2026, 11, 25, 11, 59))

    def test_once_without_times_never(self):
        assert not in_force(exc(duration_kind="once"), NOW)

    def test_weekly_across_midnight(self):
        # Tuesday 23:00 for two hours still runs Wednesday 00:30, not 01:00.
        e = weekly([1], "23:00", 120)
        assert in_force(e, datetime(2026, 11, 25, 0, 30))
        assert not in_force(e, datetime(2026, 11, 25, 1, 0))

    def test_weekly_in_its_timezone(self):
        # 14:00 Berlin is 13:00 UTC in November.
        e = weekly([2], "14:00", 30, tz="Europe/Berlin")
        assert in_force(e, NOW)
        assert not in_force(e, datetime(2026, 11, 25, 14, 0))

    def test_disabled_never(self):
        assert not in_force(exc(enabled=False), NOW)

    def test_ended_never(self):
        assert not in_force(exc(ended_at=datetime(2026, 11, 25, 12, 0)), NOW)

    def test_unknown_duration_never(self):
        assert not in_force(exc(duration_kind="sometimes"), NOW)


class TestCovers:
    @pytest.mark.parametrize(
        ("e", "hit"),
        [
            (exc(scope_kind="check", check_id="c1"), True),
            (exc(scope_kind="check", check_id="c2"), False),
            (exc(scope_kind="check_type", check_type="ping"), True),
            (exc(scope_kind="check_type", check_type="http"), False),
            (exc(scope_kind="server", server_id="srv-1"), True),
            (exc(scope_kind="server", server_id="srv-2"), False),
            (exc(scope_kind="all"), True),
            (exc(scope_kind="object"), False),
        ],
        ids=lambda v: v.scope_kind if isinstance(v, MonitorException) else str(v),
    )
    def test_scope(self, e, hit):
        assert covers(e, "c1", "ping", "srv-1") is hit

    @pytest.mark.parametrize(
        ("obj", "hit"),
        [
            (("disk", "/dev/sdb"), True),
            (("disk", "/dev/sdc"), True),
            (("disk", "/dev/nvme0n1"), False),
            (("mount", "/dev/sdb"), False),
            (None, False),
        ],
    )
    def test_object(self, obj, hit):
        e = exc(scope_kind="object", check_id="c1", object_kind="disk", object_pattern="/dev/sd?")
        assert covers(e, "c1", "smart_health", "srv-1", obj) is hit
        # Another check's object of the same name is not taken in.
        assert not covers(e, "c2", "smart_health", "srv-1", obj)

    def test_a_whole_check_takes_in_its_objects(self):
        assert covers(exc(scope_kind="check", check_id="c1"), "c1", "ping", "srv-1", ("disk", "x"))

    def test_empty_scope_value_covers_nothing(self):
        # A check without a server is not taken in by a server exception without one.
        assert not covers(exc(scope_kind="server", server_id=None), "c1", "ping", None)
        assert not covers(exc(scope_kind="check", check_id=None), None, "ping", "srv-1")
        assert not covers(exc(scope_kind="check_type", check_type=None), "c1", None, "srv-1")
        assert not covers(exc(scope_kind="tag", tag=None), "c1", "ping", "srv-1", tags={"db"})

    @pytest.mark.parametrize(
        ("e", "tags", "hit"),
        [
            (exc(scope_kind="tag", tag="db"), {"db", "web"}, True),
            (exc(scope_kind="tag", tag="db"), {"web"}, False),
            (exc(scope_kind="tag", tag="db"), set(), False),
            (exc(scope_kind="check_type", check_type="ping", tag="db"), {"db"}, True),
            (exc(scope_kind="check_type", check_type="ping", tag="db"), {"web"}, False),
            (exc(scope_kind="check_type", check_type="ping", tag="db"), set(), False),
            (exc(scope_kind="check_type", check_type="http", tag="db"), {"db"}, False),
            # Without a tag a check type exception takes in every server, as before.
            (exc(scope_kind="check_type", check_type="ping"), set(), True),
        ],
        ids=[
            "tag",
            "tag_other",
            "tag_none",
            "type_tag",
            "type_tag_other",
            "type_tag_none",
            "type_other_tag",
            "type_without_tag",
        ],
    )
    def test_tags_of_the_server(self, e, tags, hit):
        assert covers(e, "c1", "ping", "srv-1", tags=frozenset(tags)) is hit

    def test_a_rule_exception_takes_in_neither_check_nor_object(self):
        e = exc(scope_kind="rule", check_id="c1", rule_key="cpu", effect="no_rating")
        assert not covers(e, "c1", "probe", "srv-1")
        assert not covers(e, "c1", "probe", "srv-1", ("disk", "x"))

    def test_a_cluster_exception_takes_in_neither_check_nor_object(self):
        guest = {"object_kind": "guest-backup", "object_pattern": "101"}
        e = exc(scope_kind="cluster", cluster="pve", effect="no_rating", **guest)
        assert not covers(e, "p1", "proxmox_backup", "srv-1")
        assert not covers(e, "p1", "proxmox_backup", "srv-1", ("guest-backup", "101"))


class TestNarrowest:
    def test_rank_of_the_scopes(self):
        assert sorted(SCOPE_RANK, key=SCOPE_RANK.__getitem__) == [
            "object",
            "rule",
            "check",
            "check_type",
            "server",
            "tag",
            "cluster",
            "all",
        ]
        # A rule and a cluster exception never cover a check (they are the engine's), so the
        # six others fall away one by one, narrowest first.
        rows = [
            exc("a", "all"),
            exc("g", "tag", tag="db"),
            exc("s", "server", server_id="srv-1"),
            exc("t", "check_type", check_type="ping", tag="db"),
            exc("c", "check", check_id="c1"),
            exc("r", "rule", check_id="c1", rule_key="cpu"),
            exc("o", "object", check_id="c1", object_kind="disk", object_pattern="sd*"),
        ]
        obj, tags = ("disk", "sdb"), frozenset({"db"})
        for expected in ("o", "c", "t", "s", "g", "a"):
            assert narrowest(rows, "c1", "ping", "srv-1", NOW, obj, tags).id == expected
            rows = [r for r in rows if r.id != expected]
        assert narrowest(rows, "c1", "ping", "srv-1", NOW, obj, tags) is None

    def test_a_no_rating_goes_before_a_narrower_no_notify(self):
        # R-1903: of what is not rated nothing is left to report.
        rows = [
            exc("c", "check", check_id="c1", effect="no_notify"),
            exc("a", "server", server_id="srv-1", effect="no_rating"),
            exc("t", "check_type", check_type="ping", effect="no_rating"),
        ]
        assert narrowest(rows, "c1", "ping", "srv-1", NOW).id == "t"
        assert narrowest(rows[:2], "c1", "ping", "srv-1", NOW).id == "a"

    def test_rank_check_type_server_all(self):
        rows = [
            exc("a", "all"),
            exc("s", "server", server_id="srv-1"),
            exc("t", "check_type", check_type="ping"),
            exc("c", "check", check_id="c1"),
        ]
        for expected in ("c", "t", "s", "a"):
            assert narrowest(rows, "c1", "ping", "srv-1", NOW).id == expected
            rows = [r for r in rows if r.id != expected]
        assert narrowest(rows, "c1", "ping", "srv-1", NOW) is None

    def test_object_before_check(self):
        rows = [
            exc("c", "check", check_id="c1"),
            exc("o", "object", check_id="c1", object_kind="disk", object_pattern="/dev/sd*"),
        ]
        assert narrowest(rows, "c1", "smart_health", "srv-1", NOW, ("disk", "/dev/sdb")).id == "o"
        assert narrowest(rows, "c1", "smart_health", "srv-1", NOW, ("disk", "/dev/nvme0")).id == "c"
        assert narrowest(rows, "c1", "smart_health", "srv-1", NOW).id == "c"

    def test_only_those_in_force_and_covering(self):
        rows = [
            exc("c", "check", check_id="c1", enabled=False),
            exc("t", "check_type", check_type="http"),
            once(
                datetime(2026, 11, 26),
                datetime(2026, 11, 27),
                id="s",
                scope_kind="server",
                server_id="srv-1",
            ),
            exc("a", "all"),
        ]
        assert narrowest(rows, "c1", "ping", "srv-1", NOW).id == "a"

    def test_maintenance_window_wins_on_the_same_scope(self):
        window = once(
            datetime(2026, 11, 25, 12),
            datetime(2026, 11, 25, 14),
            id="z",
            scope_kind="server",
            server_id="srv-1",
        )
        permanent = exc("a", "server", server_id="srv-1")
        assert narrowest([permanent, window], "c1", "ping", "srv-1", NOW).id == "z"
        assert narrowest([window, permanent], "c1", "ping", "srv-1", NOW).id == "z"

    def test_id_settles_the_rest(self):
        rows = [exc("b", "server", server_id="srv-1"), exc("a", "server", server_id="srv-1")]
        assert narrowest(rows, "c1", "ping", "srv-1", NOW).id == "a"
        assert narrowest(list(reversed(rows)), "c1", "ping", "srv-1", NOW).id == "a"


class TestMaintenanceShaped:
    def test_server_and_all_once_and_weekly(self):
        assert is_maintenance_shaped(once(NOW, NOW, scope_kind="server", server_id="srv-1"))
        assert is_maintenance_shaped(weekly([0], "02:00", 60, scope_kind="all"))

    @pytest.mark.parametrize(
        "e",
        [
            exc(scope_kind="all"),  # permanent
            once(NOW, NOW, scope_kind="check", check_id="c1"),
            once(NOW, NOW, scope_kind="check_type", check_type="ping"),
            once(NOW, NOW, scope_kind="all", effect="skip"),
            once(NOW, NOW, scope_kind="all", ended_at=NOW),
            once(NOW, NOW, scope_kind="server", server_id=None),
            once(
                NOW, NOW, scope_kind="server", server_id="srv-1", **when("c9", "k", "status", "ok")
            ),
        ],
        ids=[
            "permanent",
            "check",
            "check_type",
            "other_effect",
            "ended",
            "server_without_server",
            "conditional",
        ],
    )
    def test_not(self, e):
        assert not is_maintenance_shaped(e)

    def test_disabled_is_still_a_window(self):
        # The facade lists switched-off windows too; enabled is in_force's question.
        assert is_maintenance_shaped(once(NOW, NOW, scope_kind="all", enabled=False))


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (True, "true"),
        (False, "false"),
        ("running", "running"),
        ("", ""),
        (3, "3"),
        (3.0, "3"),
        (-0.0, "0"),
        (2.5, "2.5"),
        (0.1, "0.1"),
        (1e21, "1e+21"),
        # R-1907: String() in node 22 gives these; repr writes 1e-05, 1.5e-07, 1e+20.
        (1e-5, "0.00001"),
        (1.5e-7, "1.5e-7"),
        (1e-6, "0.000001"),
        (1e-7, "1e-7"),
        (0.000123, "0.000123"),
        (123.456, "123.456"),
        (-2.5e-8, "-2.5e-8"),
        (-0.001, "-0.001"),
        (1.5e22, "1.5e+22"),
        (1e20, "100000000000000000000"),
        (123456789012345680000.0, "123456789012345680000"),
        (100.0, "100"),
        (5e-324, "5e-324"),
        (1.7976931348623157e308, "1.7976931348623157e+308"),
        (float("inf"), "Infinity"),
        (float("nan"), "NaN"),
        (None, None),
        ([1], None),
        ({"a": 1}, None),
    ],
)
def test_value_text_writes_a_value_as_the_desktop_does(value, text):
    assert value_text(value) == text


SEEN = {
    ("c9", "srv-1/service/backup"): Observed("srv-1", "critical", {"state": "running"}),
}


class TestCondition:
    @pytest.mark.parametrize(
        ("field", "value", "met"),
        [
            ("status", "critical", True),
            ("status", "ok", False),
            ("state", "running", True),
            ("state", "stopped", False),
            ("load", "1", None),  # the object names no such metric
        ],
    )
    def test_status_or_a_metric(self, field, value, met):
        e = exc(server_id="srv-1", **when("c9", "srv-1/service/backup", field, value))
        assert condition_met(e, SEEN) is met

    def test_without_the_object_no_data(self):
        assert condition_met(exc(**when("c9", "srv-1/service/other", "status", "ok")), SEEN) is None
        assert (
            condition_met(exc(**when("c8", "srv-1/service/backup", "status", "ok")), SEEN) is None
        )

    def test_an_object_of_another_server_counts_as_no_data(self):
        # ADR 0004 §15: a condition reads the exception's own server only.
        e = exc(server_id="srv-2", **when("c9", "srv-1/service/backup", "status", "critical"))
        assert condition_met(e, SEEN) is None
        e.server_id = "srv-1"
        assert condition_met(e, SEEN) is True
        # Without a server of its own (a check type, a tag, a central check) it has none
        # to read: no data, it rests (the API refuses such a condition anyway).
        e.server_id = None
        assert condition_met(e, SEEN) is None


class TestState:
    @pytest.mark.parametrize(
        ("e", "state"),
        [
            (exc(), ("active", None)),
            (exc(ended_at=NOW), ("ended", "ended")),
            (exc(ended_at=NOW, ended_reason="bound_changed"), ("ended", "bound_changed")),
            (exc(ended_at=NOW, ended_reason="bound_missing"), ("ended", "bound_missing")),
            (once(datetime(2026, 11, 25), NOW), ("ended", "expired")),  # end exclusive
            # Past its end it is over, switched off or not.
            (once(datetime(2026, 11, 25), NOW, enabled=False), ("ended", "expired")),
            (exc(enabled=False), ("resting", "disabled")),
            (once(datetime(2026, 11, 26), datetime(2026, 11, 27)), ("resting", "not_started")),
            (once(datetime(2026, 11, 25), datetime(2026, 11, 26)), ("active", None)),
            (weekly([0], "02:00", 60), ("resting", "outside_window")),
            (weekly([2], "12:00", 120), ("active", None)),
            # A condition reads its own server (ADR 0004 §15): the exception has one.
            (
                exc(server_id="srv-1", **when("c9", "srv-1/service/backup", "status", "critical")),
                ("active", None),
            ),
            (
                exc(server_id="srv-1", **when("c9", "srv-1/service/backup", "status", "ok")),
                ("resting", "condition_unmet"),
            ),
            (
                exc(server_id="srv-1", **when("c9", "srv-1/service/gone", "status", "ok")),
                ("resting", "condition_no_data"),
            ),
            # The window first: outside it the condition is not read.
            (
                weekly([0], "02:00", 60, **when("c9", "srv-1/service/backup", "status", "ok")),
                ("resting", "outside_window"),
            ),
        ],
        ids=[
            "permanent",
            "ended",
            "bound_changed",
            "bound_missing",
            "expired",
            "expired_disabled",
            "disabled",
            "not_started",
            "once_running",
            "outside_window",
            "weekly_running",
            "condition_met",
            "condition_unmet",
            "condition_no_data",
            "window_before_condition",
        ],
    )
    def test_state_and_reason(self, e, state):
        assert exception_state(e, NOW, SEEN) == state

    def test_a_condition_without_observed_objects_rests(self):
        e = exc(**when("c9", "srv-1/service/backup", "status", "critical"))
        assert exception_state(e, NOW) == ("resting", "condition_no_data")


NAMES = [
    "/dev/bus/0 [megaraid_disk_00]",
    "/srv/a*b?c[d]",
    "[",
    "]",
    "[!x]",
    "[[]",
    "nginx.service",
    "",
]


class TestMask:
    @pytest.mark.parametrize("name", NAMES)
    def test_unmask_takes_back_mask(self, name):
        assert unmask(mask(name)) == name

    def test_megaraid_name(self):
        assert mask("/dev/bus/0 [megaraid_disk_00]") == "/dev/bus/0 [[]megaraid_disk_00]"

    @pytest.mark.parametrize("name", NAMES)
    def test_masked_pattern_matches_only_its_name(self, name):
        assert fnmatchcase(name, mask(name))
        others = [n for n in NAMES if n != name] + [name + "x", "x" + name, name.upper() + "Z"]
        assert [n for n in others if fnmatchcase(n, mask(name))] == []

    def test_wildcards_stay_literal(self):
        assert not fnmatchcase("/srv/aXbYcd", mask("/srv/a*b?c[d]"))

    @pytest.mark.parametrize("pattern", ["nginx*", "sd?", "/dev/sd[ab]", "[!a]", "[", "a[*"])
    def test_a_glob_has_no_name(self, pattern):
        assert unmask(pattern) is None


def test_the_list_of_a_check_reads_as_a_list_without_an_exception_too():
    # R-1848 (Kevin 2026-11-30): the form a client reads does not hang on the data.
    config = {"mode": "auto", "ignore": "nginx.service, cron*"}
    assert composed_config("service_process", config, []) == {
        "mode": "auto",
        "ignore": ["nginx.service", "cron*"],
    }
    assert composed_config("service_process", {"mode": "auto"}, []) == {"mode": "auto"}
    assert composed_config("cpu", {"warn": 80}, []) == {"warn": 80}


def test_list_entries_keeps_the_first_of_each_entry_in_order():
    assert list_entries("mount", ["/a", "/b", "/a", "/c", "/b"]) == ["/a", "/b", "/c"]
    assert list_entries("guest-backup", [101, "101", 101, 102]) == [101, "101", 102]
    # A stored config may carry what no schema took: an entry that is no hashable value
    # still counts once.
    assert list_entries("mount", [["/x"], "/a", ["/x"], {"k": 1}, {"k": 1}]) == [
        ["/x"],
        "/a",
        {"k": 1},
    ]
    assert list_entries("service", "a, b,a , c") == ["a", "b", "c"]


def test_list_entries_compares_each_entry_with_few_others():
    # R-1882: a long stored list is read with every check; the cost grows with its length,
    # not with its square.
    compared = 0

    class Entry(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            nonlocal compared
            compared += 1
            return str.__eq__(self, other)

    entries = [Entry(f"/m{i}") for i in range(400)]
    assert list_entries("mount", entries) == entries
    assert compared < 400


class CountedEntry(str):
    """A list entry that counts how often it is compared."""

    compared = 0
    __hash__ = str.__hash__

    def __eq__(self, other):
        CountedEntry.compared += 1
        return str.__eq__(self, other)


def mount_exc(i: int, name: str) -> MonitorException:
    return exc(f"m{i}", "object", check_id="c1", object_kind="mount", object_pattern=mask(name))


def test_composed_config_compares_each_entry_with_few_others():
    # R-1898: the API shows the list with every check it reads; the cost grows with
    # the list and the exceptions, not with their product.
    CountedEntry.compared = 0
    own = [CountedEntry(f"/own{i}") for i in range(400)]
    exceptions = [mount_exc(i, f"/x{i}") for i in range(400)]
    shown = composed_config("agent_resources", {"ignore_mounts": own}, exceptions)
    assert CountedEntry.compared < 2000
    assert shown["ignore_mounts"] == sorted(own + [f"/x{i}" for i in range(400)])


def test_composed_config_shows_each_entry_once():
    config = {"ignore_mounts": ["/b", "/a", ["/l"], "/a"]}
    exceptions = [mount_exc(1, "/a"), mount_exc(2, "/c"), mount_exc(3, "/c")]
    shown = composed_config("agent_resources", config, exceptions)["ignore_mounts"]
    assert sorted(map(str, shown)) == sorted(["/a", "/b", "/c", "['/l']"])


def test_split_list_compares_each_entry_with_few_others():
    # R-1897: storing a check splits its list against the standing exceptions; the cost
    # grows with both, not with their product.
    CountedEntry.compared = 0
    names = [f"/m{i}" for i in range(400)]
    standing = [mount_exc(i, name) for i, name in enumerate(names)]
    config = {"ignore_mounts": [CountedEntry(n) for n in names]}
    stored, patterns, left = split_list("mount", config, None, standing)
    assert CountedEntry.compared < 2000
    assert (stored, patterns, left) == ({"ignore_mounts": []}, [], [])


def test_split_list_matches_every_exception_that_reads_as_an_entry():
    standing = [mount_exc(1, "/a"), mount_exc(2, "/a"), mount_exc(3, "/gone")]
    config = {"ignore_mounts": ["/a", "/new", ["/l"]]}
    stored, patterns, left = split_list("mount", config, None, standing)
    assert stored == {"ignore_mounts": [["/l"]]}
    assert patterns == [mask("/new")]
    assert [x.id for x in left] == ["m3"]


def test_object_kinds_name_a_list_of_their_check_type():
    for kind in OBJECT_KINDS.values():
        assert kind.list_key in CONFIG_MODELS[kind.check_type].model_fields


def test_runs(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        for id, enabled in (
            ("skipped", True),
            ("ended", True),
            ("switched-off-skip", True),
            ("timed", True),
            ("held", True),
            ("held-and-skipped", True),
            ("held-by-a-deleted-one", True),
            ("column-off", False),
            ("column-null", None),
            ("plain", True),
        ):
            db.add(
                MonitorCheck(
                    id=id,
                    name=id,
                    check_type="ping",
                    config="{}",
                    interval="5m",
                    severity="critical",
                )
            )
            db.flush()
            db.get(MonitorCheck, id).enabled = enabled
        db.add_all(
            [
                exc("s1", "check", check_id="skipped", effect="skip"),
                exc("s2", "check", check_id="ended", effect="skip", ended_at=NOW),
                exc("s3", "check", check_id="switched-off-skip", effect="skip", enabled=False),
                # A timed or wide skip holds a check through its mark, not by itself.
                once(
                    datetime(2020, 1, 1),
                    datetime(2099, 1, 1),
                    id="s4",
                    scope_kind="check",
                    check_id="timed",
                    effect="skip",
                ),
                exc("n1", "check", check_id="plain"),  # no_notify does not stop a check
                exc("s5", "server", server_id="srv-1", effect="skip"),
                exc("s6", "check", check_id="held-and-skipped", effect="skip"),
            ]
        )
        db.get(MonitorCheck, "held").skipped_by = "s5"
        db.get(MonitorCheck, "held-and-skipped").skipped_by = "s5"
        db.get(MonitorCheck, "held-by-a-deleted-one").skipped_by = "s0"
        db.commit()
        running = {c.id for c in db.query(MonitorCheck).filter(runs)}
        assert running == {"ended", "switched-off-skip", "timed", "plain"}
        assert {c.id for c in db.query(MonitorCheck) if check_runs(db, c)} == running
        # What names the skip prefers the one the check is switched off with.
        own = {"skipped": "s1", "held-and-skipped": "s6"}
        assert {k: v.id for k, v in load_own_skips(db).items()} == own
        assert {k: v.id for k, v in load_skips(db).items()} == own | {"held": "s5"}
    finally:
        db.close()


def test_running_now_weighs_the_skips_themselves(db_engine):
    # R-1903: no check carries a mark here, as in the minute before the sync.
    week = {"weekdays": json.dumps([NOW.weekday()]), "start_time": "13:00", "timezone": "UTC"}
    db = sessionmaker(bind=db_engine)()
    try:
        for id, server_id, check_type in (
            ("plain", "srv-1", "ping"),
            ("switched-off", "srv-1", "ping"),
            ("column-off", "srv-1", "ping"),
            ("timed", "srv-1", "ping"),
            ("timed-over", "srv-1", "ping"),
            ("weekly", "srv-1", "ping"),
            ("typed", "srv-1", "http"),
            ("typed-tagged", "srv-tag", "tcp"),
            ("typed-untagged", "srv-1", "tcp"),
            ("on-server", "srv-2", "ping"),
            ("on-resting-server", "srv-3", "ping"),
            ("on-tag", "srv-lab", "ping"),
            ("without-server", None, "ping"),
        ):
            _check(db, id, server_id=server_id, check_type=check_type)
        db.flush()
        db.get(MonitorCheck, "column-off").enabled = False
        db.add_all(
            [
                MonitorServerTag(server_id="srv-tag", tag="web"),
                MonitorServerTag(server_id="srv-lab", tag="lab"),
                exc("s1", "check", check_id="switched-off", effect="skip"),
                once(
                    NOW,
                    NOW + timedelta(hours=1),
                    id="s2",
                    scope_kind="check",
                    check_id="timed",
                    effect="skip",
                ),
                once(
                    NOW - timedelta(hours=1),
                    NOW,
                    id="s3",
                    scope_kind="check",
                    check_id="timed-over",
                    effect="skip",
                ),
                exc(
                    "s4",
                    "check",
                    check_id="weekly",
                    effect="skip",
                    duration_kind="weekly",
                    duration_minutes=60,
                    **week,
                ),
                exc("s5", "check_type", check_type="http", effect="skip"),
                exc("s6", "check_type", check_type="tcp", tag="web", effect="skip"),
                exc("s7", "server", server_id="srv-2", effect="skip"),
                exc("s8", "server", server_id="srv-3", effect="skip", enabled=False),
                exc("s9", "tag", tag="lab", effect="skip"),
                # Neither stops a check: one skips an object, the other only mutes.
                exc(
                    "s10",
                    "object",
                    check_id="plain",
                    object_kind="mount",
                    object_pattern="*",
                    effect="skip",
                ),
                exc("n1", "server", server_id="srv-1"),
            ]
        )
        db.commit()
        checks = db.query(MonitorCheck).all()
        assert running_now(db, checks, NOW) == {
            "plain",
            "timed-over",
            "typed-untagged",
            "on-resting-server",
            "without-server",
        }
        assert running_now(db, [], NOW) == set()
        # The switch counts as it stands in the database, not as the session loaded it.
        db.query(MonitorCheck).filter(MonitorCheck.id == "plain").update(
            {MonitorCheck.enabled: False}, synchronize_session=False
        )
        assert running_now(db, [c for c in checks if c.id == "plain"], NOW) == set()
    finally:
        db.close()


def test_load_no_rating(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        for id in ("c1", "c2"):
            db.add(
                MonitorCheck(
                    id=id,
                    name=id,
                    check_type="smart_health",
                    config="{}",
                    interval="5m",
                    severity="critical",
                )
            )
        disk = {"effect": "no_rating", "object_kind": "disk"}
        db.add_all(
            [
                exc("b", "object", check_id="c1", object_pattern="/dev/sdb", **disk),
                exc("a", "object", check_id="c1", object_pattern="/dev/sda", **disk),
                exc("ended", "object", check_id="c1", object_pattern="x", ended_at=NOW, **disk),
                exc("off", "object", check_id="c1", object_pattern="y", enabled=False, **disk),
                exc("other", "object", check_id="c2", object_pattern="/dev/sda", **disk),
                exc("mute", "check", check_id="c1"),
                # Not in the lists: an old desktop that sends a list back must not end them.
                once(
                    NOW,
                    datetime(2099, 1, 1),
                    id="timed",
                    scope_kind="object",
                    check_id="c1",
                    object_pattern="/dev/sdc",
                    **disk,
                ),
                exc(
                    "bound",
                    "object",
                    check_id="c1",
                    object_pattern="/dev/sdd",
                    bound_metric="state",
                    bound_value='"failed"',
                    **disk,
                ),
                exc(
                    "cond",
                    "object",
                    check_id="c1",
                    object_pattern="/dev/sde",
                    **when("c2", "srv-1/disk/sda", "status", "ok"),
                    **disk,
                ),
                exc("rule", "rule", check_id="c1", rule_key="cpu", effect="no_rating"),
            ]
        )
        db.commit()
        assert [e.id for e in load_no_rating(db, "c1")] == ["a", "b"]
        lists = load_list_exceptions(db, ["c1", "c2"])
        assert {cid: [e.id for e in rows] for cid, rows in lists.items()} == {
            "c1": ["a", "b"],
            "c2": ["other"],
        }
    finally:
        db.close()


def test_load_no_notify(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        db.add(
            MonitorCheck(
                id="c1",
                name="C",
                check_type="ping",
                config="{}",
                interval="5m",
                severity="critical",
            )
        )
        db.add_all(
            [
                exc("keep-1", "all"),
                exc("keep-2", "check", check_id="c1"),
                exc("off", "all", enabled=False),
                exc("ended", "all", ended_at=NOW),
                exc("skip", "all", effect="skip"),
            ]
        )
        db.commit()
        assert sorted(e.id for e in load_no_notify(db)) == ["keep-1", "keep-2"]
    finally:
        db.close()


def test_load_observed_reads_the_objects_present_of_checks_that_run(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "c1")
        _check(db, "c2", server_id="srv-2")
        _check(db, "off", enabled=False)
        db.flush()
        _object(db, "c1", "k1", "warning")
        _object(db, "c1", "k2")  # asked for of c2 only: not read for c1
        _object(db, "c1", "gone", gone_at=NOW)
        _object(db, "c2", "k2")
        _object(db, "off", "k1")
        metrics = [
            {"key": "state", "value": "running"},
            {"key": "load", "value": 2.0},
            {"key": "none", "value": None},
            {"key": "state", "value": "second"},  # the first of a key counts
        ]
        db.add(
            MonitorState(
                check_id="c1",
                status="warning",
                last_check=NOW,
                object_values=json.dumps({"k1": {"metrics": metrics, "attributes": []}}),
            )
        )
        # Unreadable values leave the object its status, without metrics.
        db.add(MonitorState(check_id="c2", status="ok", last_check=NOW, object_values="{not json"))
        db.commit()
        rows = [
            exc("e1", **when("c1", "k1", "status", "ok")),
            exc("e2", **when("c2", "k2", "status", "ok")),
            exc("e3", **when("c1", "gone", "status", "ok")),
            exc("e4", **when("off", "k1", "status", "ok")),
            exc("e5", **when("c1", "missing", "status", "ok")),
            exc("plain"),
        ]

        assert load_observed(db, rows, NOW) == {
            ("c1", "k1"): Observed("srv-1", "warning", {"state": "running", "load": "2"}),
            ("c2", "k2"): Observed("srv-2", "ok", {}),
        }
    finally:
        db.close()


def test_a_condition_on_a_small_value_holds_as_the_desktop_wrote_it(db_engine):
    # R-1907: the desktop takes the value it shows with String(): 0.00001, not 1e-05.
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "c1")
        db.flush()
        _object(db, "c1", "k1", "warning")
        metrics = [{"key": "rate", "value": 1e-5}, {"key": "tiny", "value": 1.5e-7}]
        db.add(
            MonitorState(
                check_id="c1",
                status="warning",
                last_check=NOW,
                object_values=json.dumps({"k1": {"metrics": metrics, "attributes": []}}),
            )
        )
        db.commit()
        rate = exc("e1", server_id="srv-1", **when("c1", "k1", "rate", "0.00001"))
        tiny = exc("e2", server_id="srv-1", **when("c1", "k1", "tiny", "1.5e-7"))
        observed = load_observed(db, [rate, tiny], NOW)
        assert condition_met(rate, observed) is True
        assert condition_met(tiny, observed) is True
    finally:
        db.close()


def test_load_observed_reads_an_object_only_while_its_value_is_fresh(db_engine):
    # ADR 0004 §6.4: a value too old counts as none, so the exception rests and the problem
    # is reported. Fresh is two runs plus an agent run, as for a rule's condition. A
    # scheduled check runs at its interval. A push check runs with each report of its agent:
    # fresh while the agent reported within its two runs plus one, and while the check's
    # result is no older than two runs of a collector the agent throttles 8 times, plus one.
    db = sessionmaker(bind=db_engine)()
    run = timedelta(seconds=300)
    try:
        # Scheduled, every hour, on a server without an agent: its liveness plays no part.
        _check(db, "ping", server_id="srv-9", interval="1h")
        _check(db, "ping-late", server_id="srv-9", interval="1h")
        _check(db, "never", server_id="srv-9")
        _check(db, "no-state", server_id="srv-9")
        # Push: the interval plays no part.
        _check(db, "svc", check_type="service_process", interval="1h")
        _check(db, "svc-old", check_type="service_process", interval="1h")
        _check(db, "svc-quiet", server_id="srv-2", check_type="service_process")
        _check(db, "svc-no-agent", server_id="srv-3", check_type="service_process")
        db.flush()
        last = {
            "ping": NOW - 2 * timedelta(hours=1) - run,
            "ping-late": NOW - 2 * timedelta(hours=1) - run - timedelta(seconds=1),
            "never": None,
            "svc": NOW - 2 * 8 * run - run,
            "svc-old": NOW - 2 * 8 * run - run - timedelta(seconds=1),
            "svc-quiet": NOW - 3 * run - timedelta(seconds=1),
            "svc-no-agent": NOW,
        }
        for check_id in (*last, "no-state"):
            _object(db, check_id, "k")
        for check_id, at in last.items():
            db.add(MonitorState(check_id=check_id, status="ok", last_check=at))
        db.add(MonitorAgentLiveness(server_id="srv-1", last_report_at=NOW - 3 * run))
        db.add(
            MonitorAgentLiveness(
                server_id="srv-2", last_report_at=NOW - 3 * run - timedelta(seconds=1)
            )
        )
        db.commit()
        rows = [exc(c, **when(c, "k", "status", "ok")) for c in (*last, "no-state")]

        observed = load_observed(db, rows, NOW)

        assert observed == {
            ("ping", "k"): Observed("srv-9", "ok", {}),
            ("svc", "k"): Observed("srv-1", "ok", {}),
        }
        stale = exc(server_id="srv-1", **when("svc-old", "k", "status", "ok"))
        assert exception_state(stale, NOW, observed) == ("resting", "condition_no_data")
    finally:
        db.close()


def test_without_a_condition_or_a_tag_nothing_is_queried():
    # No session at all: a query would fail.
    assert load_observed(None, [exc(), exc("t", "tag", tag=None)], NOW) == {}
    assert load_tags(None, [exc(), exc("c", **when("c1", "k", "status", "ok"))]) == {}


def test_load_tags_reads_the_tags_the_exceptions_name(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        db.add_all(
            [
                MonitorServerTag(server_id="srv-1", tag="db"),
                MonitorServerTag(server_id="srv-1", tag="web"),
                MonitorServerTag(server_id="srv-2", tag="web"),
                MonitorServerTag(server_id="srv-3", tag="other"),
            ]
        )
        db.commit()
        rows = [exc("g", "tag", tag="db"), exc("t", "check_type", check_type="ping", tag="web")]

        assert load_tags(db, rows) == {
            "srv-1": frozenset({"db", "web"}),
            "srv-2": frozenset({"web"}),
        }
    finally:
        db.close()


def test_load_muting_keeps_the_active_ones_and_reads_the_tags(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "c1")
        _check(db, "c2", server_id="srv-2")
        _check(db, "svc")
        _check(db, "svc2", server_id="srv-2")
        db.flush()
        _object(db, "svc", "srv-1/service/backup", "critical")
        _object(db, "svc2", "srv-2/service/backup", "ok")
        # Both conditions read a fresh value.
        db.add_all(MonitorState(check_id=c, status="ok", last_check=NOW) for c in ("svc", "svc2"))
        db.add(MonitorServerTag(server_id="srv-1", tag="db"))
        backup = "srv-1/service/backup"
        db.add_all(
            [
                exc("tag-db", "tag", tag="db"),
                exc(
                    "met",
                    "check",
                    check_id="c1",
                    server_id="srv-1",
                    **when("svc", backup, "status", "critical"),
                ),
                exc(
                    "unmet",
                    "server",
                    server_id="srv-2",
                    **when("svc2", "srv-2/service/backup", "status", "critical"),
                ),
                # Its object lies on srv-1: no data for an exception of srv-2.
                exc(
                    "foreign",
                    "check",
                    check_id="c2",
                    server_id="srv-2",
                    **when("svc", backup, "status", "critical"),
                ),
                once(datetime(2099, 1, 1), datetime(2099, 1, 2), id="later", scope_kind="all"),
                exc("skip", "check", check_id="c2", effect="skip"),
            ]
        )
        db.commit()

        muting = load_muting(db, NOW)

        assert sorted(e.id for e in muting.exceptions) == ["met", "tag-db"]
        assert muting.tags == {"srv-1": frozenset({"db"})}
        assert muting.over("c1", "ping", "srv-1", NOW).id == "met"  # check before tag
        assert muting.over("c3", "ping", "srv-1", NOW).id == "tag-db"
        assert muting.over("c2", "ping", "srv-2", NOW) is None
        assert muting.over("c4", "ping", None, NOW) is None
    finally:
        db.close()


@pytest.fixture()
def db(db_engine):
    db = sessionmaker(bind=db_engine)()
    yield db
    db.close()


def test_unrated_names_in_sql_the_checks_a_no_rating_covers(db):
    # R-1903: the counts and the order of a page read it, Muting.over each entry of the page.
    _check(db, "a1")
    _check(db, "a2", check_type="dns")
    _check(db, "b1", server_id="srv-2")
    _check(db, "b2", server_id="srv-2", check_type="dns")
    _check(db, "z", server_id=None, check_type="dns")
    db.add(MonitorServerTag(server_id="srv-2", tag="lab"))
    db.commit()

    def rows(*exceptions):
        for e in exceptions:
            db.add(e)
        db.commit()
        muting = load_muting(db, NOW)
        named = {i for (i,) in db.query(MonitorCheck.id).filter(muting.unrated())}
        # The rest is the rest, the check without a server included.
        rest = {i for (i,) in db.query(MonitorCheck.id).filter(~muting.unrated())}
        assert (named | rest, named & rest) == ({"a1", "a2", "b1", "b2", "z"}, set())
        covered = set()
        for c in db.query(MonitorCheck):
            over = muting.over(c.id, c.check_type, c.server_id, NOW)
            if over is not None and over.effect == "no_rating":
                covered.add(c.id)
        assert named == covered
        for e in exceptions:
            db.delete(e)
        db.commit()
        return named

    def calm(scope_kind, id="e", **kw):
        return exc(id, scope_kind, effect="no_rating", **kw)

    assert rows() == set()
    assert rows(calm("check", check_id="a1", server_id="srv-1")) == {"a1"}
    assert rows(calm("check_type", check_type="dns")) == {"a2", "b2", "z"}
    assert rows(calm("check_type", check_type="dns", tag="lab")) == {"b2"}
    assert rows(calm("server", server_id="srv-1")) == {"a1", "a2"}
    assert rows(calm("tag", tag="lab")) == {"b1", "b2"}
    assert rows(calm("check", check_id="a1"), calm("tag", "f", tag="lab")) == {"a1", "b1", "b2"}
    # Neither a no_notify nor a no_rating that takes part in the rating itself.
    assert rows(exc("n", "server", server_id="srv-1", effect="no_notify")) == set()
    assert rows(calm("rule", check_id="a1", rule_key="cpu")) == set()
    # One that rests.
    once_over = {"duration_kind": "once", "starts_at": NOW - timedelta(days=2)}
    assert rows(calm("server", server_id="srv-1", **once_over, ends_at=NOW - timedelta(1))) == set()


def test_load_rating_exceptions_takes_the_active_ones_of_objects_and_rules(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "c1", check_type="probe")
        _check(db, "c2", check_type="probe")
        _check(db, "svc")
        db.flush()
        _object(db, "svc", "srv-1/service/backup", "ok")
        db.add(MonitorState(check_id="svc", status="ok", last_check=NOW))
        rating = {"effect": "no_rating"}
        disk = {"object_kind": "disk", **rating}
        db.add_all(
            [
                exc("a", "object", check_id="c1", object_pattern="/dev/sda", **disk),
                exc("r", "rule", check_id="c1", rule_key="cpu", **rating),
                once(
                    datetime(2026, 11, 25),
                    datetime(2026, 11, 26),
                    id="t-in",
                    scope_kind="object",
                    check_id="c1",
                    object_pattern="/dev/sdb",
                    **disk,
                ),
                once(
                    datetime(2026, 11, 26),
                    datetime(2026, 11, 27),
                    id="t-out",
                    scope_kind="object",
                    check_id="c1",
                    object_pattern="/dev/sdc",
                    **disk,
                ),
                exc(
                    "cond",
                    "rule",
                    check_id="c1",
                    server_id="srv-1",
                    rule_key="mem",
                    **when("svc", "srv-1/service/backup", "status", "ok"),
                    **rating,
                ),
                exc(
                    "cond-unmet",
                    "rule",
                    check_id="c1",
                    rule_key="disk",
                    **when("svc", "srv-1/service/backup", "status", "critical"),
                    **rating,
                ),
                exc("ended", "rule", check_id="c1", rule_key="x", ended_at=NOW, **rating),
                exc("off", "rule", check_id="c1", rule_key="y", enabled=False, **rating),
                exc("mute", "check", check_id="c1"),
                exc("other", "rule", check_id="c2", rule_key="cpu", **rating),
            ]
        )
        db.commit()

        assert [e.id for e in load_rating_exceptions(db, "c1", NOW)] == ["a", "cond", "r", "t-in"]
    finally:
        db.close()


def test_load_rating_exceptions_takes_those_of_the_cluster_last(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "p1", check_type="proxmox_backup")
        db.flush()
        guest = {"object_kind": "guest-backup", "object_pattern": "101", "effect": "no_rating"}
        db.add_all(
            [
                exc("a", "cluster", cluster="pve", **guest),
                exc("b-ended", "cluster", cluster="pve", ended_at=NOW, **guest),
                exc("c-off", "cluster", cluster="pve", enabled=False, **guest),
                once(
                    datetime(2026, 11, 26),
                    datetime(2026, 11, 27),
                    id="d-later",
                    scope_kind="cluster",
                    cluster="pve",
                    **guest,
                ),
                exc("e-other", "cluster", cluster="lab", **guest),
                exc("z", "object", check_id="p1", **guest),
            ]
        )
        db.commit()

        def ids(cluster):
            return [e.id for e in load_rating_exceptions(db, "p1", NOW, cluster)]

        assert ids("pve") == ["z", "a"]
        assert ids("lab") == ["z", "e-other"]
        assert ids(None) == ["z"]
    finally:
        db.close()


def test_cluster_checks_names_the_checks_with_present_guests_of_the_cluster(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        _seed_affected(db)
        assert cluster_checks(db, "pve") == ["b1", "b2"]
        assert cluster_checks(db, "lab") == ["b3"]
        assert cluster_checks(db, "none") == []
    finally:
        db.close()


@pytest.mark.parametrize(
    ("kind", "name", "attributes", "match"),
    [
        ("mount", "/data", {"device": "sda"}, "/data"),
        ("container", "web", {}, "web"),
        ("service", "nginx", {}, "nginx"),
        # Disks are matched by device path, guests by VMID (the lists of their checks).
        ("disk", "Samsung SSD", {"device": "/dev/sda"}, "/dev/sda"),
        ("disk", "Samsung SSD", {}, None),
        ("guest-backup", "web (local)", {"vmid": "101"}, "101"),
        ("guest-backup", "web (local)", {}, None),
    ],
)
def test_match_name(kind, name, attributes, match):
    assert match_name(kind, name, attributes) == match


@pytest.mark.parametrize(
    ("kind", "name", "entry", "pattern"),
    [
        ("mount", "/srv/a*b", {}, "/srv/a[*]b"),
        ("disk", "x", {"attributes": [{"key": "device", "value": "/dev/sd[a]"}]}, "/dev/sd[[]a]"),
        ("disk", "x", {"attributes": [{"key": "device", "value": 3}]}, None),
        ("disk", "x", None, None),
        ("guest-backup", "web", {"attributes": [{"key": "vmid", "value": "101"}]}, "101"),
        # A kind no object exception names has no pattern.
        ("check", "c1", {}, None),
        ("volume", "v", {}, None),
    ],
)
def test_object_pattern_names_the_object_alone(kind, name, entry, pattern):
    assert object_pattern(kind, name, entry) == pattern


def _seed_affected(db):
    """Checks and objects of the count_affected tests, and the exceptions of every scope
    with the count each one takes in."""
    _check(db, "m1", check_type="agent_resources")
    _check(db, "d1", check_type="smart_health")
    _check(db, "p1", server_id="srv-2")
    _check(db, "z1", server_id=None)
    for n in (1, 2, 3, 4):
        _check(db, f"b{n}", server_id=f"pve-{n}", check_type="proxmox_backup")
    db.flush()
    _object(db, "m1", "data", kind="mount", name="/data")
    _object(db, "m1", "srv", kind="mount", name="/srv")
    _object(db, "m1", "old", kind="mount", name="/old", gone_at=NOW)
    _object(db, "d1", "sda", kind="disk", name="SSD")
    _object(db, "d1", "sdb", kind="disk", name="HDD")
    _object(db, "p1", "p1", kind="check")
    _object(db, "z1", "z1", kind="check")
    disks = {
        "sda": {"metrics": [], "attributes": [{"key": "device", "value": "/dev/sda"}]},
        "sdb": {"metrics": [], "attributes": [{"key": "device", "value": "/dev/sdb"}]},
    }
    db.add(MonitorState(check_id="d1", status="ok", object_values=json.dumps(disks)))
    # Two nodes of one cluster, one of another and one that names none; a VMID is unique in
    # its cluster only.
    guests = {
        "b1": [("pve", "101"), ("pve", "102")],
        "b2": [("pve", "201"), ("pve", "299")],
        "b3": [("lab", "101")],
        "b4": [(None, "101")],
    }
    for check_id, names in guests.items():
        values = {}
        for cluster, vmid in names:
            gone_at = NOW if vmid == "299" else None
            _object(db, check_id, vmid, kind="guest-backup", name=f"vm {vmid}", gone_at=gone_at)
            attributes = [{"key": "vmid", "value": vmid}]
            if cluster is not None:
                attributes.append({"key": "cluster", "value": cluster})
            values[vmid] = {"metrics": [], "attributes": attributes}
        db.add(MonitorState(check_id=check_id, status="ok", object_values=json.dumps(values)))
    db.add(MonitorServerTag(server_id="srv-2", tag="web"))
    db.commit()
    rows = [
        exc("o-mounts", "object", check_id="m1", object_kind="mount", object_pattern="/*"),
        exc("o-data", "object", check_id="m1", object_kind="mount", object_pattern="/data"),
        exc("o-gone", "object", check_id="m1", object_kind="mount", object_pattern="/old"),
        exc("o-kind", "object", check_id="m1", object_kind="disk", object_pattern="*"),
        exc("o-disk", "object", check_id="d1", object_kind="disk", object_pattern="/dev/sda"),
        exc("o-name", "object", check_id="d1", object_kind="disk", object_pattern="SSD"),
        exc("c-one", "cluster", cluster="pve", object_kind="guest-backup", object_pattern="101"),
        exc("c-all", "cluster", cluster="pve", object_kind="guest-backup", object_pattern="*"),
        exc("c-gone", "cluster", cluster="pve", object_kind="guest-backup", object_pattern="299"),
        exc("c-lab", "cluster", cluster="lab", object_kind="guest-backup", object_pattern="1*"),
        exc("c-none", "cluster", cluster="x", object_kind="guest-backup", object_pattern="101"),
        exc("check", "check", check_id="m1"),
        exc("rule", "rule", check_id="p1", rule_key="slow"),
        exc("type", "check_type", check_type="ping"),
        exc("type-tag", "check_type", check_type="ping", tag="web"),
        exc("type-none", "check_type", check_type="docker_health"),
        exc("server", "server", server_id="srv-1"),
        exc("server-none", "server", server_id="srv-9"),
        exc("tag", "tag", tag="web"),
        exc("tag-none", "tag", tag="db"),
        exc("all"),
    ]
    return rows, {
        "o-mounts": 2,
        "o-data": 1,
        "o-gone": 0,
        "o-kind": 0,
        "o-disk": 1,
        "o-name": 0,  # a disk is named by its device, not by its model
        "c-one": 1,
        "c-all": 3,  # both nodes, not the guest that is gone
        "c-gone": 0,
        "c-lab": 1,
        "c-none": 0,
        "check": 2,
        "rule": 1,
        "type": 2,  # p1 and the central z1
        "type-tag": 1,
        "type-none": 0,
        "server": 4,
        "server-none": 0,
        "tag": 1,
        "tag-none": 0,
        "all": 11,
    }


def test_count_affected_counts_present_objects_by_scope(db_engine):
    db = sessionmaker(bind=db_engine)()
    try:
        rows, expected = _seed_affected(db)
        assert count_affected(db, rows) == expected
        assert count_affected(None, []) == {}
    finally:
        db.close()


def test_count_affected_alone_counts_as_in_the_whole_list(db_engine):
    """Without an exception of all servers only the checks in reach are counted
    (R-2135): each exception alone still gets its number."""
    db = sessionmaker(bind=db_engine)()
    try:
        rows, expected = _seed_affected(db)
        for row in rows:
            assert count_affected(db, [row]) == {row.id: expected[row.id]}, row.id
    finally:
        db.close()


def test_count_affected_reads_only_the_checks_in_reach(db_engine):
    statements = []

    def seen(conn, cursor, statement, parameters, context, executemany):
        if "GROUP BY" in statement:
            statements.append(statement)

    db = sessionmaker(bind=db_engine)()
    try:
        rows, _ = _seed_affected(db)
        event.listen(db_engine, "before_cursor_execute", seen)
        try:
            count_affected(db, [r for r in rows if r.id == "server"])
            count_affected(db, [r for r in rows if r.id == "all"])
        finally:
            event.remove(db_engine, "before_cursor_execute", seen)
        assert len(statements) == 2
        assert "monitor_checks.server_id IN" in statements[0]
        assert " IN " not in statements[1]
    finally:
        db.close()


class TestReviewReason:
    OLD = NOW - timedelta(days=90)

    @pytest.mark.parametrize(
        ("row", "state", "affected", "reason"),
        [
            (exc(created_at=NOW), "active", 3, None),
            (exc(created_at=NOW), "active", 0, "no_object"),
            (exc(created_at=NOW, origin="migration"), "resting", 3, "migrated"),
            (exc(created_at=OLD), "active", 3, "permanent_old"),
            (exc(created_at=OLD + timedelta(seconds=1)), "active", 3, None),
            (exc(created_at=OLD, duration_kind="weekly"), "active", 3, None),
            (exc(created_at=None), "active", 3, None),
            # A review settles every reason for 90 days, then counts from itself.
            (exc(created_at=OLD, reviewed_at=NOW - timedelta(days=89)), "active", 0, None),
            (exc(origin="migration", reviewed_at=NOW - timedelta(days=89)), "active", 3, None),
            (exc(created_at=OLD, reviewed_at=OLD), "active", 3, "permanent_old"),
            (exc(origin="migration", reviewed_at=OLD), "active", 3, "permanent_old"),
            (exc(created_at=OLD, origin="migration"), "ended", 0, None),
        ],
        ids=[
            "fresh",
            "no_object",
            "migrated",
            "permanent_old",
            "permanent_young",
            "old_but_timed",
            "no_creation_time",
            "reviewed_no_object",
            "reviewed_migrated",
            "review_old",
            "migrated_review_old",
            "ended",
        ],
    )
    def test_reason(self, row, state, affected, reason):
        assert review_reason(row, state, affected, NOW) == reason

    def test_a_condition_on_a_gone_object_comes_first(self):
        # R-1908: such an exception rests for good; a review settles it like the rest.
        row = exc(created_at=self.OLD, origin="migration")
        assert review_reason(row, "resting", 0, NOW, condition_gone=True) == "condition_gone"
        row.reviewed_at = NOW - timedelta(days=89)
        assert review_reason(row, "resting", 0, NOW, condition_gone=True) is None
        assert review_reason(row, "ended", 0, NOW, condition_gone=True) is None


def test_conditions_gone_names_a_condition_whose_object_or_check_is_gone(db_engine):
    # R-1908: gone is an object marked gone, one never seen, or one of a deleted check;
    # a check that does not run or a value too old rests it only for a while.
    db = sessionmaker(bind=db_engine)()
    try:
        _check(db, "c1")
        _check(db, "off", enabled=False)
        db.flush()
        _object(db, "c1", "here")
        _object(db, "c1", "left", gone_at=NOW)
        _object(db, "off", "k1")
        db.commit()
        rows = [
            exc("present", **when("c1", "here", "status", "ok")),
            exc("gone", **when("c1", "left", "status", "ok")),
            exc("never", **when("c1", "missing", "status", "ok")),
            exc("no_check", **when("deleted", "here", "status", "ok")),
            exc("not_running", **when("off", "k1", "status", "ok")),
            exc("plain"),
        ]
        assert conditions_gone(db, rows) == {"gone", "never", "no_check"}
        assert conditions_gone(db, [exc("plain")]) == set()
    finally:
        db.close()
