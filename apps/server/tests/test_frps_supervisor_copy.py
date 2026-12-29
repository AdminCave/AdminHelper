# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The copy in current/: taken over, replaced, removed, and its modes at the start of the supervisor."""

import os
import pwd
import shutil

import pytest

from . import frps_box as _box
from .frps_box import (
    COPY_CHANGES,
    HEX64,
    _as_user,
    _events,
    _mode,
    _toml,
)

box = _box.box
pems = _box.pems


def test_an_invalid_input_starts_frps_from_the_last_valid_copy(box):
    box.write_input()
    applied = box.run(frps=True)["appliedHash"]
    box.stop()
    previous = (box.current / "frps.toml").read_text()
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})

    doc = box.run(frps=True)

    status = box.read()
    assert (status.state, status.reason) == ("degraded", "cert_expired")
    assert _events(status) == [(1, "rejected", "cert_expired", False)]
    assert doc["appliedHash"] == applied
    assert HEX64.fullmatch(doc["rejectedHash"]) and doc["rejectedHash"] != applied
    assert box.calls()[-1] == f"-c {box.current}/frps.toml"
    assert (box.current / "frps.toml").read_text() == previous
    assert (box.current / "frps.crt").read_bytes() == box.pems["frps.crt"]


def test_a_new_valid_input_replaces_the_copy_at_the_next_start(box):
    box.write_input()
    first = box.run(frps=True)
    box.stop()
    box.write_input(_toml(box.pki, auth_token="n" * 32))

    second = box.run(frps=True)

    assert box.read().state == "running"
    assert second["appliedHash"] != first["appliedHash"]
    assert second["boot"] != first["boot"]
    assert 'auth.token = "' + "n" * 32 + '"' in (box.current / "frps.toml").read_text()
    assert [p.name for p in box.active.iterdir()] == ["current"]


def test_a_removed_frps_toml_removes_the_copy_and_starts_nothing(box):
    box.write_input()
    box.run(frps=True)
    box.stop()
    box.config.unlink()

    doc = box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason) == ("stopped", "config_missing")
    assert _events(status) == [(1, "stopped", "config_missing", False)]
    assert not box.frps_runs()
    assert not box.current.exists()
    assert doc["appliedHash"] is None

    box.stop()
    box.run(frps=False)
    status = box.read()
    assert (status.state, status.reason, status.events) == ("waiting", "config_missing", ())


def test_a_swap_cut_short_between_its_two_renames_is_rolled_back_at_the_next_start(box):
    box.write_input()
    box.run(frps=True)
    box.stop()
    box.current.rename(box.active / "prev")
    box.write_input(_toml(box.pki, auth_token="k" * 15))

    box.run(frps=True)

    assert (box.read().state, box.read().reason) == ("degraded", "token_invalid")
    assert [p.name for p in box.active.iterdir()] == ["current"]
    assert box.calls()[-1] == f"-c {box.current}/frps.toml"


# Stands in for chgrp: records its arguments, then becomes the real chgrp.
CHGRP = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_DIR/chgrp"
exec {real} "$@"
"""


@pytest.mark.parametrize(
    ("left", "missing"),
    [("current", None), ("prev", None), ("current", "applied.sha256")],
    ids=["current/", "prev/", "current/ without applied.sha256"],
)
def test_a_copy_from_an_earlier_run_gets_the_modes_and_group_of_a_new_one_at_the_start(
    box, left, missing
):
    _as_user(box)
    box.write_input()
    box.run(frps=True)
    box.stop()
    if missing:
        (box.current / missing).unlink()
    copy = {p.name: p.read_bytes() for p in box.current.iterdir()}
    # The modes an older image gave the copy: open to every user.
    box.current.chmod(0o755)
    for path in box.current.iterdir():
        path.chmod(0o644)
    if left == "prev":
        box.current.rename(box.active / "prev")
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})
    # Without root the test cannot leave the copy in another group: the group the start gives
    # it shows in the calls of chgrp.
    real = shutil.which("chgrp")
    assert real, "chgrp"
    stub = box.root / "bin" / "chgrp"
    stub.write_text(CHGRP.format(real=real))
    stub.chmod(0o755)

    box.run(frps=True)

    # frps runs from that copy, which is the same but for its modes and group.
    assert (box.read().state, box.read().reason) == ("degraded", "cert_expired")
    assert box.calls()[-1] == f"-c {box.current}/frps.toml"
    assert [p.name for p in box.active.iterdir()] == ["current"]
    assert {p.name: p.read_bytes() for p in box.current.iterdir()} == copy
    assert _mode(box.current) == 0o750
    assert {name: _mode(box.current / name) for name in copy} == dict.fromkeys(copy, 0o640)
    gid = pwd.getpwuid(os.getuid()).pw_gid
    paths = [box.current, *(box.current / name for name in copy)]
    chgrp = box.stub / "chgrp"
    calls = chgrp.read_text().splitlines() if chgrp.exists() else []
    assert sorted(calls) == sorted(f"{gid} {path}" for path in paths)


# Stands in for chmod: fails for current/ and what is in it, and leaves the rest to the real
# chmod.
CHMOD = """#!/bin/sh
case $2 in */current | */current/*) exit 1 ;; esac
exec {real} "$@"
"""


def test_a_copy_from_an_earlier_run_whose_modes_cannot_be_set_stops_the_supervisor(box):
    box.write_input()
    box.run(frps=True)
    box.stop()
    real = shutil.which("chmod")
    assert real, "chmod"
    stub = box.root / "bin" / "chmod"
    stub.write_text(CHMOD.format(real=real))
    stub.chmod(0o755)
    box.status_file.unlink()
    (box.stub / "calls").unlink()

    result = box.once()

    assert result.returncode == 1 and f"cannot set up {box.current}" in result.stderr
    assert box.calls() == [] and not box.status_file.exists()


def test_a_copy_from_an_earlier_run_that_fails_the_check_goes_for_an_invalid_input_too(box):
    box.write_input()
    box.run(frps=True)
    box.stop()
    # A new supervisor knows no hash of the copy it finds: the check alone decides on it.
    COPY_CHANGES["TLS not forced"](box)
    box.write_input(pems={"frps.crt": box.pems["expired.crt"]})

    box.run(frps=False)

    # As for an invalid input without a valid copy.
    status = box.read()
    assert (status.state, status.reason, status.events) == ("waiting", "cert_expired", ())
    assert not box.frps_runs()
    assert list(box.active.iterdir()) == []
