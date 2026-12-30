# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The loop of the frps supervisor: changes of the input, restarts, signals and `health`."""

import contextlib
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from app.modules.frp.supervisor_status import SupervisorStatus

from . import frps_box as _box
from .frps_box import (
    COPY_CHANGES,
    HEX64,
    NEW_TOKEN,
    PEMS,
    STARTED,
    TABLE,
    TOKEN,
    WAIT,
    Box,
    _alive,
    _events,
    _polling,
    _skip_as_root,
    _toml,
    _verify_then_run,
    _wait_gone,
)

box = _box.box
pems = _box.pems

# The log line of a poll that sees an input it has not taken over yet.
CHANGED = "input changed"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_valid_input_that_shows_up_later_starts_frps(box):
    _polling(box, valid=False)
    assert (box.read().state, box.read().reason) == ("waiting", "config_missing")
    assert box.health() == 0

    box.write_input()

    status = box.wait_state("running")
    assert _events(status) == [STARTED]
    assert box.calls() == _verify_then_run(box)
    assert box.health() == 0


def test_an_input_written_again_unchanged_restarts_nothing(box):
    first = _polling(box)

    box.write_input()
    box.wait_polls(3)

    assert box.calls() == _verify_then_run(box)
    assert _events(box.read()) == [STARTED]
    assert box.doc()["appliedHash"] == first["appliedHash"]
    assert box.pids() and _alive(box.pids()[0])


CHANGES = {
    "new token": (lambda box: box.write_input(_toml(box.pki, auth_token=NEW_TOKEN)), True),
    "other port limit": (
        lambda box: box.write_input(_toml(box.pki, max_ports_per_client=8)),
        False,
    ),
    "renewed certificate": (
        lambda box: box.write_input(pems={"frps.crt": box.pems["renewed.crt"]}),
        False,
    ),
}


@pytest.mark.parametrize("case", list(CHANGES))
def test_a_valid_change_restarts_frps_once_from_the_new_copy(box, case):
    change, token_changed = CHANGES[case]
    first = _polling(box)

    change(box)
    box.wait_events(2)
    box.wait_polls(2)

    status = box.read()
    assert (status.state, status.reason) == ("running", "none")
    assert _events(status) == [STARTED, (2, "applied", "none", token_changed)]
    assert box.calls() == _verify_then_run(box) * 2
    old, new = box.pids()
    assert not _alive(old) and _alive(new)
    doc = box.doc()
    assert HEX64.fullmatch(doc["appliedHash"]) and doc["appliedHash"] != first["appliedHash"]
    expected = box.copy_of(box.config.read_text())
    assert (box.current / "frps.toml").read_text() == expected
    for name in PEMS:
        assert (box.current / name).read_bytes() == (box.pki / name).read_bytes()
    assert [p.name for p in box.active.iterdir()] == ["current"]
    # The token goes nowhere but into the copy for frps: not into the log, the status or an
    # argument of frps.
    seen = box._log() + box.status_file.read_text() + "\n".join(box.calls())
    assert TOKEN not in seen and NEW_TOKEN not in seen


def test_a_half_written_input_is_taken_over_only_once_it_stays_the_same(box):
    # Two seconds between polls: the time the test has to finish the file once the supervisor
    # saw the first half.
    _polling(box, FRPS_POLL_SECONDS="2")
    full = _toml(box.pki, auth_token=NEW_TOKEN)
    changes = box._log().count(CHANGED)

    box.config.write_text(full[: full.index(TABLE)])
    box.wait_until(lambda: box._log().count(CHANGED) > changes, "the first half seen")
    # Well inside the two seconds: a supervisor that took the first half over at once has
    # copied it by now.
    time.sleep(0.5)
    box.config.write_text(full)

    status = box.wait_events(2, timeout=3 * WAIT)
    assert _events(status) == [STARTED, (2, "applied", "none", True)]
    assert box.calls() == _verify_then_run(box) * 2


def test_an_invalid_change_is_rejected_once_and_frps_runs_on(box):
    first = _polling(box)

    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})
    box.wait_state("degraded")
    rejected = box.doc()["rejectedHash"]
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})
    box.wait_polls(3)

    status = box.read()
    assert status.reason == "cert_expired"
    assert _events(status) == [STARTED, (2, "rejected", "cert_expired", False)]
    assert HEX64.fullmatch(rejected) and box.doc()["rejectedHash"] == rejected
    assert box.doc()["appliedHash"] == first["appliedHash"]
    assert box.health() == 1

    box.write_input(_toml(box.pki, auth_token="k" * 15))
    box.wait_events(3)
    status = box.read()
    assert (status.state, status.reason) == ("degraded", "token_invalid")
    assert _events(status)[2:] == [(3, "rejected", "token_invalid", False)]

    # Back to the input frps runs from: nothing to restart.
    box.write_input()
    box.wait_state("running", 3 * WAIT)
    box.wait_polls(2)

    assert len(box.read().events) == 3
    assert box.runs() == 1
    assert len(box.pids()) == 1 and _alive(box.pids()[0])
    assert (box.doc()["appliedHash"], box.doc()["rejectedHash"]) == (first["appliedHash"], None)
    assert box.health() == 0


def test_an_input_that_turns_unreadable_is_rejected_and_logged_once(box):
    _skip_as_root()
    _polling(box)
    lines = len(box._log().splitlines())

    box.config.chmod(0)
    box.wait_state("degraded", 3 * WAIT)
    box.wait_polls(3)

    status = box.read()
    assert status.reason == "input_unreadable"
    assert _events(status) == [STARTED, (2, "rejected", "input_unreadable", False)]
    assert box._log().splitlines()[lines:] == [
        "[frps-supervisor] input changed, taking it over once it stays the same",
        "[frps-supervisor] configuration rejected: input_unreadable",
        "[frps-supervisor] state degraded (input_unreadable)",
    ]
    assert box.runs() == 1 and _alive(box.pids()[0])

    # Readable again, the input frps runs from: nothing to restart.
    box.config.chmod(0o600)
    status = box.wait_state("running", 3 * WAIT)
    assert (status.reason, len(status.events)) == ("none", 2)
    assert box.runs() == 1


def _replace(path: Path, text: str):
    """Writes path in one go, so that every poll sees a whole file."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


@contextlib.contextmanager
def _changing(box: Box):
    """Rewrites frps.toml faster than the polls, so that each of them sees another input."""
    stop = threading.Event()

    def change():
        for limit in itertools.count(1):
            if stop.is_set():
                return
            _replace(box.config, _toml(box.pki, max_ports_per_client=limit))
            time.sleep(0.3)

    changer = threading.Thread(target=change)
    changer.start()
    try:
        yield
    finally:
        stop.set()
        changer.join()


def _unstable(box: Box) -> SupervisorStatus:
    """The status once the input counts as unstable and two more polls saw it change."""
    box.wait_until(lambda: box.read().reason == "input_unstable", "unstable", 2 * WAIT)
    box.wait_polls(2)
    return box.read()


@pytest.mark.parametrize("running", [True, False], ids=["frps running", "no copy"])
def test_an_input_that_keeps_changing_is_unstable_until_it_stays_the_same(box, running):
    if not running:
        for name in PEMS:
            (box.pki / name).write_bytes(box.pems[name])
    _polling(box, valid=running, FRPS_UNSTABLE_SECONDS="3")
    events, calls = _events(box.read()), box.calls()
    changes = box._log().count(CHANGED)
    unstable = (len(events) + 1, "rejected", "input_unstable", False)

    with _changing(box):
        status = _unstable(box)
        assert status.state == ("degraded" if running else "waiting")
        # One event for the series, nothing taken over, one log line for the change.
        assert (_events(status), box.calls()) == ([*events, unstable], calls)
        assert box._log().count(CHANGED) == changes + 1
        assert box.health() == (1 if running else 0)

    _replace(box.config, _toml(box.pki, auth_token=NEW_TOKEN))
    status = box.wait_events(len(events) + 2)

    assert (status.state, status.reason) == ("running", "none")
    taken = ("applied", "none", True) if running else ("started", "none", False)
    assert _events(status)[len(events) + 1 :] == [(len(events) + 2, *taken)]
    assert 'auth.token = "' + NEW_TOKEN + '"' in (box.current / "frps.toml").read_text()

    # Once the input stayed the same, the next series is one event again.
    with _changing(box):
        status = _unstable(box)
        assert status.state == "degraded"
        assert _events(status)[len(events) + 2 :] == [
            (len(events) + 3, "rejected", "input_unstable", False)
        ]


@pytest.mark.parametrize("removal", ["deleted", "emptied"])
def test_a_removed_input_stops_frps_and_a_new_one_starts_it_again(box, removal):
    _polling(box)

    if removal == "deleted":
        box.config.unlink()
    else:
        box.config.write_text("")
    status = box.wait_state("stopped")

    assert status.reason == "config_missing"
    assert _events(status) == [STARTED, (2, "stopped", "config_missing", False)]
    (pid,) = box.pids()
    assert not _alive(pid)
    assert list(box.active.iterdir()) == []
    assert box.doc()["appliedHash"] is None
    assert box.health() == 0

    box.write_input()
    status = box.wait_state("running")

    assert _events(status)[2:] == [(3, "started", "none", False)]
    assert _alive(box.pids()[-1])


def _delays(log: str) -> list[int]:
    return [int(d) for d in re.findall(r"restarting it in (\d+)s", log)]


def test_frps_that_keeps_exiting_is_restarted_ever_later_until_it_is_a_crash_loop(box):
    (box.stub / "crashes").write_text("99")
    box.env["FRPS_BACKOFF_MAX"] = "4"

    _polling(box)
    status = box.wait_state("crashloop", timeout=3 * WAIT)

    # 2, 4, then capped at 4: the third exit within the window makes the crash loop.
    log = box._log()
    assert _delays(log[: log.index("state crashloop")]) == [2, 4, 4]
    assert (status.reason, _events(status)) == ("none", [STARTED, (2, "crashed", "none", False)])
    assert box.pids() == []
    assert box.health() == 1


def test_a_crash_loop_ends_once_frps_stays_up_for_the_window(box):
    # Four exits, the fourth within the crash loop; the fifth run stays up.
    (box.stub / "crashes").write_text("4")
    box.env.update(FRPS_BACKOFF_MAX="1", FRPS_CRASH_WINDOW="10")

    _polling(box)
    box.wait_state("crashloop", timeout=2 * WAIT)
    status = box.wait_state("running", timeout=4 * WAIT)

    assert _events(status) == [STARTED, (2, "crashed", "none", False)]
    assert _delays(box._log()) == [1, 1, 1, 1]
    assert box.runs() == 5
    assert _alive(box.pids()[-1])
    assert box.health() == 0


COPY_CHANGED = ("copy_changed", "none", False)


@pytest.mark.parametrize("case", list(COPY_CHANGES))
def test_frps_that_exits_starts_again_from_the_input_never_from_a_changed_copy(box, case):
    _polling(box)
    box.wait_until(box.pids, "frps up")
    COPY_CHANGES[case](box)
    changed = _sha256((box.current / "frps.toml").read_text())

    os.kill(box.pids()[0], signal.SIGKILL)

    # The copy is no longer the one taken over: it goes before the restart, with an event,
    # and the input is taken over anew.
    status = box.wait_events(3)
    assert (status.state, status.reason) == ("running", "none")
    assert _events(status) == [STARTED, (2, *COPY_CHANGED), (3, "started", "none", False)]
    box.wait_until(lambda: len(box.pids()) == 2, "frps up again")
    assert box.calls() == _verify_then_run(box) * 2
    expected = box.copy_of(box.config.read_text())
    assert (box.current / "frps.toml").read_text() == expected
    for name in PEMS:
        assert (box.current / name).read_bytes() == box.pems[name]
    assert box.ran() == [_sha256(expected)] * 2
    if case != "ca.crt of another CA":
        assert changed not in box.ran()
    assert _alive(box.pids()[-1])


def test_frps_that_exits_stays_down_with_a_changed_copy_and_an_invalid_input(box):
    _polling(box)
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})
    box.wait_state("degraded")
    # A change the check of frps.toml lets pass.
    COPY_CHANGES["another token"](box)
    changed = _sha256((box.current / "frps.toml").read_text())

    os.kill(box.pids()[0], signal.SIGKILL)

    # The copy goes, with an event; then as for an invalid input without a valid copy.
    status = box.wait_state("waiting")
    assert (status.reason, _events(status)) == (
        "cert_expired",
        [STARTED, (2, "rejected", "cert_expired", False), (3, *COPY_CHANGED)],
    )
    box.wait_polls(3)
    assert box.runs() == 1 and changed not in box.ran()
    assert list(box.active.iterdir()) == []
    assert box.health() == 0


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["TERM", "INT"])
@pytest.mark.parametrize("valid", [True, False], ids=["frps running", "waiting"])
def test_a_signal_stops_frps_and_leaves_no_process_behind(box, sig, valid):
    # The hourly poll of Box: a sleep the supervisor left behind would still be there.
    if valid:
        box.write_input()
    box.run(frps=valid)
    if valid:
        box.wait_until(box.pids, "frps up")

    box.supervisor.send_signal(sig)

    assert box.supervisor.wait(timeout=WAIT) == 0
    _wait_gone(box.supervisor.pid)
    assert box.runs() == (1 if valid else 0)


# Stands in for sleep: takes no TERM, as a child the supervisor has just forked does until it
# has dropped the trap of its shell, records its pid, then becomes the real sleep.
DEAF_SLEEP = """#!/bin/sh
trap '' TERM
echo $$ >> "$STUB_DIR/sleeps"
exec {real} "$@"
"""


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["TERM", "INT"])
def test_a_signal_ends_even_a_child_that_takes_no_term(box, sig):
    real = shutil.which("sleep")
    assert real, "sleep"
    (box.root / "bin" / "sleep").write_text(DEAF_SLEEP.format(real=real))
    (box.root / "bin" / "sleep").chmod(0o755)
    sleeps = box.stub / "sleeps"
    box.run(frps=False)
    # The pause before the hourly poll of Box, the one sleep of a supervisor without input.
    box.wait_until(lambda: sleeps.exists() and sleeps.read_text().strip(), "the pause")
    (pause,) = [int(pid) for pid in sleeps.read_text().split()]
    assert _alive(pause)

    box.supervisor.send_signal(sig)

    assert box.supervisor.wait(timeout=WAIT) == 0
    _wait_gone(box.supervisor.pid)


def _status_with_heartbeat(box: Box, age: int | None) -> None:
    box.state.mkdir(exist_ok=True)
    beat = (
        ""
        if age is None
        else f'"heartbeat":"{(datetime.now(UTC) - timedelta(seconds=age)):%Y-%m-%dT%H:%M:%SZ}",'
    )
    box.status_file.write_text(f'{{"v":1,"boot":"ab",{beat}"state":"running","reason":"none"}}\n')


@pytest.mark.parametrize(("age", "healthy"), [(0, True), (135, True), (170, False), (None, False)])
def test_health_fails_once_the_heartbeat_is_older_than_a_slow_round(box, age, healthy):
    # R-2134: a supervisor that hangs or is gone writes no status; its last one says running.
    # A round that waits out every deadline is no hang (R-2482): 3 x 20 + 3 x 10 + 30 + 20
    # seconds, its three reads being the dashboard, the plugin and the plugin it starts anew.
    box.env |= {
        "FRPS_POLL_SECONDS": "20",
        "FRPS_READ_SECONDS": "10",
        "FRPS_STOP_SECONDS": "30",
        "FRPS_KILL_SECONDS": "20",
    }
    _status_with_heartbeat(box, age)

    assert box.health() == (0 if healthy else 1)


@pytest.mark.parametrize(
    "name", ["FRPS_POLL_SECONDS", "FRPS_READ_SECONDS", "FRPS_STOP_SECONDS", "FRPS_KILL_SECONDS"]
)
def test_health_fails_on_a_deadline_that_is_no_whole_number(box, name):
    _status_with_heartbeat(box, 0)
    assert box.health() == 0
    box.env[name] = "08"
    assert box.health() == 1


def test_a_certificate_that_expires_while_frps_runs_degrades_it(box):
    # R-2134: the copy was checked when it was taken over; its certificate expires later.
    leaf_key = serialization.load_pem_private_key(box.pems["frps.key"], None)
    now = datetime.now(UTC)
    # The first poll has to take it over while it is valid, on a loaded machine too.
    valid_for = 30
    short = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "frps")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test ca")]))
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(seconds=valid_for))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(leaf_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
    )
    box.env["FRPS_POLL_SECONDS"] = "1"
    box.write_input(pems={"frps.crt": short})
    assert box.run(frps=True)["state"] == "running"

    status = box.wait_state("degraded", timeout=WAIT + valid_for)

    assert status.reason == "cert_expired"
    assert box.runs() == 1 and all(_alive(pid) for pid in box.pids())
    assert box.health() == 1

    box.write_input(pems={"frps.crt": box.pems["renewed.crt"]})

    status = box.wait_state("running")
    assert status.reason == "none"
    assert box.runs() == 2


def test_frps_that_ignores_term_is_killed(box):
    (box.stub / "ignore-term").touch()
    box.env["FRPS_STOP_SECONDS"] = "1"
    box.write_input()
    box.run(frps=True)
    box.wait_until(box.pids, "frps up")

    box.supervisor.send_signal(signal.SIGTERM)

    assert box.supervisor.wait(timeout=WAIT) == 0
    _wait_gone(box.supervisor.pid)
    assert "killing it" in box._log()


def _status_doc(state: str) -> str:
    """A status file as the supervisor writes it: compact, one line, its heartbeat now."""
    stamp = "2026-10-16T12:00:00Z"
    doc = {
        "v": 1,
        "boot": "0123456789abcdef",
        "heartbeat": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}",
        "state": state,
        "reason": "none",
        "since": stamp,
        "appliedHash": None,
        "rejectedHash": None,
        "events": [
            {"seq": 1, "event": "started", "at": stamp, "reason": "none", "tokenChanged": False}
        ],
    }
    return json.dumps(doc, separators=(",", ":")) + "\n"


@pytest.mark.parametrize(
    ("state", "healthy"),
    [
        ("waiting", True),
        ("running", True),
        ("stopped", True),
        ("degraded", False),
        ("crashloop", False),
        (None, False),
    ],
)
def test_health_is_good_while_waiting_running_or_stopped(box, state, healthy):
    box.state.mkdir()
    if state:
        box.status_file.write_text(_status_doc(state))
        assert box.read().state == state

    assert (box.health() == 0) is healthy
    assert not box.active.exists()
    assert box.calls() == []
