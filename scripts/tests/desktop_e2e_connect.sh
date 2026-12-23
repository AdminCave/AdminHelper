#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# desktop_e2e_connect.sh — live desktop E2E: open a connection through the GUI to
# a REAL target container and verify the target received the connection. The
# desktop launches xfreerdp3, the browser and ssh in the OS terminal as an EXTERNAL
# process (not in the webview), so the assertion is the target container's log
# (like the tunnel test checks the frps log), not GUI state. SSH in the AdminHelper
# terminal (R-1069) the spec drives in the GUI itself; the sshd log counts its
# sign-ins too.
#
# This file covers the DIRECT SSH journey; web/rdp and the over-tunnel variants
# build on the same pattern. Shared boot/seed/teardown via lib_e2e_stack.sh.
# Run: bash scripts/tests/desktop_e2e_connect.sh

# shellcheck disable=SC2015
set -uo pipefail

# shellcheck source=scripts/tests/lib_e2e_stack.sh
. "$(cd "$(dirname "$0")" && pwd)/lib_e2e_stack.sh"

E2E_DIR="$E2E_REPO_ROOT/apps/desktop/e2e"
# Digest-pinned like docker-compose.yml — a latest/tagless upstream push must not
# turn the suite red without an AdminHelper defect (6.136).
SSH_IMAGE="lscr.io/linuxserver/openssh-server:latest@sha256:67d4c3a1402179a6579aa217a38b52ced557eb8a0c17a8e32fe986a4549fdee4"

PASS=0
FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

TARGETS=()
TARGETS_WATCH=""
cleanup_targets() {
    [ -n "$TARGETS_WATCH" ] && kill "$TARGETS_WATCH" 2>/dev/null
    for c in "${TARGETS[@]:-}"; do [ -n "$c" ] && docker rm -f "$c" >/dev/null 2>&1; done
}

wait_log() {  # container pattern timeout — readiness via the log, so we don't
    # pollute the target with a host-side probe (which would look like a client).
    # In a variable first: under pipefail "grep -q" stopping at its match would SIGPIPE
    # docker logs and the pipeline would report failure.
    local log
    for _ in $(seq 1 "$3"); do
        log=$(docker logs "$1" 2>&1)
        grep -qE "$2" <<<"$log" && return 0
        sleep 1
    done
    return 1
}

# The RDP client is spawned by the app and connects a moment AFTER the GUI spec
# returns — a one-shot grep races it (SSH/web land earlier and were never
# flaky). Poll the container log instead of asserting once.
wait_rdp_log() {  # container timeout
    local xrdp_log ctr_log
    for _ in $(seq 1 "$2"); do
        # In a variable first: under pipefail a "grep -q" that stops at its match gives the
        # producer in front of it a SIGPIPE, and the match would not count.
        xrdp_log=$(docker exec "$1" sh -c 'cat /var/log/xrdp.log /var/log/xrdp-sesman.log 2>/dev/null' 2>/dev/null)
        grep -qiE "connect|incoming|login|session|TLS" <<<"$xrdp_log" && return 0
        ctr_log=$(docker logs "$1" 2>&1)
        grep -qiE "connect|incoming" <<<"$ctr_log" && return 0
        sleep 1
    done
    return 1
}

# ssh_clients <container> [pattern] — the SSH clients the target saw, as client ends
# (address and port) on the lines sshd logs once a client spoke SSH: [preauth] before
# a sign-in, "Accepted" and "Disconnected from" after one. With a pattern, only the
# ends on its lines ('Accepted ': the clients that signed in). From
# desktop_e2e_workspaces.sh, checked there against the OpenSSH of the pinned image.
ssh_clients() {
    docker logs "$1" 2>&1 \
        | grep -E "${2:-\[preauth\]|Accepted |Disconnected from }" \
        | grep -oE '[[:digit:]]+(\.[[:digit:]]+){3} port [[:digit:]]+' \
        | sort -u | grep -c .
}

# ssh would check the user's own known_hosts (ssh takes the home of the passwd entry,
# not $HOME), and the target makes a new host key on each start: a key an earlier run
# left for its address would end the sign-in with "REMOTE HOST IDENTIFICATION HAS
# CHANGED", and removing it would drop a key the user pinned on a dev box. So the ssh
# shim below gives every ssh of the run a known_hosts of its own, empty at the start;
# the user's entry for the address is compared before and after.
E2E_SSH_HOST="[127.0.0.1]:2222"
user_host_key() { ssh-keygen -F "$E2E_SSH_HOST" 2>/dev/null || true; }

e2e_require ssh ssh-keygen node xvfb-run WebKitWebDriver tauri-driver dbus-run-session dbus-send gnome-keyring-daemon docker
( cd "$E2E_REPO_ROOT/apps/desktop/src-tauri" && cargo tauri --version >/dev/null 2>&1 ) \
    || { echo "SKIP: tauri-cli (cargo tauri) not available"; exit 75; }
e2e_npm_ready "$E2E_REPO_ROOT/apps/desktop/ui" "$E2E_DIR" || exit 1

e2e_init false
# Chain target cleanup in front of the lib's compose teardown (don't replace it).
trap 'cleanup_targets; e2e_teardown' EXIT
e2e_up gateway && ok "gateway live on :$E2E_HTTPS_PORT" || { bad "gateway never came up"; exit 1; }

TOKEN=$(e2e_admin_token)
[ -n "$TOKEN" ] && ok "admin login" || { bad "admin login failed"; exit 1; }
e2e_api "$TOKEN" server e2e-server e2e.local >/dev/null || { bad "seed server"; exit 1; }

# ── SSH target + a direct SSH connection ─────────────────────────────────────
SSH_C="ah-e2e-ssh-$$"
docker run -d --name "$SSH_C" -p 127.0.0.1:2222:2222 \
    -e PASSWORD_ACCESS=true -e USER_NAME=e2e -e USER_PASSWORD=e2e -e LOG_STDOUT=true \
    "$SSH_IMAGE" >/dev/null || { echo "[e2e] SSH target ($SSH_C) failed to start — is 127.0.0.1:2222 in use? (4.126)" >&2; exit 1; }
TARGETS+=("$SSH_C")
wait_log "$SSH_C" "listening on port 2222" 40 && ok "SSH target listening on :2222" || { bad "SSH target never came up"; docker logs --tail 20 "$SSH_C"; exit 1; }
e2e_api "$TOKEN" connection ssh-direct ssh 127.0.0.1 2222 e2e >/dev/null && ok "seeded direct SSH connection" || { bad "seed SSH connection"; exit 1; }

# ── Web target (nginx) + a direct Web connection ─────────────────────────────
WEB_C="ah-e2e-web-$$"
docker run -d --name "$WEB_C" -p 127.0.0.1:8080:80 nginx:alpine >/dev/null || { echo "[e2e] web target ($WEB_C) failed to start — is 127.0.0.1:8080 in use? (4.126)" >&2; exit 1; }
TARGETS+=("$WEB_C")
wait_log "$WEB_C" "worker process" 30 && ok "Web target listening on :8080" || { bad "Web target never came up"; docker logs --tail 20 "$WEB_C"; exit 1; }
e2e_api "$TOKEN" web-connection web-direct "http://127.0.0.1:8080" >/dev/null && ok "seeded direct Web connection" || { bad "seed Web connection"; exit 1; }

# ── RDP target (xrdp) + a direct RDP connection ──────────────────────────────
RDP_C="ah-e2e-rdp-$$"
docker run -d --name "$RDP_C" -p 127.0.0.1:3389:3389 danielguerra/ubuntu-xrdp@sha256:1a00da32f4e486f2f5fd8f656fc23bb235987c219153a587894469cad300b12d >/dev/null || { echo "[e2e] RDP target ($RDP_C) failed to start — is 127.0.0.1:3389 in use? (4.126)" >&2; exit 1; }
TARGETS+=("$RDP_C")
wait_log "$RDP_C" "xrdp entered RUNNING state" 60 && { sleep 3; ok "RDP target (xrdp) up on :3389"; } || { bad "RDP target never came up"; docker logs --tail 20 "$RDP_C"; exit 1; }
e2e_api "$TOKEN" connection rdp-direct rdp 127.0.0.1 3389 e2e >/dev/null && ok "seeded direct RDP connection" || { bad "seed RDP connection"; exit 1; }

# ── RDP target with the graphics pipeline + the connection the AdminHelper tab opens ──
# xrdp 0.10 of desktop_e2e_rdp_embedded.sh: the tab (R-1098) draws what the graphics pipeline
# sends, and its session is a bare xterm, so a typed command leaves a file to look for.
GFX_C="ah-e2e-rdp-gfx-$$"
docker build -q -t ah-xrdp-gfx:e2e "$_E2E_LIB_DIR/xrdp-gfx" >/dev/null \
    || { bad "xrdp-gfx image build"; exit 1; }
docker run -d --init --name "$GFX_C" -p 127.0.0.1::3389 ah-xrdp-gfx:e2e >/dev/null \
    || { bad "xrdp-gfx target start"; exit 1; }
TARGETS+=("$GFX_C")
wait_log "$GFX_C" '^xrdp-gfx: ready$' 60 || { bad "xrdp-gfx target never came up"; docker logs --tail 20 "$GFX_C"; exit 1; }
GFX_PORT=$(docker port "$GFX_C" 3389/tcp); GFX_PORT=${GFX_PORT##*:}
[[ $GFX_PORT =~ ^[0123456789]+$ ]] && ok "RDP target with the graphics pipeline up on :$GFX_PORT" \
    || { bad "no port of the xrdp-gfx target"; exit 1; }
e2e_api "$TOKEN" connection-pinned rdp-embedded rdp 127.0.0.1 "$GFX_PORT" e2e >/dev/null && ok "seeded RDP connection for the tab" || { bad "seed RDP connection for the tab"; exit 1; }

# xdg-open shim: the desktop's open::that(url) resolves "xdg-open" via PATH. This
# shim fetches the URL so the nginx access log proves the right URL was opened
# (headless has no real browser to do it).
SHIM_DIR="$E2E_WORK/bin"; mkdir -p "$SHIM_DIR"
AH_XDG_LOG="$E2E_WORK/xdg-open.log"; export AH_XDG_LOG
cat > "$SHIM_DIR/xdg-open" <<'SHIM'
#!/bin/sh
echo "$1" >> "$AH_XDG_LOG"
curl -s -m 5 "$1" >/dev/null 2>&1 || true
SHIM
chmod +x "$SHIM_DIR/xdg-open"

# ssh shim: the terminal, its SFTP channel and the OS terminal find "ssh" via PATH;
# the option comes first, and ssh keeps the first value it reads.
REAL_SSH=$(command -v ssh) || { bad "ssh not found"; exit 1; }
E2E_KNOWN_HOSTS="$E2E_WORK/known_hosts"; : > "$E2E_KNOWN_HOSTS"
printf '#!/bin/bash\nexec %q -o %q "$@"\n' "$REAL_SSH" "UserKnownHostsFile=$E2E_KNOWN_HOSTS" > "$SHIM_DIR/ssh"
chmod +x "$SHIM_DIR/ssh"
USER_HOST_KEY_BEFORE=$(user_host_key)

XDG_DATA_HOME="$E2E_WORK/xdg-data"; export XDG_DATA_HOME
mkdir -p "$XDG_DATA_HOME/com.admincave.adminhelper"
echo '{"mode": "server", "allowSelfSignedCerts": true}' > "$XDG_DATA_HOME/com.admincave.adminhelper/settings.json"

# The RDP tab draws xrdp's own screen before the session of e2e is up, and keys typed then
# are lost: the spec waits for marks this watcher sets from the container, "session" once
# xrdp logged the session on, "key" once the typed command made its file.
AH_RDP_MARKS="$E2E_WORK/rdp-marks"; mkdir -p "$AH_RDP_MARKS"; export AH_RDP_MARKS
(
    for _ in $(seq 1 1200); do
        # In a variable first: under pipefail a "grep -q" that stops at its match gives the "cat" in
        # front of it a SIGPIPE, and the mark would come late or never.
        if [ ! -f "$AH_RDP_MARKS/session" ]; then
            xrdp_log=$(docker exec "$GFX_C" cat /var/log/xrdp.log 2>/dev/null)
            if grep -Eq 'session is available on display [[:digit:]]+ for user e2e$' <<<"$xrdp_log"; then
                touch "$AH_RDP_MARKS/session"
            fi
        fi
        docker exec "$GFX_C" test -f /home/e2e/ahkey 2>/dev/null && { touch "$AH_RDP_MARKS/key"; break; }
        sleep 0.5
    done
) &
TARGETS_WATCH=$!

echo "[connect] driving the connect specs under xvfb..."
export AH_SERVER_URL="$E2E_SERVER_URL" AH_ADMIN_USER="admin" AH_ADMIN_PASS="$E2E_ADMIN_PW" E2E_DIR
export PATH="$SHIM_DIR:$PATH"  # the app inherits this -> open::that finds the xdg-open shim
dbus-run-session -- bash -c '
    e2e_keyring_start || exit 1
    cd "$E2E_DIR" && xvfb-run -a npx wdio run wdio.conf.js \
        --spec test/specs/ssh-connect.live.js \
        --spec test/specs/web-connect.live.js \
        --spec test/specs/rdp-connect.live.js \
        --spec test/specs/rdp-embedded.live.js
' && ok "connect GUI specs ran" || bad "connect GUI specs failed"

if ssh-keygen -F "$E2E_SSH_HOST" -f "$E2E_KNOWN_HOSTS" >/dev/null 2>&1; then
    ok "the run's own known_hosts holds the target's key"
else
    bad "the run's own known_hosts holds no key for $E2E_SSH_HOST: ssh went past the shim"
fi
if [ "$(user_host_key)" = "$USER_HOST_KEY_BEFORE" ]; then
    ok "the user's known_hosts entry for $E2E_SSH_HOST is unchanged"
else
    bad "the run changed the user's known_hosts entry for $E2E_SSH_HOST"
fi

# Verify from the target side: sshd saw the three clients of the SSH spec. The
# AdminHelper terminal signed in twice (start and reconnect: two "Accepted" ends);
# the OS terminal's ssh never signs in and leaves its [preauth] line once it ends
# with the X server above. The desktop reaches the published port via the docker
# bridge, so it appears with an IPv4 source — distinct from the image's own
# loopback (::1) self-test. Polled — the log can lag on a loaded box (6.137).
ssh_ok=0 ssh_in=0 ssh_all=0
for _ in $(seq 1 20); do
    ssh_in=$(ssh_clients "$SSH_C" 'Accepted ')
    ssh_all=$(ssh_clients "$SSH_C")
    [ "$ssh_in" = 2 ] && [ "$ssh_all" = 3 ] && { ssh_ok=1; break; }
    sleep 1
done
if [ "$ssh_ok" = 1 ]; then
    ok "sshd logged both sign-ins of the AdminHelper terminal and the OS terminal's client (direct)"
else
    bad "sshd saw $ssh_in sign-ins and $ssh_all clients, expected 2 and 3"
    docker logs --tail 25 "$SSH_C"
fi

# Web: nginx logged the fetch the desktop's open::that(url) triggered (via shim).
web_log=$(docker logs "$WEB_C" 2>&1)
if grep -qE "\"GET / HTTP" <<<"$web_log"; then
    ok "nginx logged the desktop's web fetch (direct)"
else
    bad "nginx saw no request from the desktop"
    echo "    xdg-open shim log:"; sed 's/^/    /' "$AH_XDG_LOG" 2>/dev/null
    docker logs --tail 15 "$WEB_C"
fi

# RDP: the xrdp server logged the desktop's incoming connection (xfreerdp3).
if wait_rdp_log "$RDP_C" 20; then
    ok "xrdp logged the desktop's RDP connection (direct)"
else
    bad "xrdp saw no connection from the desktop"
    docker exec "$RDP_C" sh -c 'tail -25 /var/log/xrdp.log 2>/dev/null' 2>/dev/null
    docker logs --tail 15 "$RDP_C"
fi

# RDP in the tab: xrdp signed e2e on, drew over the graphics pipeline, and the command the
# spec typed ran in the session's xterm. xrdp answers a wrong password with its own login
# screen, which takes keys and draws as well: only the log and the file tell them apart.
gfx_log=$(docker exec "$GFX_C" cat /var/log/xrdp.log 2>&1)
if grep -Eq 'session is available on display [[:digit:]]+ for user e2e$' <<<"$gfx_log" \
    && ! grep -q 'could not be authenticated' <<<"$gfx_log"; then
    ok "xrdp logged e2e on for the AdminHelper tab"
else
    bad "xrdp started no session for e2e from the AdminHelper tab"
fi
if grep -q 'egfx created' <<<"$gfx_log"; then
    ok "the tab's picture went over the graphics pipeline"
else
    bad "xrdp did not use the graphics pipeline for the tab"
fi
gfx_key=no
for _ in $(seq 1 10); do
    docker exec "$GFX_C" test -f /home/e2e/ahkey && { gfx_key=yes; break; }
    sleep 1
done
if [ "$gfx_key" = yes ]; then
    ok "the keys typed in the tab ran a command in the remote session"
else
    bad "the command typed in the tab never ran in the remote session"
fi
[ "$FAIL" -eq 0 ] || { echo "[connect] xrdp.log of the graphics target:"; printf '%s\n' "$gfx_log" | tail -n 40; }

echo ""
echo "desktop_e2e_connect: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
