# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The users of the frps supervisor: su-exec, processes left behind and the checks of its settings."""

import base64
import os
import pwd
import shutil
import signal
import subprocess

import pytest

from . import frps_box as _box
from .frps_box import (
    DASHBOARD_PASSWORD,
    DASHBOARD_USER,
    PROXY_TYPES,
    SCRIPT,
    STARTED,
    SU_EXEC,
    WAIT,
    Box,
    _answer,
    _as_user,
    _events,
    _fetch_user,
    _frps_user,
    _polling,
    _proxy_files,
    _verify_then_run,
    _wait_gone,
    _with_dashboard,
    _without_plugin_checks,
)

box = _box.box
dashboard = _box.dashboard
pems = _box.pems


def _process(box: Box, pid: int, uid: int, state: str = "S (sleeping)"):
    """A process as box.proc shows it to the supervisor, without one behind it."""
    (box.proc / str(pid)).mkdir()
    (box.proc / str(pid) / "status").write_text(
        f"Name:\tsleep\nUmask:\t0022\nState:\t{state}\nTgid:\t{pid}\nPid:\t{pid}\n"
        f"PPid:\t1\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nGid:\t{uid}\t{uid}\t{uid}\t{uid}\n"
    )


# No process ever has it (PID_MAX_LIMIT is 4194304): a KILL to it reaches nothing.
NO_PID = 99999999


def test_frps_runs_as_its_user_through_su_exec_and_verify_does_not(box):
    _as_user(box)
    user = box.env["FRPS_USER"]

    _polling(box)
    box.wait_until(box.pids, "frps up")
    os.kill(box.pids()[0], signal.SIGKILL)
    box.wait_until(lambda: len(box.pids()) == 2, "frps up again")
    # frps runs as the process su-exec became: TERM reaches it, nothing stays behind.
    box.supervisor.send_signal(signal.SIGTERM)
    assert box.supervisor.wait(timeout=WAIT) == 0
    _wait_gone(box.supervisor.pid)

    assert box.calls() == [*_verify_then_run(box), f"-c {box.current}/frps.toml"]
    # su-exec runs frps alone; no KILL is sent as the user of frps.
    run = f"{user} frps -c {box.current}/frps.toml"
    assert (box.stub / "su-exec").read_text().splitlines() == [run, run]


# Stands in for curl: records the user su-exec ran it as (none without su-exec), then becomes
# the real curl, stdin and all.
CURL_AS = """#!/bin/sh
printf '%s\\n' "${{SU_EXEC_USER:-none}}" >> "$STUB_DIR/curl"
exec {real} "$@"
"""


def test_every_request_to_the_dashboard_runs_as_its_user_through_su_exec(box, dashboard):
    su_exec = box.root / "bin" / "su-exec"
    su_exec.write_text(SU_EXEC)
    su_exec.chmod(0o755)
    real = shutil.which("curl")
    assert real, "curl"
    (box.root / "bin" / "curl").write_text(CURL_AS.format(real=real))
    (box.root / "bin" / "curl").chmod(0o755)
    user = pwd.getpwuid(os.getuid()).pw_name
    box.env["FRPS_FETCH_USER"] = user

    _with_dashboard(box, dashboard)
    box.wait_until(lambda: len(dashboard.requests) >= 2 * len(PROXY_TYPES), "two polls", 3 * WAIT)

    # The four lists arrive as without su-exec, the credentials on stdin.
    assert _proxy_files(box) == {t: _answer(t) for t in PROXY_TYPES}
    credentials = base64.b64encode(f"{DASHBOARD_USER}:{DASHBOARD_PASSWORD}".encode()).decode()
    assert {auth for _, auth in dashboard.requests} == {f"Basic {credentials}"}
    # Each request through su-exec as the user, none around it, and no call with the password.
    record = (box.stub / "su-exec").read_text(encoding="utf-8")
    calls = _without_plugin_checks(box, record)
    # The checks of the plugin, too, are made as the user.
    checks = [line for line in record.splitlines() if line not in calls]
    assert checks and all(c.startswith(f"{user} curl -q --silent ") for c in checks), checks
    url = f" http://127.0.0.1:{dashboard.port}/api/proxy/"
    assert calls and all(c.startswith(f"{user} curl -q --config - ") for c in calls), calls
    assert all(url in c for c in calls), calls
    assert {c.rsplit(url, 1)[1] for c in calls} == set(PROXY_TYPES), calls
    assert [c for c in calls if DASHBOARD_PASSWORD in c or credentials in c] == []
    assert set((box.stub / "curl").read_text().split()) == {user}


def test_processes_of_the_frps_user_are_killed_before_frps_starts_and_after_it_ended(box):
    _as_user(box)
    uid = os.getuid()
    left = subprocess.Popen(["sleep", "600"], start_new_session=True)
    box.procs.append(left)
    (box.proc / str(left.pid)).symlink_to(f"/proc/{left.pid}")
    # Never counted: PID 1, a zombie, a process of another user.
    _process(box, 1, uid)
    _process(box, NO_PID - 1, uid, state="Z (zombie)")
    _process(box, NO_PID, uid + 1)

    _polling(box)

    assert left.wait(timeout=WAIT) == -signal.SIGKILL
    assert (box.read().state, box.read().reason) == ("running", "none")

    # The supervisor itself is never hit: after frps ended, it goes on to start it again.
    another = subprocess.Popen(["sleep", "600"], start_new_session=True)
    box.procs.append(another)
    for pid in (box.supervisor.pid, another.pid):
        (box.proc / str(pid)).symlink_to(f"/proc/{pid}")
    box.wait_until(box.pids, "frps up")
    os.kill(box.pids()[0], signal.SIGKILL)

    assert another.wait(timeout=WAIT) == -signal.SIGKILL
    box.wait_until(lambda: len(box.pids()) == 2, "frps up again")
    assert box.supervisor.poll() is None
    assert _events(box.read()) == [STARTED]


def test_a_process_of_the_frps_user_that_does_not_go_away_keeps_frps_from_starting(box):
    _as_user(box)
    box.env["FRPS_KILL_SECONDS"] = "1"
    _process(box, NO_PID, os.getuid())
    box.write_input()

    doc = box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason) == ("waiting", "processes_left")
    assert _events(status) == [(1, "start_refused", "processes_left", False)]
    assert box.calls() == [f"verify -c {box.active}/next/frps.toml"]
    assert list(box.active.iterdir()) == []
    assert doc["appliedHash"] is None
    assert "processes of" in box._log()

    # Gone: the next input starts frps.
    (box.proc / str(NO_PID) / "status").unlink()
    (box.proc / str(NO_PID)).rmdir()
    box.stop()
    box.run(frps=True)
    assert (box.read().state, box.read().reason) == ("running", "none")


def test_a_process_of_the_frps_user_left_shows_over_an_invalid_input_and_its_last_valid_copy(box):
    _as_user(box)
    box.write_input()
    box.run(frps=True)
    box.stop()
    box.env["FRPS_KILL_SECONDS"] = "1"
    _process(box, NO_PID, os.getuid())
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})

    box.run(frps=False)

    # The status says why frps does not run from the last valid copy, the log what the input
    # breaks.
    status = box.read()
    assert (status.state, status.reason) == ("waiting", "processes_left")
    assert _events(status) == [(1, "start_refused", "processes_left", False)]
    assert not box.frps_runs()
    assert list(box.active.iterdir()) == []
    assert "configuration rejected: cert_expired" in box._log()


def test_a_process_of_the_frps_user_left_after_frps_ended_keeps_it_from_starting_again(box):
    _as_user(box)
    box.env["FRPS_KILL_SECONDS"] = "1"
    _polling(box)
    box.wait_until(box.pids, "frps up")
    _process(box, NO_PID, os.getuid())

    os.kill(box.pids()[0], signal.SIGKILL)

    status = box.wait_state("waiting", timeout=2 * WAIT)
    assert status.reason == "processes_left"
    assert _events(status) == [STARTED, (2, "start_refused", "processes_left", False)]
    box.wait_polls(2)
    assert box.runs() == 1
    assert list(box.active.iterdir()) == []


@pytest.mark.parametrize(
    ("knob", "value"),
    [
        ("FRPS_POLL_SECONDS", "0"),
        ("FRPS_POLL_SECONDS", "0.5"),
        ("FRPS_BACKOFF_MAX", "x"),
        ("FRPS_STOP_SECONDS", "-1"),
        ("FRPS_CRASH_WINDOW", "08"),
        ("FRPS_READ_SECONDS", "0"),
        ("FRPS_UNSTABLE_SECONDS", "30s"),
        ("FRPS_KILL_SECONDS", "0"),
    ],
)
def test_a_time_that_is_no_whole_number_of_seconds_stops_the_supervisor(box, knob, value):
    box.write_input()
    box.env[knob] = value

    result = box.once()

    assert result.returncode == 1 and knob in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


@pytest.mark.parametrize("value", ["0", "-1", "7000x", "65536"])
def test_a_published_bind_port_that_is_no_port_stops_the_supervisor(box, value):
    box.write_input()
    box.env["FRP_BIND_PORT"] = value

    result = box.once()

    assert result.returncode == 1 and "FRP_BIND_PORT" in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


@pytest.mark.parametrize("user", ["root", "no-such-user-for-frps"])
def test_a_frps_user_that_is_root_or_no_user_stops_the_supervisor(box, user):
    box.write_input()
    box.env["FRPS_USER"] = user

    result = box.once()

    assert result.returncode == 1 and "FRPS_USER" in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


@pytest.mark.parametrize("user", ["root", "no-such-user-for-the-dashboard", "the user of frps"])
def test_a_fetch_user_that_is_root_no_user_or_the_user_of_frps_stops_the_supervisor(box, user):
    box.write_input()
    if user == "the user of frps":
        _as_user(box)
        user = box.env["FRPS_USER"]
    box.env["FRPS_FETCH_USER"] = user

    result = box.once()

    assert result.returncode == 1 and "FRPS_FETCH_USER" in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


# Stands in for id: knows one user more, fetch-test, with the UID and the groups the test gives
# it (none: id -G fails), and leaves every other question to the real id.
ID = """#!/bin/sh
case "$*" in
"-u fetch-test") echo {uid} ;;
"-G fetch-test") [ -n "{groups}" ] && echo "{groups}" ;;
*) exec {real} "$@" ;;
esac
"""


def _fetch_user_in(box: Box, groups: str):
    """frps as the test's own user (_as_user), the requests as fetch-test, a user of another UID
    in groups (as id -G prints them, the primary one first)."""
    _as_user(box)
    real = shutil.which("id")
    assert real, "id"
    stub = box.root / "bin" / "id"
    stub.write_text(ID.format(uid=os.getuid() + 1, groups=groups, real=real))
    stub.chmod(0o755)
    box.env["FRPS_FETCH_USER"] = "fetch-test"


@pytest.mark.parametrize(
    ("groups", "error"),
    [
        ("{gid}", "must not be in the group of FRPS_USER"),
        ("{other} {gid}", "must not be in the group of FRPS_USER"),
        ("", "fetch-test has no group"),
    ],
    ids=["primary group", "supplementary group", "no group"],
)
def test_a_fetch_user_in_the_group_of_the_frps_user_or_in_none_stops_the_supervisor(
    box, groups, error
):
    gid = pwd.getpwuid(os.getuid()).pw_gid
    _fetch_user_in(box, groups.format(gid=gid, other=gid + 1))
    box.write_input()

    result = box.once()

    assert result.returncode == 1, result.stderr
    assert f"FRPS_FETCH_USER {error}" in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


def test_a_fetch_user_outside_the_group_of_the_frps_user_passes_the_start_check(box):
    gid = pwd.getpwuid(os.getuid()).pw_gid
    # Groups whose numbers hold that of the group of frps, none of them that group.
    _fetch_user_in(box, f"{gid}0 1{gid} {gid + 1}")
    box.write_input()

    box.run(frps=True)

    assert (box.read().state, box.read().reason) == ("running", "none")


def test_the_supervisor_runs_frps_as_the_user_the_image_creates_for_it():
    name, uid = _frps_user()
    assert uid != 0
    assert f'FRPS_USER="${{FRPS_USER-{name}}}"' in SCRIPT.read_text()


def test_the_supervisor_asks_the_dashboard_as_a_user_of_its_own_the_image_creates():
    # _fetch_user finds it in a group of its own, too.
    _, uid = _fetch_user()
    assert uid not in (0, _frps_user()[1])
