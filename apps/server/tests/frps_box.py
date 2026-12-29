# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The frps supervisor (apps/frps/frps-supervisor.sh) starts frps only from a configuration that
passed every check: a non-empty frps.toml in the layout the server generates, with auth.method
token, a token of at least 16 characters, TLS forced and the three TLS paths pointing into the
PKI directory, webServer.port off the published bind port; the three files there, the
certificate files intact, the leaf not expired and matching its key; frps verify green. Input
files are read only as regular files of at most 1 MiB and within a time limit; a symlink,
anything else or a larger file is unreadable. A valid input is copied into current/ of the
working directory (the directory 0711, current/ 0750 and files 0640, root's and in the group of
frps: frps reads the copy under a user of its own and writes none of it, no other user reads
it; a copy left from an earlier run gets these modes at the start) with its TLS paths pointed
there, and frps runs from current/, each time only while the copy is still the one the
supervisor took over (one that changed goes, with the event copy_changed) and has passed the
check again. An invalid input starts nothing, or frps from the last valid current/ (degraded);
a missing frps.toml removes current/. Every status file it writes (0644) passes the server's
reader.

After the start it polls the input: a change that stayed the same for two polls is taken over
like at the start, restarting frps only for a new valid input, and one that keeps changing shows
as unstable; frps exiting on its own is restarted after a growing delay, three exits in a row
make a crash loop; TERM and INT stop frps and leave no process behind; `health` judges the
state. While frps runs from a copy with a webServer.port, every poll puts the proxy lists of
its dashboard, fetched over loopback under a user of their own (neither root nor that of frps,
nor in the group of frps) with the credentials kept off every command line, into the state
directory (proxy-<type>.json, 0644), each answer as it came; a failed request or an answer over
1 MiB leaves no file of its type, and without frps or a webServer.port none is left.

The script runs under sh with a stub frps and a stub frps-policy (its plugin, at a port of the
test's own) on PATH, without root and so with su-exec switched off (FRPS_USER, FRPS_FETCH_USER
and FRPS_POLICY_USER empty; some tests put a stub su-exec in its place); a local HTTP server
stands in for the dashboard. The tests of the plugin are in test_frps_supervisor_policy.py. Some
tests run the frps image built from apps/frps/Dockerfile, with the capabilities and security
options compose gives it, the real frps under its own user and the requests to its dashboard under
another, each from a program its user can only execute and so not dumpable; they skip when Docker
or a pinned base image is not at hand.

This module holds what the tests share: the box the script runs in, its fixtures and helpers. The
tests are in test_frps_supervisor.py (the input) and test_frps_supervisor_{copy,loop,dashboard,
users,image}.py."""

import contextlib
import json
import os
import pwd
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.modules.frp.config_generator import _FRPS_CERT_DIR, generate_frps_toml
from app.modules.frp.models import FrpServerConfig
from app.modules.frp.supervisor_status import SupervisorStatus, read_supervisor_status

FRPS_DIR = Path(__file__).resolve().parents[2] / "frps"


SCRIPT = FRPS_DIR / "frps-supervisor.sh"


REPO_ROOT = FRPS_DIR.parents[1]


COMPOSE = REPO_ROOT / "docker-compose.yml"


TOKEN = "test-token-0123456789abcdef"


NEW_TOKEN = "next-token-fedcba9876543210"


PEMS = ("frps.crt", "frps.key", "ca.crt")


WAIT = 30.0


HEX64 = re.compile(r"[0-9a-f]{64}")


# The most the supervisor reads of an input file.
INPUT_MAX = 1024 * 1024


STUB = """#!/bin/sh
# Stands in for frps: records every call; verify keeps a copy of the file it was given and fails
# while $STUB_DIR/verify-fails exists. A run records the sha256 of the file it was started with
# and exits at once while $STUB_DIR/crashes counts down; otherwise it ignores TERM while
# $STUB_DIR/ignore-term exists, records its pid and stays up until it is stopped.
printf '%s\\n' "$*" >> "$STUB_DIR/calls"
if [ "$1" = verify ]; then
    cp "$3" "$STUB_DIR/verified.toml"
    [ ! -e "$STUB_DIR/verify-fails" ]
    exit
fi
sha256sum < "$2" | cut -d ' ' -f 1 >> "$STUB_DIR/ran"
crashes=$(cat "$STUB_DIR/crashes" 2>/dev/null || echo 0)
if [ "$crashes" -gt 0 ]; then
    echo $((crashes - 1)) > "$STUB_DIR/crashes"
    exit 3
fi
if [ -e "$STUB_DIR/ignore-term" ]; then
    trap '' TERM
fi
echo $$ >> "$STUB_DIR/pids"
exec sleep 600
"""


POLICY_STUB = """#!{python}
# Stands in for frps-policy: serves at the address of -listen, 200 on /healthz and 404 on any
# other path, then records its arguments and its pid. A request is held while the pid is in
# $STUB_DIR/policy-hangs.
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STUB = os.environ["STUB_DIR"]


def hangs():
    try:
        with open(os.path.join(STUB, "policy-hangs")) as listed:
            return str(os.getpid()) in listed.read().split()
    except FileNotFoundError:
        return False


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        while hangs():
            time.sleep(0.05)
        self.send_response(200 if self.path == "/healthz" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


host, port = sys.argv[sys.argv.index("-listen") + 1].rsplit(":", 1)
server = ThreadingHTTPServer((host, int(port)), Handler)
with open(os.path.join(STUB, "policy-calls"), "a") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
with open(os.path.join(STUB, "policy-pids"), "a") as pids:
    pids.write(f"{{os.getpid()}}\\n")
server.serve_forever()
"""


def _free_port() -> int:
    """A port on 127.0.0.1 nothing listens at, as the kernel hands it out."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _plugin_block(port: int) -> str:
    """The block the supervisor appends to its copy of frps.toml: frps asks the plugin at
    127.0.0.1:<port> about every login, every new proxy and every new
    user connection."""
    return (
        f'\n[[httpPlugins]]\nname = "frps-policy"\naddr = "127.0.0.1:{port}"\n'
        'path = "/handler"\nops = ["Login", "NewProxy", "NewUserConn"]\n'
    )


def _key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _cert_pem(key, name: str, issuer_key, issuer: str, *, days: tuple[int, int], ca: bool):
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + timedelta(days=days[0]))
        .not_valid_after(now + timedelta(days=days[1]))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .sign(issuer_key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


@pytest.fixture(scope="module")
def pems() -> dict[str, bytes]:
    ca_key, leaf_key = _key(), _key()
    return {
        "ca.crt": _cert_pem(ca_key, "test ca", ca_key, "test ca", days=(-1, 30), ca=True),
        "frps.crt": _cert_pem(leaf_key, "frps", ca_key, "test ca", days=(-1, 30), ca=False),
        "frps.key": _key_pem(leaf_key),
        "renewed.crt": _cert_pem(leaf_key, "frps", ca_key, "test ca", days=(-1, 60), ca=False),
        "expired.crt": _cert_pem(leaf_key, "frps", ca_key, "test ca", days=(-10, -1), ca=False),
        "other.key": _key_pem(_key()),
        "other.crt": _cert_pem(_key(), "other ca", ca_key, "test ca", days=(-1, 30), ca=True),
    }


def _cfg(**fields) -> FrpServerConfig:
    values = {
        "id": "c1",
        "name": "c1",
        "server_addr": "frps.example.net",
        "bind_port": 7000,
        "auth_token": TOKEN,
    }
    values.update(fields)
    return FrpServerConfig(**values)


def _toml(pki: Path, **fields) -> str:
    """frps.toml as the server generates it, its TLS paths moved into the test's PKI directory."""
    toml = generate_frps_toml(_cfg(**fields))
    assert toml.count(f'"{_FRPS_CERT_DIR}/') == 3
    return toml.replace(f'"{_FRPS_CERT_DIR}/', f'"{pki}/')


class Box:
    """Input, working and state directory of one supervisor, plus the stub frps and the stub
    frps-policy it finds."""

    def __init__(self, root: Path, pems: dict[str, bytes]):
        self.root = root
        self.pems = pems
        self.config = root / "input" / "frps.toml"
        self.pki = root / "pki"
        self.active = root / "active"
        self.current = self.active / "current"
        self.state = root / "state"
        self.status_file = self.state / "status.json"
        self.stub = root / "stub"
        self.proc = root / "proc"
        self.log = root / "supervisor.log"
        self.procs: list[subprocess.Popen] = []
        self.supervisor: subprocess.Popen | None = None
        bin_dir = root / "bin"
        for directory in (self.config.parent, self.pki, self.stub, self.proc, bin_dir):
            directory.mkdir()
        (bin_dir / "frps").write_text(STUB)
        (bin_dir / "frps").chmod(0o755)
        (bin_dir / "frps-policy").write_text(POLICY_STUB.format(python=sys.executable))
        (bin_dir / "frps-policy").chmod(0o755)
        # Not the fixed default: tests run side by side.
        self.policy_port = _free_port()
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FRPS_CONFIG": str(self.config),
            "FRPS_PKI_DIR": str(self.pki),
            "FRPS_ACTIVE_DIR": str(self.active),
            "FRPS_STATE_DIR": str(self.state),
            "STUB_DIR": str(self.stub),
            # One poll an hour, so a test of the start sees the start alone; the tests of
            # the loop poll every second (see _polling).
            "FRPS_POLL_SECONDS": "3600",
            # su-exec off: without root, frps, its plugin and the requests to its dashboard
            # and to the plugin run as the test's user.
            "FRPS_USER": "",
            "FRPS_FETCH_USER": "",
            "FRPS_POLICY_USER": "",
            "FRPS_POLICY_PORT": str(self.policy_port),
            # Where the supervisor looks for processes of the user of frps: never the real
            # /proc, whose processes of the test's user it would KILL.
            "FRPS_PROC_ROOT": str(self.proc),
        }

    def write_input(self, toml: str | None = None, pems: dict[str, bytes] | None = None):
        self.config.write_text(_toml(self.pki) if toml is None else toml, encoding="utf-8")
        for name in PEMS:
            (self.pki / name).write_bytes({**self.pems, **(pems or {})}[name])

    def replace_in_config(self, old: str, new: str):
        text = self.config.read_text()
        assert text.count(old) == 1, old
        self.config.write_text(text.replace(old, new))

    def run(self, *, frps: bool) -> dict:
        """Starts the supervisor; returns the status file once it is written and, with frps=True,
        once frps was started."""
        self.status_file.unlink(missing_ok=True)
        (self.stub / "calls").unlink(missing_ok=True)
        with self.log.open("ab") as log:
            proc = subprocess.Popen(
                ["/bin/sh", str(SCRIPT)],
                env=self.env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        self.procs.append(proc)
        self.supervisor = proc
        deadline = time.monotonic() + WAIT
        while not (self.status_file.exists() and (self.frps_runs() or not frps)):
            assert proc.poll() is None, f"supervisor exited ({proc.returncode}):\n{self._log()}"
            assert time.monotonic() < deadline, f"no status within {WAIT}s:\n{self._log()}"
            time.sleep(0.05)
        return json.loads(self.status_file.read_text())

    def stop(self):
        for proc in self.procs:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=30)
        self.procs.clear()

    def read(self) -> SupervisorStatus:
        status = read_supervisor_status(self.status_file)
        assert status.state not in ("missing", "unreadable"), self.status_file.read_text()
        return status

    def doc(self) -> dict:
        return json.loads(self.status_file.read_text())

    def wait_until(self, check, what: str, timeout: float = WAIT):
        """Polls check() until it holds; the supervisor has to stay up meanwhile."""
        deadline = time.monotonic() + timeout
        while not check():
            assert self.supervisor.poll() is None, (
                f"supervisor exited ({self.supervisor.returncode}):\n{self._log()}"
            )
            assert time.monotonic() < deadline, f"not {what} within {timeout}s:\n{self._log()}"
            time.sleep(0.05)

    def wait_state(self, state: str, timeout: float = WAIT) -> SupervisorStatus:
        self.wait_until(lambda: self.read().state == state, state, timeout)
        return self.read()

    def wait_events(self, count: int, timeout: float = WAIT) -> SupervisorStatus:
        self.wait_until(lambda: len(self.read().events) >= count, f"{count} events", timeout)
        return self.read()

    def wait_polls(self, count: int = 3):
        """Returns once count more polls wrote the status: each one a new heartbeat, as the
        loop polls once a second at the most."""
        seen = {self.doc()["heartbeat"]}

        def polled() -> bool:
            seen.add(self.doc()["heartbeat"])
            return len(seen) > count

        self.wait_until(polled, f"{count} polls", WAIT + 2 * count)

    def calls(self) -> list[str]:
        calls = self.stub / "calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def frps_runs(self) -> bool:
        return any(call.startswith("-c ") for call in self.calls())

    def runs(self) -> int:
        return self.calls().count(f"-c {self.current}/frps.toml")

    def ran(self) -> list[str]:
        """The sha256 of the file each frps run was started with."""
        ran = self.stub / "ran"
        return ran.read_text().split() if ran.exists() else []

    def pids(self) -> list[int]:
        """The frps runs that stayed up, oldest first."""
        pids = self.stub / "pids"
        return [int(pid) for pid in pids.read_text().split()] if pids.exists() else []

    def copy_of(self, toml: str) -> str:
        """The copy the supervisor makes of toml: its TLS paths pointed at current/, the block
        of the plugin appended."""
        return toml.replace(f'"{self.pki}/', f'"{self.current}/') + _plugin_block(self.policy_port)

    def policy_calls(self) -> list[str]:
        """The arguments of each start of the plugin that came to serve."""
        calls = self.stub / "policy-calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def policy_pids(self) -> list[int]:
        """The plugins that came to serve, oldest first."""
        pids = self.stub / "policy-pids"
        return [int(pid) for pid in pids.read_text().split()] if pids.exists() else []

    def health(self) -> int:
        return self.once("health").returncode

    def once(self, *args: str) -> subprocess.CompletedProcess:
        """Runs the script to its end, in a session the teardown kills should it not end."""
        proc = subprocess.Popen(
            ["/bin/sh", str(SCRIPT), *args],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.procs.append(proc)
        out, err = proc.communicate(timeout=WAIT)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    def _log(self) -> str:
        return self.log.read_text() if self.log.exists() else ""


@pytest.fixture()
def box(tmp_path, pems):
    box = Box(tmp_path, pems)
    yield box
    box.stop()


def _events(status: SupervisorStatus) -> list[tuple]:
    return [(e.seq, e.event, e.reason, e.token_changed) for e in status.events]


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _skip_as_root():
    if os.geteuid() == 0:
        pytest.skip("root reads a file without read permission")


TABLE = "[transport.tls]\n"


# Every field the generator writes, extra_config with a value of each allowed type.
FULL = {
    "vhost_https_port": 8443,
    "subdomain_host": "example.net",
    "max_ports_per_client": 8,
    "dashboard_port": 7500,
    "dashboard_user": "admin-\u00fc",
    "dashboard_password": "d" * 24,
}


EXTRA = {
    "transport.maxPoolCount": 5,
    "transport.tcpMux": True,
    "transport.tcpMuxKeepaliveInterval": 30,
    "transport.heartbeatTimeout": -1,
    "transport.tcpKeepalive": 7200,
    "userConnTimeout": 10,
    "log.level": "info",
    "log.maxDays": 3,
}


def _edit_copy(old: str, new: str):
    def change(box: Box):
        copy = box.current / "frps.toml"
        text = copy.read_text()
        assert text.count(old) == 1, old
        copy.write_text(text.replace(old, new))

    return change


# Changes to the copy in current/ after the supervisor took it over: one that passes the check
# of frps.toml, one that does not, and one of a PEM file, which that check does not read.
COPY_CHANGES = {
    "another token": _edit_copy(f'"{TOKEN}"', f'"{NEW_TOKEN}"'),
    "TLS not forced": _edit_copy("force = true", "force = false"),
    "ca.crt of another CA": lambda box: (box.current / "ca.crt").write_bytes(box.pems["other.crt"]),
}


def _polling(box: Box, *, valid: bool = True, **env: str) -> dict:
    """Starts a supervisor that polls every second, from a valid input or from none."""
    box.env.update({"FRPS_POLL_SECONDS": "1", **env})
    if valid:
        box.write_input()
    return box.run(frps=valid)


def _alive(pid: int) -> bool:
    """Whether the process exists, a zombie included (a child nobody has waited for)."""
    return Path(f"/proc/{pid}").exists()


def _session(sid: int) -> list[str]:
    """/proc/<pid>/stat of every process in the session; Box starts each supervisor in one of
    its own, and only a process that calls setsid leaves it."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            line = (entry / "stat").read_text()
        except OSError:
            continue
        # pid (comm) state ppid pgrp session …; comm may hold spaces and parentheses.
        if int(line.rsplit(")", 1)[1].split()[3]) == sid:
            found.append(line)
    return found


def _wait_gone(sid: int):
    deadline = time.monotonic() + WAIT
    while left := _session(sid):
        assert time.monotonic() < deadline, f"still running:\n{''.join(left)}"
        time.sleep(0.05)


def _verify_then_run(box: Box) -> list[str]:
    return [f"verify -c {box.active}/next/frps.toml", f"-c {box.current}/frps.toml"]


STARTED = (1, "started", "none", False)


PROXY_TYPES = ("stcp", "https", "tcp", "udp")


DASHBOARD_USER = "admin-\u00fc"


# What a shell or curl's config would make something else of, were it not passed on as it is.
DASHBOARD_PASSWORD = f"pw:$HOME `id` # {uuid.uuid4().hex}"


def _answer(proxy_type: str) -> bytes:
    return f'{{"proxies": [{{"name": "srv1.{proxy_type}", "status": "online"}}]}}\n'.encode()


class Dashboard:
    """Stands in for the dashboard of frps on 127.0.0.1: answers GET /api/proxy/<type> with
    answers[type] (status, body, whether with a Content-Length), or, while hang is set, holds
    the request until the test ends. Notes every request with its Authorization header and,
    while it is open, every process with the password on its command line (leaks), next to
    the number of times a process asking the dashboard was seen at all (clients)."""

    def __init__(self):
        self.answers = {t: (200, _answer(t), True) for t in PROXY_TYPES}
        self.hang = False
        self.held = 0
        self.requests: list[tuple[str, str | None]] = []
        self.leaks: list[str] = []
        self.clients = 0
        self.release = threading.Event()
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                dashboard._serve(self)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _serve(self, request: BaseHTTPRequestHandler):
        self._scan()
        self.requests.append((request.path, request.headers.get("Authorization")))
        if self.hang:
            self.held += 1
            self.release.wait()
            return
        status, body, length = self.answers.get(request.path.rsplit("/", 1)[-1], (404, b"", True))
        request.send_response(status)
        if length:
            request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        # Without a length, the end of the connection ends the body (HTTP/1.0).
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            request.wfile.write(body)

    def _scan(self):
        password, asking = DASHBOARD_PASSWORD.encode(), f":{self.port}/api/proxy/".encode()
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                line = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if password in line:
                self.leaks.append(line.replace(b"\0", b" ").decode(errors="replace"))
            if asking in line:
                self.clients += 1

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def dashboard():
    dashboard = Dashboard()
    yield dashboard
    dashboard.close()


def _dashboard_toml(box: Box, dashboard: Dashboard) -> str:
    return _toml(
        box.pki,
        dashboard_port=dashboard.port,
        dashboard_user=DASHBOARD_USER,
        dashboard_password=DASHBOARD_PASSWORD,
    )


def _with_dashboard(box: Box, dashboard: Dashboard, timeout: float = 3 * WAIT, **env: str):
    """A supervisor that polls every second, frps running with webServer on the dashboard;
    returns once the four proxy lists are there."""
    box.write_input(_dashboard_toml(box, dashboard))
    box.env.update({"FRPS_POLL_SECONDS": "1", **env})
    box.run(frps=True)
    try:
        box.wait_until(
            lambda: len(_proxy_files(box)) == len(PROXY_TYPES), "the proxy lists", timeout
        )
    except AssertionError as err:
        # The supervisor log alone does not say whether a poll ever reached the dashboard (R-1293):
        # no request means the supervisor or curl, requests without lists mean the answers.
        raise AssertionError(
            f"{err}\ndashboard requests seen: {[path for path, _ in dashboard.requests]}"
            f"\nlists present: {sorted(_proxy_files(box))}"
        ) from err


def _proxy_files(box: Box) -> dict[str, bytes]:
    """The proxy lists in the state directory, by type."""
    found = {}
    for proxy_type in PROXY_TYPES:
        with contextlib.suppress(FileNotFoundError):
            found[proxy_type] = (box.state / f"proxy-{proxy_type}.json").read_bytes()
    return found


def _without_plugin_checks(box: Box, record: str) -> list[str]:
    """The lines of a record of curl calls but those of the checks of the plugin, each asking
    its /healthz without credentials (test_frps_supervisor_policy.py)."""
    # Any port: _free_port() lets go of its port, so the stub of the dashboard can get the very
    # number of box.policy_port, and the supervisor then moves the plugin one port up (R-1357).
    health = re.compile(r" --output /dev/null http://127\.0\.0\.1:\d+/healthz$")
    return [line for line in record.splitlines() if not health.search(line)]


SU_EXEC = """#!/bin/sh
# Stands in for su-exec: records the user and the command, and runs frps or curl as it is,
# nothing else, the user in SU_EXEC_USER.
printf '%s\\n' "$*" >> "$STUB_DIR/su-exec"
case $2 in frps | curl) ;; *) exit 0 ;; esac
SU_EXEC_USER=$1
export SU_EXEC_USER
shift
exec "$@"
"""


def _as_user(box: Box):
    """frps as the test's own user, through a stub su-exec; the processes of that user the
    supervisor sees are those in box.proc alone."""
    su_exec = box.root / "bin" / "su-exec"
    su_exec.write_text(SU_EXEC)
    su_exec.chmod(0o755)
    box.env["FRPS_USER"] = pwd.getpwuid(os.getuid()).pw_name


def _frps_user() -> tuple[str, int]:
    """Name and UID of the user the image creates for frps."""
    dockerfile = (FRPS_DIR / "Dockerfile").read_text()
    found = re.search(r"\badduser\b.* -u (\d+) .*-G \w+ (\w+)", dockerfile)
    assert found, dockerfile
    return found[2], int(found[1])


def _fetch_user() -> tuple[str, int]:
    """Name and UID of the user the requests to the dashboard run as by default, as the image
    creates it."""
    default = re.search(
        r'^FRPS_FETCH_USER="\$\{FRPS_FETCH_USER-(\S+)\}"$', SCRIPT.read_text(), re.MULTILINE
    )
    assert default, "no default for FRPS_FETCH_USER"
    dockerfile = (FRPS_DIR / "Dockerfile").read_text()
    name = re.escape(default[1])
    found = re.search(rf"\badduser\b.* -u (\d+) -G {name} {name}(?: |$)", dockerfile, re.MULTILINE)
    assert found, dockerfile
    return default[1], int(found[1])


def _bases() -> list[str]:
    """The image of each FROM in the Dockerfile, without the name of its stage."""
    bases = re.findall(r"^FROM (\S+)", (FRPS_DIR / "Dockerfile").read_text(), re.MULTILINE)
    assert bases, "no FROM in the frps Dockerfile"
    return bases


def _image() -> tuple[str, str, list[str]]:
    """Base image of the last stage, the script's place in the image and the entrypoint, as in
    the Dockerfile."""
    dockerfile = (FRPS_DIR / "Dockerfile").read_text()
    target = re.search(r"^COPY apps/frps/frps-supervisor\.sh (\S+)$", dockerfile, re.MULTILINE)
    entrypoint = re.search(r"^ENTRYPOINT (\[.*\])$", dockerfile, re.MULTILINE)
    assert target and entrypoint, dockerfile
    return _bases()[-1], target[1], json.loads(entrypoint[1])


def _compose_frps() -> dict:
    """The frps service of docker-compose.yml."""
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["frps"]


def _security_args(frps: dict) -> list[str]:
    """docker run arguments for the capabilities, security options and sysctls compose gives
    frps."""
    args = [arg for cap in frps["cap_drop"] for arg in ("--cap-drop", cap)]
    args += [arg for cap in frps["cap_add"] for arg in ("--cap-add", cap)]
    args += [arg for option in frps.get("security_opt", []) for arg in ("--security-opt", option)]
    sysctls = frps.get("sysctls", {}).items()
    args += [arg for key, value in sysctls for arg in ("--sysctl", f"{key}={value}")]
    return args


def _built_frps_image():
    """Builds the image of apps/frps/Dockerfile from the repository root, as compose and the
    workflows do, yields (docker, tag) and removes the image again; skips when Docker or one of
    the pinned base images is not at hand."""
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not available")
    for base in _bases():
        if subprocess.run([docker, "image", "inspect", base], capture_output=True).returncode != 0:
            pytest.skip(f"no docker daemon or {base} not present locally")
    tag = f"adminhelper-test/frps-supervisor:{uuid.uuid4().hex[:12]}"
    build = subprocess.run(
        [docker, "build", "-q", "-t", tag, "-f", str(FRPS_DIR / "Dockerfile"), str(REPO_ROOT)],
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr
    try:
        yield docker, tag
    finally:
        subprocess.run([docker, "image", "rm", "-f", tag], capture_output=True)


STATE_DIR = "/var/lib/frps-state"


ACTIVE_DIR = "/var/lib/frps-active"


# Name, state, pid and UID of every process, one line each.
_PROCESSES = r"""for status in /proc/[0-9]*/status; do
    awk '/^(Name|State|Pid|Uid):/ { printf "%s ", $2 } END { print "" }' "$status" 2>/dev/null
done"""


class Container:
    """A container of the frps image as compose runs it (capabilities, security options,
    sysctls): its input bind-mounted read-only from the test's directory, the state and the
    working directory in volumes of its own."""

    def __init__(self, docker: str, root: Path, entrypoint: list[str]):
        self.docker = docker
        self.name = f"frps-supervisor-test-{uuid.uuid4().hex[:12]}"
        self.frp, self.pki, self.probe = root / "frp", root / "pki", root / "probe"
        self.status_copy = root / "status.json"
        self.volumes = {STATE_DIR: f"{self.name}-state", ACTIVE_DIR: f"{self.name}-active"}
        self.health = [docker, "exec", self.name, *entrypoint, "health"]

    def exec(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [self.docker, "exec", self.name, *args], capture_output=True, text=True
        )

    def logs(self) -> str:
        return subprocess.run(
            [self.docker, "logs", self.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ).stdout

    def read(self) -> SupervisorStatus:
        """The status file through the server's reader; missing while there is none."""
        result = self.exec("cat", f"{STATE_DIR}/status.json")
        if result.returncode != 0:
            return SupervisorStatus(state="missing")
        self.status_copy.write_text(result.stdout)
        return read_supervisor_status(self.status_copy)

    def frps(self) -> dict[str, str]:
        """Identity and capabilities of the running frps, from its /proc status."""
        result = self.exec("sh", "-c", 'cat "/proc/$(pidof frps)/status"')
        assert result.returncode == 0, result.stderr
        fields = dict(line.split(":", 1) for line in result.stdout.splitlines() if ":" in line)
        keys = ("Uid", "Gid", "CapPrm", "CapEff", "NoNewPrivs")
        return {key: " ".join(fields[key].split()) for key in keys}

    def processes(self, uid: int) -> list[tuple[str, str, int]]:
        """(name, state, pid) of every process of uid, zombies included, from /proc: busybox
        ps leaves out those it cannot read."""
        result = self.exec("sh", "-c", _PROCESSES)
        found = []
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) == 4 and fields[3] == str(uid):
                name, state, pid, _ = fields
                found.append((name, state, int(pid)))
        return sorted(found)

    def owner(self, pid: int) -> str:
        """uid:gid of the entries in /proc/<pid>, as of its status file: /proc/<pid> itself
        always goes to the process's user."""
        result = self.exec("stat", "-c", "%u:%g", f"/proc/{pid}/status")
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def stop(self) -> str:
        """docker stop within the grace period compose gives frps; returns the exit code."""
        grace = _compose_frps()["stop_grace_period"].removesuffix("s")
        subprocess.run(
            [self.docker, "stop", "-t", grace, self.name], check=True, capture_output=True
        )
        inspect = [self.docker, "inspect", "--format", "{{.State.ExitCode}}", self.name]
        return subprocess.run(inspect, capture_output=True, text=True).stdout.strip()

    def wait_until(self, check, what: str):
        deadline = time.monotonic() + WAIT * 3
        while not check():
            assert time.monotonic() < deadline, f"not {what}:\n{self.logs()}"
            time.sleep(0.2)


@contextlib.contextmanager
def _container(image, root: Path, pems, toml: str, *, frps_bin: str | None = None, **env: str):
    """Runs the frps image (frps_image) on toml and the test's certificates. frps_bin, a
    script, stands in for frps."""
    docker, tag = image
    _, _, entrypoint = _image()
    box = Container(docker, root, entrypoint)
    for directory in (box.frp, box.pki):
        directory.mkdir()
    (box.frp / "frps.toml").write_text(toml, encoding="utf-8")
    for name in PEMS:
        (box.pki / name).write_bytes(pems[name])
    run = [docker, "run", "-d", "--name", box.name, "--network", "none"]
    run += _security_args(_compose_frps())
    run += ["-v", f"{box.frp}:/etc/frp:ro", "-v", f"{box.pki}:{_FRPS_CERT_DIR}:ro"]
    for target, volume in box.volumes.items():
        run += ["--mount", f"type=volume,src={volume},dst={target}"]
    if frps_bin is not None:
        # Run under the UID of frps, which has to read it.
        box.probe.mkdir()
        box.probe.chmod(0o755)
        (box.probe / "frps").write_text(frps_bin)
        (box.probe / "frps").chmod(0o755)
        run += ["-v", f"{box.probe}:/probe:ro", "-e", "FRPS_BIN=/probe/frps"]
    for key, value in env.items():
        run += ["-e", f"{key}={value}"]
    run.append(tag)
    try:
        subprocess.run(run, check=True, capture_output=True)
        yield box
    finally:
        subprocess.run([docker, "rm", "-f", box.name], capture_output=True)
        for volume in box.volumes.values():
            subprocess.run([docker, "volume", "rm", volume], capture_output=True)


STARTED_SUCCESSFULLY = "frps started successfully"
