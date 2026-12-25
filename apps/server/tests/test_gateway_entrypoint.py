# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The gateway's entrypoint takes the checksum of the TLS material before nginx starts: material
renewed while nginx starts counts as a change, and the loop beside nginx reloads it.

The script runs on the host with its directory under /etc/nginx moved to a temporary one and with
stand-ins for nginx, which renews the material as it starts, and for cat, which reads the material
only once nginx has started, or after three seconds. A checksum taken beside nginx instead of
before it therefore always sees the renewed material."""

import os
import signal
import subprocess
import time
from pathlib import Path

_ENTRYPOINT = Path(__file__).resolve().parents[3] / "apps" / "gateway" / "docker-entrypoint.sh"
WAIT = 30.0
MATERIAL = ["gateway-fullchain.pem", "gateway-enroll-fullchain.pem", "gateway.key", "client-ca.pem"]

_NGINX = """#!/bin/sh
case "$1" in
    -t) exit 0 ;;
    -s) echo "$2" >> "$STATE/signals"; exit 0 ;;
esac
for f in "$CERTS"/*; do echo renewed > "$f"; done
touch "$STATE/started"
exec sleep 60
"""
_CAT = """#!/bin/sh
i=0
while [ ! -e "$STATE/started" ] && [ "$i" -lt 30 ]; do sleep 0.1; i=$((i + 1)); done
exec /bin/cat "$@"
"""


def test_material_renewed_while_nginx_starts_is_reloaded(tmp_path):
    certs, programs, state = (tmp_path / name for name in ("nginx/certs", "bin", "state"))
    for directory in (certs, programs, state):
        directory.mkdir(parents=True)
    for name in MATERIAL:
        (certs / name).write_text("first\n")
    for name, text in (("nginx", _NGINX), ("cat", _CAT)):
        (programs / name).write_text(text)
        (programs / name).chmod(0o755)
    original = _ENTRYPOINT.read_text()
    assert "/etc/nginx/certs" in original
    script = tmp_path / "entrypoint.sh"
    script.write_text(original.replace("/etc/nginx", str(tmp_path / "nginx")))

    log = tmp_path / "log"
    with log.open("w") as output:
        process = subprocess.Popen(
            ["sh", str(script)],
            env={
                "PATH": f"{programs}:{os.environ['PATH']}",
                "STATE": str(state),
                "CERTS": str(certs),
                "CERT_CHECK_INTERVAL": "1",
            },
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        signals = state / "signals"
        deadline = time.monotonic() + WAIT
        # On the content: the shell creates the file before echo writes to it.
        while not (signals.exists() and signals.read_text()):
            assert process.poll() is None, log.read_text()
            assert time.monotonic() < deadline, log.read_text()
            time.sleep(0.1)
        assert signals.read_text() == "reload\n"
    finally:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
