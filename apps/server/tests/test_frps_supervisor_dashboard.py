# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The proxy lists the frps supervisor fetches from the dashboard of frps into its state."""

import base64
import shutil
import signal

import pytest

from . import frps_box as _box
from .frps_box import (
    DASHBOARD_PASSWORD,
    DASHBOARD_USER,
    INPUT_MAX,
    PROXY_TYPES,
    WAIT,
    Box,
    _answer,
    _dashboard_toml,
    _mode,
    _polling,
    _proxy_files,
    _wait_gone,
    _with_dashboard,
    _without_plugin_checks,
)

box = _box.box
dashboard = _box.dashboard
pems = _box.pems


def _state(box: Box, *, in_flight: bool = False) -> list[str]:
    """The files in the state directory; with in_flight, but for the temp files of requests
    under way, which a poll swaps in or removes once they are done."""
    names = sorted(p.name for p in box.state.iterdir())
    return [n for n in names if not (in_flight and n.startswith(".proxy-"))]


ALL_LISTS = sorted(["status.json", *(f"proxy-{t}.json" for t in PROXY_TYPES)])


def test_while_frps_runs_every_poll_puts_the_answers_of_its_dashboard_into_the_state(
    box, dashboard
):
    # As frps gave it, unparsed: this one is no JSON at all.
    dashboard.answers["udp"] = (200, b"no json \xff\n", True)

    _with_dashboard(box, dashboard)

    assert _proxy_files(box) == {t: dashboard.answers[t][1] for t in PROXY_TYPES}
    assert _state(box, in_flight=True) == ALL_LISTS
    assert {_mode(box.state / f"proxy-{t}.json") for t in PROXY_TYPES} == {0o644}
    credentials = base64.b64encode(f"{DASHBOARD_USER}:{DASHBOARD_PASSWORD}".encode()).decode()
    assert {path for path, _ in dashboard.requests} == {f"/api/proxy/{t}" for t in PROXY_TYPES}
    assert {auth for _, auth in dashboard.requests} == {f"Basic {credentials}"}

    # Every poll writes them anew, and a new answer shows.
    mtimes = {t: (box.state / f"proxy-{t}.json").stat().st_mtime_ns for t in PROXY_TYPES}
    dashboard.answers["stcp"] = (200, _answer("another"), True)
    box.wait_polls(2)
    box.wait_until(
        lambda: _proxy_files(box).get("stcp") == _answer("another"), "the new answer", 3 * WAIT
    )
    for proxy_type in PROXY_TYPES:
        assert (box.state / f"proxy-{proxy_type}.json").stat().st_mtime_ns > mtimes[proxy_type]
    assert _state(box, in_flight=True) == ALL_LISTS


def test_a_dashboard_that_never_answers_is_named_in_the_failure_of_the_wait(box, dashboard):
    dashboard.hang = True

    with pytest.raises(AssertionError) as caught:
        # This test checks the expiry of the wait itself, so it may use a short one: the first poll
        # reaches the dashboard about a second after the start and the read timeout is one second.
        _with_dashboard(box, dashboard, timeout=10, FRPS_READ_SECONDS="1")

    message = str(caught.value)
    assert "not the proxy lists within" in message
    assert "dashboard requests seen: ['/api/proxy/" in message
    assert "lists present: []" in message


def test_the_checks_of_the_plugin_are_told_from_the_dashboard_even_on_a_moved_port(box):
    # The plugin of the supervisor moves one port up when the dashboard holds its number.
    moved = box.policy_port + 1
    record = "\n".join(
        [
            f"-sS --output /dev/null http://127.0.0.1:{moved}/healthz",
            f"-sS --output /dev/null http://127.0.0.1:{box.policy_port}/healthz",
            "-sS -u admin:x http://127.0.0.1:7500/api/proxy/stcp",
        ]
    )
    assert _without_plugin_checks(box, record) == [
        "-sS -u admin:x http://127.0.0.1:7500/api/proxy/stcp"
    ]


# Stands in for curl: records the arguments of each call, one line a call, then becomes the
# real curl, stdin and all. curl blanks the value of -u in its argv once it runs; the record is
# taken before that.
CURL = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_DIR/curl"
exec {real} "$@"
"""


def test_no_process_carries_the_password_of_the_dashboard_on_its_command_line(box, dashboard):
    real = shutil.which("curl")
    assert real, "curl"
    (box.root / "bin" / "curl").write_text(CURL.format(real=real))
    (box.root / "bin" / "curl").chmod(0o755)

    _with_dashboard(box, dashboard)
    box.wait_until(lambda: len(dashboard.requests) >= 3 * len(PROXY_TYPES), "three polls", 3 * WAIT)

    # Neither as it is nor as an Authorization header would carry it.
    credentials = base64.b64encode(f"{DASHBOARD_USER}:{DASHBOARD_PASSWORD}".encode()).decode()
    calls = _without_plugin_checks(box, (box.stub / "curl").read_text(encoding="utf-8"))
    assert len(calls) >= len(PROXY_TYPES)
    assert all(f"127.0.0.1:{dashboard.port}/api/proxy/" in call for call in calls), calls
    assert [c for c in calls if DASHBOARD_PASSWORD in c or credentials in c] == []
    # The credentials reached the dashboard all the same.
    assert {auth for _, auth in dashboard.requests} == {f"Basic {credentials}"}
    # Nor any other process while a request was open; looked for while curl waited for the
    # answer, and found curl then.
    assert dashboard.clients >= len(dashboard.requests) > 0
    assert dashboard.leaks == []


def test_without_webserver_port_no_proxy_list_is_left_not_even_one_of_an_earlier_run(box):
    box.state.mkdir()
    for proxy_type in PROXY_TYPES:
        (box.state / f"proxy-{proxy_type}.json").write_bytes(_answer(proxy_type))
    (box.state / ".proxy-tcp.json.tmp").write_bytes(b"cut short")

    _polling(box)
    assert _state(box) == ["status.json"]
    box.wait_polls(2)

    assert box.read().state == "running"
    assert _state(box) == ["status.json"]


def test_without_frps_its_dashboard_is_not_asked(box, dashboard):
    box.write_input(_dashboard_toml(box, dashboard), pems={"frps.crt": box.pems["expired.crt"]})
    box.env["FRPS_POLL_SECONDS"] = "1"

    box.run(frps=False)
    box.wait_polls(2)

    assert (box.read().state, box.read().reason) == ("waiting", "cert_expired")
    assert dashboard.requests == []
    assert _state(box) == ["status.json"]


def test_once_frps_stops_its_proxy_lists_go(box, dashboard):
    _with_dashboard(box, dashboard)

    box.config.unlink()
    box.wait_state("stopped")
    box.wait_until(lambda: not _proxy_files(box), "no proxy list")
    asked = len(dashboard.requests)
    box.wait_polls(2)

    assert len(dashboard.requests) == asked
    assert _state(box) == ["status.json"]


# An answer for stcp, and whether it is kept; without a length, the end of the connection
# ends the answer, so curl learns the size only as it reads it.
ANSWERS = {
    "1 MiB": ((200, b"x" * INPUT_MAX, True), True),
    "1 MiB without a length": ((200, b"x" * INPUT_MAX, False), True),
    "a byte more": ((200, b"x" * (INPUT_MAX + 1), True), False),
    "a byte more without a length": ((200, b"x" * (INPUT_MAX + 1), False), False),
    "HTTP 401": ((401, _answer("stcp"), True), False),
}


@pytest.mark.parametrize("case", list(ANSWERS))
def test_an_answer_over_1_mib_or_a_failed_request_leaves_no_file_of_its_type(box, dashboard, case):
    answer, kept = ANSWERS[case]
    _with_dashboard(box, dashboard)

    dashboard.answers["stcp"] = answer
    if kept:
        box.wait_until(lambda: _proxy_files(box).get("stcp") == answer[1], "the answer")
    else:
        box.wait_until(lambda: "stcp" not in _proxy_files(box), "no stcp list")
    box.wait_polls(2)

    files = _proxy_files(box)
    assert files.pop("stcp", None) == (answer[1] if kept else None)
    assert files == {t: _answer(t) for t in PROXY_TYPES if t != "stcp"}
    lists = ALL_LISTS if kept else [f for f in ALL_LISTS if "stcp" not in f]
    assert _state(box, in_flight=True) == lists


def test_a_dashboard_that_does_not_answer_leaves_no_file_and_the_polls_go_on(box, dashboard):
    _with_dashboard(box, dashboard, FRPS_READ_SECONDS="1")

    dashboard.hang = True
    box.wait_until(lambda: not _proxy_files(box), "no proxy list")
    # A poll a second, each held up for FRPS_READ_SECONDS at the most by its requests.
    held = dashboard.held
    box.wait_polls(3)

    assert dashboard.held >= held + len(PROXY_TYPES)
    assert box.read().state == "running"
    assert _state(box, in_flight=True) == ["status.json"]


def test_term_cuts_short_a_request_the_dashboard_does_not_answer(box, dashboard):
    # Requests far longer than frps gets to stop: only cut short do they let TERM end the
    # supervisor in time.
    _with_dashboard(box, dashboard, FRPS_READ_SECONDS="60", FRPS_STOP_SECONDS="5")
    dashboard.hang = True
    box.wait_until(lambda: dashboard.held >= len(PROXY_TYPES), "the requests of a poll held")

    box.supervisor.send_signal(signal.SIGTERM)

    # Checks the deadline itself: TERM ends the supervisor within FRPS_STOP_SECONDS, not at the
    # 60 s the requests would hold it.
    assert box.supervisor.wait(timeout=5) == 0
    _wait_gone(box.supervisor.pid)
    assert _state(box) == ["status.json"]
