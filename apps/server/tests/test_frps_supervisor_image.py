# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The frps image, built from apps/frps/Dockerfile and run as compose runs it.

The tests skip when Docker or a pinned base image is not at hand (frps_box.py)."""

import json
import re
import subprocess
import uuid
from pathlib import Path

import pytest

from app.modules.frp.config_generator import generate_frps_toml

from . import frps_box as _box
from .frps_box import (
    ACTIVE_DIR,
    DASHBOARD_PASSWORD,
    DASHBOARD_USER,
    EXTRA,
    FRPS_DIR,
    FULL,
    NEW_TOKEN,
    PEMS,
    PROXY_TYPES,
    STARTED,
    STARTED_SUCCESSFULLY,
    STATE_DIR,
    TOKEN,
    WAIT,
    Container,
    _built_frps_image,
    _cfg,
    _compose_frps,
    _container,
    _events,
    _fetch_user,
    _frps_user,
    _image,
    _security_args,
)

box = _box.box
pems = _box.pems


@pytest.fixture(scope="module")
def frps_image():
    yield from _built_frps_image()


@pytest.mark.parametrize("case", ["generator output", "template", "key not on the list"])
def test_in_the_frps_image_frps_starts_only_from_a_checked_copy(tmp_path, pems, frps_image, case):
    # Verbatim from the generator: the default paths of the supervisor are those of the image.
    extra = {**EXTRA, "sshTunnelGateway.bindPort": 7022} if case == "key not on the list" else EXTRA
    toml = generate_frps_toml(_cfg(**FULL, extra_config=json.dumps(extra)))
    if case == "template":
        toml = toml.replace(f'"{TOKEN}"', '"{{print}}{{print}}{{print}}"')
    accepted = case == "generator output"
    with _container(frps_image, tmp_path, pems, toml) as box:
        box.wait_until(
            lambda: (
                box.read().state != "missing"
                and (STARTED_SUCCESSFULLY in box.logs() or not accepted)
            ),
            "started",
        )
        logs = box.logs()
        status = box.read()
        if accepted:
            assert (status.state, status.reason) == ("running", "none"), logs
            assert f"frps uses config file: {ACTIVE_DIR}/current/frps.toml" in logs
        else:
            assert (status.state, status.reason) == ("waiting", "verify_failed"), logs
            assert "frps started" not in logs
            assert box.exec("ls", "-A", ACTIVE_DIR).stdout == ""


# Stands in for frps: verify goes to frps as it is; a run first notes what it may do with the
# identity the supervisor gives frps, then becomes frps.
PROBE = r"""#!/bin/sh
if [ "$1" = verify ]; then exec frps "$@"; fi
try() {
    if sh -c "$2" >/dev/null 2>&1; then echo "$1: yes"; else echo "$1: no"; fi
}
current=/var/lib/frps-active/current
{
    echo "uid: $(id -u)"
    awk '/^(CapEff|NoNewPrivs):/ { print $1, $2 }' /proc/self/status
    for name in frps.toml frps.crt frps.key ca.crt; do
        try "read $name" "cat $current/$name"
    done
    for file in $current/frps.toml $current/frps.crt $current/frps.key $current/ca.crt \
        $current/applied.sha256 /var/lib/frps-state/status.json \
        /usr/local/bin/frps-supervisor.sh /usr/local/bin/frps-supervisor/*.sh; do
        try "write $file" ": >> $file"
    done
    for dir in $current /var/lib/frps-active /var/lib/frps-state /usr/local/bin \
        /usr/local/bin/frps-supervisor; do
        try "create in $dir" ": > $dir/probe"
    done
    try "signal the supervisor" "kill -0 1"
} > /tmp/probe.new
mv /tmp/probe.new /tmp/probe
exec frps "$@"
"""


def test_in_the_frps_image_frps_runs_as_its_user_and_changes_nothing_it_runs_from(
    tmp_path, pems, frps_image
):
    _, uid = _frps_user()
    _, script, _ = _image()
    with _container(frps_image, tmp_path, pems, generate_frps_toml(_cfg()), frps_bin=PROBE) as box:
        box.wait_until(
            lambda: STARTED_SUCCESSFULLY in box.logs() and box.read().state == "running",
            "frps up",
        )

        probe = box.exec("cat", "/tmp/probe")
        assert probe.returncode == 0, box.logs()
        current = f"{ACTIVE_DIR}/current"
        files = [f"{current}/{name}" for name in ("frps.toml", *PEMS, "applied.sha256")]
        parts = Path(script).with_suffix("")
        files += [f"{STATE_DIR}/status.json", script]
        files += [f"{parts}/{part.name}" for part in (FRPS_DIR / "frps-supervisor").glob("*.sh")]
        dirs = [current, ACTIVE_DIR, STATE_DIR, str(Path(script).parent), str(parts)]
        # It reads the copy, the key included, and writes none of it, nor the status or the
        # supervisor, and cannot signal the supervisor.
        assert dict(line.split(": ", 1) for line in probe.stdout.splitlines()) == {
            "uid": str(uid),
            "CapEff": "0" * 16,
            "NoNewPrivs": "1",
            **{f"read {name}": "yes" for name in ("frps.toml", *PEMS)},
            **{f"write {file}": "no" for file in files},
            **{f"create in {directory}": "no" for directory in dirs},
            "signal the supervisor": "no",
        }
        # The process the probe became: frps.
        assert box.frps() == {
            "Uid": f"{uid} {uid} {uid} {uid}",
            "Gid": f"{uid} {uid} {uid} {uid}",
            "CapPrm": "0" * 16,
            "CapEff": "0" * 16,
            "NoNewPrivs": "1",
        }
        # No program in the image leads back to root.
        found = box.exec("find", "/", "-xdev", "-type", "f", "-perm", "/6000")
        assert (found.returncode, found.stdout) == (0, "")


def _owner_of_a_readable_program(box: Container, uid: int) -> str:
    """Owner of the entries in /proc/<pid> of a sleep 600, a program anyone reads, started under
    uid:uid in the container through docker exec."""
    run = [box.docker, "exec", "-d", "-u", f"{uid}:{uid}", box.name, "sleep", "600"]
    subprocess.run(run, check=True, capture_output=True)
    sleeps = []

    def started() -> bool:
        sleeps[:] = [pid for name, _, pid in box.processes(uid) if name == "sleep"]
        return len(sleeps) == 1

    box.wait_until(started, f"a sleep of {uid}")
    return box.owner(sleeps[0])


def test_in_the_frps_image_frps_runs_from_a_program_its_user_can_only_execute(
    tmp_path, pems, frps_image
):
    _, uid = _frps_user()
    with _container(frps_image, tmp_path, pems, generate_frps_toml(_cfg())) as box:
        box.wait_until(
            lambda: STARTED_SUCCESSFULLY in box.logs() and box.read().state == "running",
            "frps up",
        )

        # frps, under its user, is not dumpable: the entries in /proc/<pid> are root's; a
        # program its user reads leaves them to that user.
        (frps,) = box.processes(uid)
        assert frps[0] == "frps"
        assert box.owner(frps[2]) == "0:0"
        assert _owner_of_a_readable_program(box, uid) == f"{uid}:{uid}"
        # Because frps and curl, where the supervisor finds them, are root's and for anyone else
        # to execute only.
        programs = box.exec("which", "frps", "curl").stdout.split()
        modes = box.exec("stat", "-c", "%a %U %G", *programs)
        assert (len(programs), modes.stdout.splitlines()) == (2, ["711 root root"] * 2), modes


def test_in_the_frps_image_a_new_token_restarts_frps_and_term_ends_the_supervisor(
    tmp_path, pems, frps_image
):
    toml = generate_frps_toml(_cfg())
    with _container(frps_image, tmp_path, pems, toml, FRPS_POLL_SECONDS="1") as box:
        box.wait_until(
            lambda: box.logs().count(STARTED_SUCCESSFULLY) == 1 and box.read().state == "running",
            "frps up",
        )

        toml = generate_frps_toml(_cfg(auth_token=NEW_TOKEN))
        (box.frp / "frps.toml").write_text(toml, encoding="utf-8")
        box.wait_until(
            lambda: box.logs().count(STARTED_SUCCESSFULLY) == 2 and len(box.read().events) == 2,
            "frps restarted",
        )

        assert _events(box.read()) == [STARTED, (2, "applied", "none", True)], box.logs()
        assert subprocess.run(box.health, capture_output=True).returncode == 0
        exit_code = box.stop()
        logs = box.logs()
        assert exit_code == "0", logs
        assert TOKEN not in logs and NEW_TOKEN not in logs


# Stands in for frps: verify goes to frps as it is; a run notes its UID and ignores TERM.
STUBBORN = """#!/bin/sh
if [ "$1" = verify ]; then exec frps "$@"; fi
id -u >> /tmp/runs
trap '' TERM
exec sleep 600
"""


def test_in_the_frps_image_frps_that_ignores_term_is_killed_across_its_uid(
    tmp_path, pems, frps_image
):
    _, uid = _frps_user()
    toml = generate_frps_toml(_cfg())
    env = {"FRPS_POLL_SECONDS": "1", "FRPS_STOP_SECONDS": "1"}
    with _container(frps_image, tmp_path, pems, toml, frps_bin=STUBBORN, **env) as box:
        box.wait_until(lambda: box.read().state == "running", "frps up")

        # A change restarts frps: TERM, then KILL.
        toml = generate_frps_toml(_cfg(auth_token=NEW_TOKEN))
        (box.frp / "frps.toml").write_text(toml, encoding="utf-8")
        box.wait_until(lambda: len(box.read().events) == 2, "frps restarted")
        assert _events(box.read()) == [STARTED, (2, "applied", "none", True)], box.logs()
        box.wait_until(
            lambda: box.exec("cat", "/tmp/runs").stdout.split() == [str(uid)] * 2, "frps again"
        )
        assert box.logs().count("killing it") == 1

        # So does docker stop.
        exit_code = box.stop()
        logs = box.logs()
        assert exit_code == "0", logs
        assert logs.count("killing it") == 2


# Stands in for frps: verify goes to frps as it is; the first run leaves a process behind under
# the UID of frps, then becomes frps.
FORKS = """#!/bin/sh
if [ "$1" = verify ]; then exec frps "$@"; fi
if [ ! -e /tmp/forked ]; then
    : > /tmp/forked
    sleep 600 &
fi
exec frps "$@"
"""


@pytest.mark.parametrize("end", ["new token", "frps exits"])
def test_in_the_frps_image_no_process_of_frps_outlives_it(tmp_path, pems, frps_image, end):
    _, uid = _frps_user()
    toml = generate_frps_toml(_cfg())
    env = {"FRPS_POLL_SECONDS": "1"}
    with _container(frps_image, tmp_path, pems, toml, frps_bin=FORKS, **env) as box:
        box.wait_until(
            lambda: box.logs().count(STARTED_SUCCESSFULLY) == 1 and box.read().state == "running",
            "frps up",
        )
        box.wait_until(lambda: len(box.processes(uid)) == 2, "the process frps left")
        (old,) = [pid for name, _, pid in box.processes(uid) if name == "frps"]

        if end == "new token":
            toml = generate_frps_toml(_cfg(auth_token=NEW_TOKEN))
            (box.frp / "frps.toml").write_text(toml, encoding="utf-8")
        else:
            box.exec("kill", "-KILL", str(old))
        box.wait_until(lambda: box.logs().count(STARTED_SUCCESSFULLY) == 2, "frps again")

        _wait_frps_alone(box, uid, but_not=old)


def _wait_frps_alone(box: Container, uid: int, but_not: int | None = None) -> list:
    """Waits until the one process of uid is a frps (other than but_not): no other process,
    not even a zombie. Returns the processes of uid."""
    seen = []

    def alone() -> bool:
        seen[:] = box.processes(uid)
        names = [name for name, _, _ in seen]
        return names == ["frps"] and seen[0][1] != "Z" and seen[0][2] != but_not

    try:
        box.wait_until(alone, "the new frps alone")
    except AssertionError as failed:
        raise AssertionError(f"processes of {uid}: {seen}\n{failed}") from None
    return seen


# Stands in for frps: verify goes to frps as it is; the first run leaves a process behind under
# the UID of frps that fights its end (CHILD), then becomes frps.
FEND = """#!/bin/sh
if [ "$1" = verify ]; then exec frps "$@"; fi
if [ ! -e /tmp/forked ]; then
    : > /tmp/forked
    sh -c 'CHILD' &
fi
exec frps "$@"
"""


FENDS = {
    # Every process of its UID named kill or su-exec, as soon as it shows up.
    "kills kill and su-exec": "while :; do for d in /proc/[0-9]*; do"
    ' { read -r c < "$d/comm"; } 2>/dev/null || continue;'
    ' case $c in kill | su-exec) kill -9 "${d#/proc/}" 2>/dev/null ;; esac;'
    " done; done",
    # Every process of its UID but itself, frps included.
    "kills its whole UID": "while :; do kill -9 -1 2>/dev/null; done",
}


# A UID of another service, in the container through docker exec.
OTHER_UID = 10001


@pytest.mark.parametrize("child", list(FENDS))
def test_in_the_frps_image_a_process_frps_left_cannot_fend_off_its_end(
    tmp_path, pems, frps_image, child
):
    _, uid = _frps_user()
    toml = generate_frps_toml(_cfg())
    frps_bin = FEND.replace("CHILD", FENDS[child])
    env = {"FRPS_POLL_SECONDS": "1"}
    with _container(frps_image, tmp_path, pems, toml, frps_bin=frps_bin, **env) as box:
        box.wait_until(lambda: box.read().state == "running", "frps up")
        exec_other = [box.docker, "exec", "-d", "-u", str(OTHER_UID), box.name, "sleep", "600"]
        subprocess.run(exec_other, check=True, capture_output=True)

        toml = generate_frps_toml(_cfg(auth_token=NEW_TOKEN))
        (box.frp / "frps.toml").write_text(toml, encoding="utf-8")
        box.wait_until(
            lambda: "applied" in [event.event for event in box.read().events], "new token"
        )

        # Of the user of frps, the frps started last alone is left; another user's process
        # stays.
        (frps,) = _wait_frps_alone(box, uid)
        started = re.findall(r"frps started from \S+ \(pid (\d+)\)", box.logs())
        assert frps[2] == int(started[-1])
        assert box.read().state == "running"
        assert [name for name, _, _ in box.processes(OTHER_UID)] == ["sleep"]


def test_in_the_frps_image_the_supervisor_does_not_run_frps_as_root(frps_image):
    docker, tag = frps_image
    name = f"frps-supervisor-test-{uuid.uuid4().hex[:12]}"
    run = [docker, "run", "--name", name, "--network", "none", *_security_args(_compose_frps())]
    run += ["-e", "FRPS_USER=", tag]
    try:
        result = subprocess.run(run, capture_output=True, text=True, timeout=WAIT * 3)
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)

    assert result.returncode == 1 and "FRPS_USER" in result.stderr, result.stderr


def test_in_the_frps_image_the_supervisor_does_not_ask_the_dashboard_as_root(frps_image):
    docker, tag = frps_image
    name = f"frps-supervisor-test-{uuid.uuid4().hex[:12]}"
    run = [docker, "run", "--name", name, "--network", "none", *_security_args(_compose_frps())]
    run += ["-e", "FRPS_FETCH_USER=", tag]
    try:
        result = subprocess.run(run, capture_output=True, text=True, timeout=WAIT * 3)
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)

    assert result.returncode == 1 and "FRPS_FETCH_USER" in result.stderr, result.stderr


# Stands in for frps: verify goes to frps as it is; a run takes the connections to the port of
# its dashboard (7500, as in the test below), answers none of them and drops what it reads.
SILENT = """#!/bin/sh
if [ "$1" = verify ]; then exec frps "$@"; fi
exec nc -dlk 127.0.0.1 7500 > /dev/null
"""


def test_in_the_frps_image_the_supervisor_asks_the_dashboard_as_its_user(
    tmp_path, pems, frps_image
):
    _, uid = _fetch_user()
    config = _cfg(
        dashboard_port=7500, dashboard_user=DASHBOARD_USER, dashboard_password=DASHBOARD_PASSWORD
    )
    # Requests held open longer than the grace period compose gives frps.
    env = {"FRPS_POLL_SECONDS": "1", "FRPS_READ_SECONDS": "60"}
    toml = generate_frps_toml(config)
    with _container(frps_image, tmp_path, pems, toml, frps_bin=SILENT, **env) as box:
        # The requests of a poll, all of them under way: curl as the user of the requests, none
        # as root.
        box.wait_until(
            lambda: [p[0] for p in box.processes(uid)] == ["curl"] * len(PROXY_TYPES),
            "the requests of a poll as their user",
        )

        assert [process for process in box.processes(0) if process[0] == "curl"] == []
        # curl, a program their user can only execute: the entries in /proc/<pid> are root's; a
        # program that user reads leaves them to the user.
        owners = [box.owner(pid) for _, _, pid in box.processes(uid)]
        assert owners == ["0:0"] * len(PROXY_TYPES)
        assert _owner_of_a_readable_program(box, uid) == f"{uid}:{uid}"
        # TERM ends them as before, and with them the supervisor within the grace period.
        assert box.stop() == "0", box.logs()


def test_in_the_frps_image_the_copy_is_open_to_frps_alone_not_to_the_user_of_the_requests(
    tmp_path, pems, frps_image
):
    frps, _ = _frps_user()
    fetch, fetch_uid = _fetch_user()
    with _container(frps_image, tmp_path, pems, generate_frps_toml(_cfg())) as box:
        box.wait_until(
            lambda: STARTED_SUCCESSFULLY in box.logs() and box.read().state == "running",
            "frps up",
        )

        current = f"{ACTIVE_DIR}/current"
        files = [f"{current}/{name}" for name in ("frps.toml", *PEMS, "applied.sha256")]
        # root's and in the group of frps; nothing for anyone else.
        group = box.exec("id", "-gn", frps).stdout.strip()
        modes = box.exec("stat", "-c", "%a %U %G %n", current, *files)
        assert modes.stdout.splitlines() == [
            f"750 root {group} {current}",
            *(f"640 root {group} {file}" for file in files),
        ], modes.stderr

        def reads(user: str) -> dict[str, bool]:
            """What user reads of the copy, switched to by su-exec as the supervisor does."""
            tries = {current: ["ls", current], **{file: ["cat", file] for file in files}}
            return {
                path: box.exec("su-exec", user, *args).returncode == 0
                for path, args in tries.items()
            }

        assert reads(frps) == dict.fromkeys([current, *files], True)
        # The switch itself works: what fails is the reading.
        assert box.exec("su-exec", fetch, "id", "-u").stdout.strip() == str(fetch_uid)
        assert reads(fetch) == dict.fromkeys([current, *files], False)


def test_in_the_frps_image_the_supervisor_puts_the_proxy_lists_of_frps_into_the_state(
    tmp_path, pems, frps_image
):
    config = _cfg(
        dashboard_port=7500, dashboard_user=DASHBOARD_USER, dashboard_password=DASHBOARD_PASSWORD
    )
    lists = [f"{STATE_DIR}/proxy-{t}.json" for t in PROXY_TYPES]
    with _container(
        frps_image, tmp_path, pems, generate_frps_toml(config), FRPS_POLL_SECONDS="1"
    ) as box:
        box.wait_until(lambda: box.exec("cat", *lists).returncode == 0, "the proxy lists")

        # curl of the image, the dashboard of the real frps over loopback, its credentials.
        for path in lists:
            result = box.exec("cat", path)
            assert json.loads(result.stdout) == {"proxies": []}, result.stdout
        modes = box.exec("stat", "-c", "%a %u", *lists).stdout.split("\n")
        assert modes[: len(lists)] == ["644 0"] * len(lists)
        assert DASHBOARD_PASSWORD not in box.logs()
