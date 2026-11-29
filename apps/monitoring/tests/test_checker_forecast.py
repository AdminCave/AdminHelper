# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Disk-full forecast checker (T28): least-squares fill rate over the
VictoriaMetrics history per mount — deterministic synthetic series drive the
grading (rising -> time-to-full warn/crit, flat -> stable ok, short span ->
unknown), worst mount wins, and the query carries the escaped server_id."""

import httpx
import pytest

from app.checkers import CheckContext, get_checker
from app.checkers.context import DiskRules
from app.checkers.forecast import DiskForecastChecker, _slope_pp_per_hour

H = 3600.0


def series(mount: str, points: list[tuple[float, float]]) -> dict:
    return {
        "metric": {"__name__": "monitor_agent_disk_percent_value", "mount": mount},
        "values": [[t, str(v)] for t, v in points],
    }


def rising(mount: str, start_pct: float, pp_per_hour: float, hours: float = 24) -> dict:
    pts = [(i * H, start_pct + pp_per_hour * i) for i in range(int(hours) + 1)]
    return series(mount, pts)


def patch_query(monkeypatch, results: list[dict]):
    import app.checkers.forecast as forecast_mod

    captured: dict = {}

    def fake_query_range(query: str, start: str, end: str, step: str) -> dict:
        captured.update(query=query, start=start, step=step)
        return {"status": "success", "data": {"result": results}}

    monkeypatch.setattr(forecast_mod.victoria, "query_range", fake_query_range)
    return captured


CFG = {"server_id": "srv-1", "warn_hours": 24, "crit_hours": 8}


def test_registered_as_pull_checker():
    assert isinstance(get_checker("disk_forecast"), DiskForecastChecker)


def test_slope_is_exact_for_linear_series():
    pts = [(i * H, 50.0 + 2.0 * i) for i in range(10)]
    assert _slope_pp_per_hour(pts) == pytest.approx(2.0)


def test_critical_when_full_within_crit_hours(monkeypatch):
    # 90% at 2pp/h -> full in ~5h (< crit 8).
    patch_query(monkeypatch, [rising("/", 42.0, 2.0)])  # ends at 90%
    status, msg, metrics = DiskForecastChecker().run(CFG)
    assert status == "critical"
    assert "full in ~5.0h" in msg
    assert metrics["disk_forecast_min_hours"] == pytest.approx(5.0, abs=0.1)


def test_warning_when_full_within_warn_hours(monkeypatch):
    # 76% at 1pp/h -> full in ~24h (<= warn 24, > crit 8).
    patch_query(monkeypatch, [rising("/", 52.0, 1.0)])  # ends at 76%
    status, _msg, _metrics = DiskForecastChecker().run(CFG)
    assert status == "warning"


def test_flat_series_is_stable_ok(monkeypatch):
    patch_query(monkeypatch, [series("/", [(i * H, 55.0) for i in range(25)])])
    status, msg, metrics = DiskForecastChecker().run(CFG)
    assert status == "ok"
    assert "stable" in msg
    assert "disk_forecast_min_hours" not in metrics
    assert metrics["_details"]["mounts"][0]["hours_left"] is None


def test_shrinking_disk_is_ok(monkeypatch):
    patch_query(monkeypatch, [rising("/", 80.0, -1.0)])
    status, _msg, _metrics = DiskForecastChecker().run(CFG)
    assert status == "ok"


def test_worst_mount_wins(monkeypatch):
    patch_query(
        monkeypatch,
        [rising("/", 52.0, 1.0), rising("/var", 42.0, 2.0)],  # warning + critical
    )
    status, msg, metrics = DiskForecastChecker().run(CFG)
    assert status == "critical"
    assert "/var" in msg
    # min over mounts = the /var forecast.
    assert metrics["disk_forecast_min_hours"] == pytest.approx(5.0, abs=0.1)


def test_short_history_is_unknown(monkeypatch):
    patch_query(monkeypatch, [rising("/", 50.0, 2.0, hours=2)])  # < min 6h span
    status, _msg, _metrics = DiskForecastChecker().run(CFG)
    assert status == "unknown"


def test_no_data_is_unknown(monkeypatch):
    patch_query(monkeypatch, [])
    status, _msg, _metrics = DiskForecastChecker().run(CFG)
    assert status == "unknown"


def test_missing_server_id_is_unknown():
    status, _msg, _metrics = DiskForecastChecker().run({})
    assert status == "unknown"


def test_query_escapes_server_id(monkeypatch):
    captured = patch_query(monkeypatch, [])
    DiskForecastChecker().run({**CFG, "server_id": 'x"}or{y'})
    assert '\\"' in captured["query"]  # quote escaped, matcher not breakable
    assert captured["start"] == "now-24h"
    assert captured["step"] == "10m"


def run_against_store(monkeypatch, handler) -> tuple[str, str, dict | None]:
    """The checker with the real query_range, VictoriaMetrics answered by `handler`."""
    import app.checkers.forecast as forecast_mod

    transport_client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(forecast_mod.victoria, "_client", transport_client)
    try:
        return DiskForecastChecker().run(CFG)
    finally:
        transport_client.close()


def test_unreachable_store_is_unknown_with_its_own_text(monkeypatch):
    # R-0636: query_range's error fallback carries an empty result; before, that read as
    # "No disk history yet".
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    assert run_against_store(monkeypatch, refuse) == (
        "unknown",
        "Metrics store unavailable",
        None,
    )


def test_empty_history_from_a_reachable_store_stays_no_disk_history(monkeypatch):
    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"status": "success", "data": {"resultType": "matrix", "result": []}}
        )

    assert run_against_store(monkeypatch, empty) == ("unknown", "No disk history yet", None)


def rules(**over) -> CheckContext:
    spec = {"ignore_mounts": frozenset(), "min_free_gb": {}, "default_min_free_gb": 20.0}
    spec["free_gb"] = {}
    spec.update(over)
    return CheckContext(disk_rules=DiskRules(**spec))


def test_a_full_disk_is_critical_not_stable(monkeypatch):
    patch_query(monkeypatch, [series("/", [(i * H, 100.0) for i in range(25)])])
    status, msg, metrics = DiskForecastChecker().run(CFG)
    assert status == "critical"
    assert msg == "/ full"
    assert metrics["_details"]["mounts"][0]["hours_left"] == 0
    assert metrics["disk_forecast_min_hours"] == 0


def test_an_ignored_mount_is_not_forecast(monkeypatch):
    patch_query(monkeypatch, [rising("/", 52.0, 1.0), rising("/boot/efi", 42.0, 2.0)])
    status, msg, metrics = DiskForecastChecker().run_with_context(
        CFG, rules(ignore_mounts=frozenset({"/boot/efi"}))
    )
    assert status == "warning"
    assert "/boot/efi" not in msg
    assert [m["mount"] for m in metrics["_details"]["mounts"]] == ["/"]


def test_a_mount_an_ignore_pattern_matches_is_not_forecast(monkeypatch):
    # The patterns of DiskRules (R-1637): an exception's glob and a masked exact path.
    mounts = ("/", "/srv/a", "/mnt/[x]", "/mnt/x")
    patch_query(monkeypatch, [rising(m, 42.0, 2.0) for m in mounts])
    _, _, metrics = DiskForecastChecker().run_with_context(
        CFG, rules(ignore_mounts=frozenset({"/srv/*", "/mnt/[[]x]"}))
    )
    assert sorted(m["mount"] for m in metrics["_details"]["mounts"]) == ["/", "/mnt/x"]


@pytest.mark.parametrize(
    ("free_gb", "expected"),
    [(19.9, "critical"), (20.0, "ok"), (None, "critical")],
)
def test_enough_free_space_raises_no_alarm(monkeypatch, free_gb, expected):
    # Like the resources check: at least min_free_gb free gates the alarm; without
    # free_gb (older agent) the forecast counts as before.
    patch_query(monkeypatch, [rising("/", 42.0, 2.0)])
    free = {} if free_gb is None else {"/": free_gb}
    status, _msg, _metrics = DiskForecastChecker().run_with_context(CFG, rules(free_gb=free))
    assert status == expected


def test_a_mount_with_enough_free_space_shows_no_time_to_full(monkeypatch):
    # The desktop colours a mount by hours_left alone, and the chart follows
    # disk_forecast_min_hours: a mount the gate holds must carry neither.
    patch_query(monkeypatch, [rising("/", 42.0, 2.0), rising("/data", 42.0, 0.5)])
    status, _msg, metrics = DiskForecastChecker().run_with_context(
        CFG, rules(free_gb={"/": 100.0, "/data": 5.0})
    )
    by_mount = {m["mount"]: m for m in metrics["_details"]["mounts"]}
    assert "hours_left" not in by_mount["/"]
    assert by_mount["/"]["note"] == "enough free space"
    assert metrics["disk_forecast_min_hours"] == pytest.approx(
        by_mount["/data"]["hours_left"], abs=0.1
    )
    assert status == "ok"


def test_a_mount_override_sets_its_own_free_space_limit(monkeypatch):
    patch_query(monkeypatch, [rising("/", 42.0, 2.0), rising("/data", 42.0, 2.0)])
    status, msg, _metrics = DiskForecastChecker().run_with_context(
        CFG,
        rules(min_free_gb={"/data": 500.0}, free_gb={"/": 100.0, "/data": 100.0}),
    )
    assert status == "critical"
    assert "/data" in msg and "/ " not in msg.replace("/data", "")


def test_a_zero_limit_turns_the_gate_off(monkeypatch):
    patch_query(monkeypatch, [rising("/", 42.0, 2.0)])
    status, _msg, _metrics = DiskForecastChecker().run_with_context(
        CFG, rules(default_min_free_gb=0.0, free_gb={"/": 100.0})
    )
    assert status == "critical"


def test_a_full_disk_stays_critical_whatever_the_free_space_limit(monkeypatch):
    patch_query(monkeypatch, [series("/", [(i * H, 100.0) for i in range(25)])])
    status, _msg, _metrics = DiskForecastChecker().run_with_context(
        CFG, rules(default_min_free_gb=0.0, free_gb={"/": 0.0})
    )
    assert status == "critical"
