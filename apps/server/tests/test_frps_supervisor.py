# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The frps supervisor takes only an input that passes every check; the rules are in frps_box.py."""

import json
import os
import re
import shutil

import pytest

from app.modules.frp.config_generator import _FRPS_CERT_DIR

from . import frps_box as _box
from .frps_box import (
    EXTRA,
    FULL,
    HEX64,
    INPUT_MAX,
    PEMS,
    SCRIPT,
    TABLE,
    TOKEN,
    Box,
    _events,
    _mode,
    _skip_as_root,
    _toml,
)

box = _box.box
pems = _box.pems


def test_a_valid_input_is_copied_into_current_and_frps_runs_from_there(box):
    box.write_input()
    # Modes the copies must not take over.
    box.config.chmod(0o600)
    for name in PEMS:
        (box.pki / name).chmod(0o755)
    # Modes the supervisor has to correct: the server reads the status under another UID, frps
    # the copy under one of its own through its group, and no one but frps lists the working
    # directory.
    box.state.mkdir(mode=0o700)
    box.state.chmod(0o700)
    box.active.mkdir()
    box.active.chmod(0o755)

    doc = box.run(frps=True)

    status = box.read()
    assert (status.state, status.reason, status.stale) == ("running", "none", False)
    assert _events(status) == [(1, "started", "none", False)]
    assert HEX64.fullmatch(doc["appliedHash"]) and doc["rejectedHash"] is None
    assert box.calls() == [
        f"verify -c {box.active}/next/frps.toml",
        f"-c {box.current}/frps.toml",
    ]
    expected = box.copy_of(box.config.read_text())
    assert (box.current / "frps.toml").read_text() == expected
    assert (box.stub / "verified.toml").read_text() == expected
    for name in PEMS:
        assert (box.current / name).read_bytes() == box.pems[name]
    assert [p.name for p in box.active.iterdir()] == ["current"]
    assert _mode(box.active) == 0o711
    assert _mode(box.current) == 0o750
    assert {p.name: _mode(p) for p in box.current.iterdir()} == {
        name: 0o640 for name in (*PEMS, "frps.toml", "applied.sha256")
    }
    assert _mode(box.state) == 0o755
    assert _mode(box.status_file) == 0o644
    assert [p.name for p in box.state.iterdir()] == ["status.json"]


def test_a_token_of_16_characters_is_enough(box):
    box.write_input(_toml(box.pki, auth_token="k" * 16))
    box.run(frps=True)
    assert box.read().state == "running"


def _remove(name: str):
    return lambda box: (box.pki / name).unlink()


def _write(name: str, content: bytes):
    return lambda box: (box.pki / name).write_bytes(content)


def _move(name: str):
    return lambda box: box.replace_in_config(f'"{box.pki}/{name}"', f'"/srv/elsewhere/{name}"')


def _cut_bundle(name: str, second: str):
    """name followed by a second certificate, cut short inside the second one."""
    return lambda box: _write(name, (box.pems[name] + box.pems[second])[:-60])(box)


RULES = {
    "frps.toml missing": ("config_missing", lambda box: box.config.unlink()),
    "frps.toml empty": ("config_missing", lambda box: box.config.write_text("")),
    "token of 15 characters": (
        "token_invalid",
        lambda box: box.replace_in_config(f'"{TOKEN}"', '"' + "k" * 15 + '"'),
    ),
    "TLS not forced": (
        "tls_not_forced",
        lambda box: box.replace_in_config("force = true", "force = false"),
    ),
    "certFile elsewhere": ("cert_paths", _move("frps.crt")),
    "keyFile elsewhere": ("cert_paths", _move("frps.key")),
    "trustedCaFile elsewhere": ("cert_paths", _move("ca.crt")),
    "frps.crt missing": ("cert_missing", _remove("frps.crt")),
    "frps.key missing": ("cert_missing", _remove("frps.key")),
    "ca.crt missing": ("cert_missing", _remove("ca.crt")),
    "frps.key empty": ("cert_missing", _write("frps.key", b"")),
    "frps.crt cut short": ("cert_missing", _cut_bundle("frps.crt", "ca.crt")),
    "ca.crt cut short": ("cert_missing", _cut_bundle("ca.crt", "other.crt")),
    "leaf expired": ("cert_expired", lambda box: _write("frps.crt", box.pems["expired.crt"])(box)),
    "key of another leaf": (
        "cert_key_mismatch",
        lambda box: _write("frps.key", box.pems["other.key"])(box),
    ),
    "frps verify fails": ("verify_failed", lambda box: (box.stub / "verify-fails").touch()),
}


@pytest.mark.parametrize("case", list(RULES))
def test_an_input_that_breaks_a_rule_starts_nothing(box, case):
    reason, damage = RULES[case]
    box.write_input()
    damage(box)

    doc = box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason, status.events) == ("waiting", reason, ())
    assert not box.frps_runs()
    assert list(box.active.iterdir()) == []
    assert doc["appliedHash"] is None
    if reason == "config_missing":
        assert doc["rejectedHash"] is None
    else:
        assert HEX64.fullmatch(doc["rejectedHash"])


def _symlink(name: str):
    """The input file replaced by a symlink to a file with the same, valid content."""

    def damage(box):
        path = box.config if name == "frps.toml" else box.pki / name
        target = box.root / f"elsewhere-{name}"
        target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)

    return damage


def _unreadable(box):
    _skip_as_root()
    box.config.chmod(0)


def _fifo(name: str):
    def damage(box):
        (box.pki / name).unlink()
        os.mkfifo(box.pki / name)

    return damage


def _directory(name: str):
    def damage(box):
        (box.pki / name).unlink()
        (box.pki / name).mkdir()

    return damage


# Stands in for head or sha256sum: blocks on one file, as reading a FIFO swapped in after the
# check of the file type would; any other call goes to the real program.
HANGS = """#!/bin/sh
for arg in "$@"; do
    if [ "$arg" = "{path}" ]; then exec sleep 600; fi
done
exec {real} "$@"
"""


def _hanging(name: str):
    def damage(box):
        box.env["FRPS_READ_SECONDS"] = "1"
        for program in ("head", "sha256sum"):
            real = shutil.which(program)
            assert real, program
            stub = box.root / "bin" / program
            stub.write_text(HANGS.format(path=box.pki / name, real=real))
            stub.chmod(0o755)

    return damage


UNREADABLE = {
    "frps.toml a symlink": _symlink("frps.toml"),
    "frps.key a symlink": _symlink("frps.key"),
    "frps.toml without read permission": _unreadable,
    "frps.crt a FIFO": _fifo("frps.crt"),
    "ca.crt a directory": _directory("ca.crt"),
    "a read of frps.crt that does not end": _hanging("frps.crt"),
}


@pytest.mark.parametrize("case", list(UNREADABLE))
def test_an_input_file_that_cannot_be_read_as_a_regular_file_starts_nothing(box, case):
    box.write_input()
    UNREADABLE[case](box)

    doc = box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason, status.events) == ("waiting", "input_unreadable", ())
    assert not box.frps_runs()
    assert list(box.active.iterdir()) == []
    assert doc["appliedHash"] is None and HEX64.fullmatch(doc["rejectedHash"])
    # Nothing but the supervisor's own lines: no error of a tool that tried to read the file.
    assert all(line.startswith("[frps-supervisor] ") for line in box._log().splitlines())


def _pad(box: Box, name: str, size: int):
    """Fills an input file up to size bytes with empty lines, which leave it valid."""
    path = box.config if name == "frps.toml" else box.pki / name
    content = path.read_bytes()
    path.write_bytes(content + b"\n" * (size - len(content)))


@pytest.mark.parametrize("name", ["frps.toml", "frps.key", "ca.crt"])
@pytest.mark.parametrize("size", [INPUT_MAX, INPUT_MAX + 1], ids=["1 MiB", "a byte more"])
def test_an_input_file_over_1_mib_is_unreadable(box, name, size):
    box.write_input()
    _pad(box, name, size)

    doc = box.run(frps=size <= INPUT_MAX)

    status = box.read()
    if size <= INPUT_MAX:
        assert (status.state, status.reason) == ("running", "none")
        # Copied whole.
        expected = (box.config if name == "frps.toml" else box.pki / name).read_bytes()
        if name == "frps.toml":
            expected = box.copy_of(expected.decode()).encode()
        assert (box.current / name).read_bytes() == expected
    else:
        assert (status.state, status.reason, status.events) == ("waiting", "input_unreadable", ())
        assert not box.frps_runs()
        assert list(box.active.iterdir()) == []
        assert doc["appliedHash"] is None and HEX64.fullmatch(doc["rejectedHash"])


def test_an_input_file_is_hashed_no_further_than_it_is_read(box):
    # A sparse file of 64 GiB: hashed whole, within a time limit of ten minutes, it would hold
    # up every poll for many seconds.
    box.env["FRPS_READ_SECONDS"] = "600"
    box.write_input()
    os.truncate(box.pki / "frps.key", 64 * 2**30)

    box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason) == ("waiting", "input_unreadable")


def _edit(change):
    return lambda box: box.config.write_text(change(box.config.read_text()))


def _generated(**fields):
    return lambda box: box.write_input(_toml(box.pki, **fields))


def _extra(extra: dict):
    return _generated(extra_config=json.dumps(extra))


LAYOUT = {
    "template comment around the table": (
        "verify_failed",
        _edit(lambda t: t.replace(TABLE, "{{/*\n" + TABLE) + "*/}}\n"),
    ),
    "template action as the token": (
        "verify_failed",
        _edit(lambda t: t.replace(f'"{TOKEN}"', '"{{print}}{{print}}{{print}}"')),
    ),
    "multi-line string around the table": (
        "verify_failed",
        _edit(lambda t: t.replace(TABLE, 'subDomainHost = """\n' + TABLE) + '"""\n'),
    ),
    "[common] line": ("verify_failed", _edit(lambda t: "[common]\n" + t)),
    "second table": ("verify_failed", _edit(lambda t: t + "\n[webServer]\nport = 7500\n")),
    "table header twice": ("verify_failed", _edit(lambda t: t + TABLE)),
    "key twice at top level": (
        "verify_failed",
        _edit(lambda t: t.replace("bindPort = 7000\n", "bindPort = 7000\nbindPort = 7001\n")),
    ),
    "key twice in the table": ("verify_failed", _edit(lambda t: t + "force = true\n")),
    "other key in the table": ("verify_failed", _edit(lambda t: t + 'serverName = "frps"\n')),
    "literal string": (
        "verify_failed",
        _edit(lambda t: t.replace('auth.method = "token"', "auth.method = 'token'")),
    ),
    "backslash in a string": (
        "verify_failed",
        _edit(
            lambda t: t.replace(
                "bindPort = 7000\n", 'bindPort = 7000\nsubDomainHost = "a\\u0062"\n'
            )
        ),
    ),
    "indented line": ("verify_failed", _edit(lambda t: t.replace("bindPort", "  bindPort"))),
    "control character in a string": (
        "verify_failed",
        _edit(
            lambda t: t.replace("bindPort = 7000\n", 'bindPort = 7000\nsubDomainHost = "a\x00b"\n')
        ),
    ),
    "CRLF line ends": ("verify_failed", _edit(lambda t: t.replace("\n", "\r\n"))),
    "auth.method other than token": (
        "token_invalid",
        _edit(lambda t: t.replace('auth.method = "token"', 'auth.method = "oidc"')),
    ),
    "auth.additionalScopes in extra_config": (
        "token_invalid",
        _extra({"auth.additionalScopes": "HeartBeats"}),
    ),
    "auth.oidc.clientID in extra_config": ("token_invalid", _extra({"auth.oidc.clientID": "c1"})),
    "transport.tls.force in extra_config": (
        "verify_failed",
        _extra({"transport.tls.force": False}),
    ),
    "sshTunnelGateway.bindPort in extra_config": (
        "verify_failed",
        _extra({"sshTunnelGateway.bindPort": 7022}),
    ),
    "SshTunnelGateway.bindPort in extra_config": (
        "verify_failed",
        _extra({"SshTunnelGateway.bindPort": 7022}),
    ),
    "bindport next to bindPort": ("verify_failed", _extra({"bindport": 99999})),
    "Auth.method in extra_config": ("verify_failed", _extra({"Auth.method": "bogus"})),
    "Transport.tls.force in extra_config": (
        "verify_failed",
        _extra({"Transport.tls.force": False}),
    ),
    "key not on the list": ("verify_failed", _extra({"enablePrometheus": True})),
    "webServer.port 443": ("verify_failed", _generated(dashboard_port=443)),
    "webServer.port +443.0": (
        "verify_failed",
        lambda box: box.write_input(
            _toml(box.pki, dashboard_port=7500).replace(
                "webServer.port = 7500", "webServer.port = +443.0"
            )
        ),
    ),
    "webServer.port equal to bindPort": ("verify_failed", _generated(dashboard_port=7000)),
    "webServer.port equal to vhostHTTPSPort": (
        "verify_failed",
        _generated(vhost_https_port=7443, dashboard_port=7443),
    ),
    "webServer.port equal to vhostHTTPSPort as +7443.0": (
        "verify_failed",
        lambda box: box.write_input(
            _toml(box.pki, vhost_https_port=7443, dashboard_port=7500).replace(
                "webServer.port = 7500", "webServer.port = +7443.0"
            )
        ),
    ),
    # fetch_proxies logs in with HTTP Basic auth, which ends the user at the colon.
    "webServer.user with a colon": (
        "verify_failed",
        _generated(dashboard_port=7500, dashboard_user="ad:min", dashboard_password="p" * 24),
    ),
    "bindPort missing": ("verify_failed", _edit(lambda t: t.replace("bindPort = 7000\n", ""))),
    "auth.method missing": (
        "token_invalid",
        _edit(lambda t: t.replace('auth.method = "token"\n', "")),
    ),
}


@pytest.mark.parametrize("case", list(LAYOUT))
def test_only_the_layout_the_server_generates_is_accepted(box, case):
    reason, change = LAYOUT[case]
    box.write_input()
    change(box)

    box.run(frps=False)

    status = box.read()
    assert (status.state, status.reason, status.events) == ("waiting", reason, ())
    assert box.calls() == []


@pytest.mark.parametrize(("published", "accepted"), [("7100", False), ("7101", True)])
def test_webserver_port_does_not_take_the_published_bind_port_either(box, published, accepted):
    # FRP_BIND_PORT: the port compose publishes on the host, also when bindPort is another.
    box.env["FRP_BIND_PORT"] = published
    box.write_input(_toml(box.pki, dashboard_port=7100))

    box.run(frps=accepted)

    status = box.read()
    expected = ("running", "none") if accepted else ("waiting", "verify_failed")
    assert (status.state, status.reason) == expected
    assert box.frps_runs() is accepted


def test_the_full_output_of_the_generator_is_accepted(box):
    toml = _toml(box.pki, **FULL, extra_config=json.dumps(EXTRA))
    top_keys = re.search(r'^TOP_KEYS="([^"]*)"', SCRIPT.read_text(), re.MULTILINE)
    assert top_keys
    keys = [line.split(" = ")[0] for line in toml.split(TABLE)[0].splitlines() if line]
    assert sorted(keys) == sorted(top_keys[1].split())
    box.write_input(
        toml,
        pems={
            "frps.crt": box.pems["frps.crt"] + box.pems["ca.crt"],
            "ca.crt": box.pems["ca.crt"] + box.pems["other.crt"],
        },
    )

    box.run(frps=True)

    assert (box.read().state, box.read().reason) == ("running", "none")
    expected = box.copy_of(toml)
    assert (box.stub / "verified.toml").read_text(encoding="utf-8") == expected


def test_the_supervisor_expects_the_tls_files_where_the_server_points_frps():
    assert f'FRPS_PKI_DIR="${{FRPS_PKI_DIR:-{_FRPS_CERT_DIR}}}"' in SCRIPT.read_text()
