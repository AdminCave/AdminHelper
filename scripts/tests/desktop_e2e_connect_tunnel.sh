#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# desktop_e2e_connect_tunnel.sh — full end-to-end SSH OVER an FRP tunnel: the
# desktop opens an SSH connection that resolves through an STCP tunnel to a real
# sshd. Exercises the whole path: desktop frpc visitor → frps → agent frpc server
# → sshd. Verified at the (dedicated) sshd container.
#
# Combines: the tunnel-start machinery (frps + device enrollment + the desktop's
# auto-started visitor), the agent provision (writes the frpc server config), a
# real frpc running that config as the STCP server, and a real openssh target.
# Shared boot/seed/teardown via lib_e2e_stack.sh.
# Run: bash scripts/tests/desktop_e2e_connect_tunnel.sh

# shellcheck disable=SC2015
set -uo pipefail

# shellcheck source=scripts/tests/lib_e2e_stack.sh
. "$(cd "$(dirname "$0")" && pwd)/lib_e2e_stack.sh"

E2E_DIR="$E2E_REPO_ROOT/apps/desktop/e2e"
AGENT_BIN="$E2E_REPO_ROOT/apps/agent/bin/adminhelper-agent"
# Digest-pinned like docker-compose.yml — a latest/tagless upstream push must not
# turn the suite red without an AdminHelper defect (6.136).
SSH_IMAGE="lscr.io/linuxserver/openssh-server:latest@sha256:67d4c3a1402179a6579aa217a38b52ced557eb8a0c17a8e32fe986a4549fdee4"
FRPC_IMAGE="snowdreamtech/frpc:0.72.0-alpine"

PASS=0
FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

TARGETS=()
FRP_VOL=""
ID_VOL=""
RDP_WATCH=""
cleanup_extra() {
    [ -n "$RDP_WATCH" ] && kill "$RDP_WATCH" 2>/dev/null
    for c in "${TARGETS[@]:-}"; do [ -n "$c" ] && docker rm -f "$c" >/dev/null 2>&1; done
    [ -n "$FRP_VOL" ] && docker volume rm "$FRP_VOL" >/dev/null 2>&1
    [ -n "$ID_VOL" ] && docker volume rm "$ID_VOL" >/dev/null 2>&1
}
# In a variable first: under pipefail "grep -q" stopping at its match would SIGPIPE docker logs
# and the pipeline would report failure although the line is there (R-1522).
wait_log() {  # container pattern timeout
    local log
    for _ in $(seq 1 "$3"); do
        log=$(docker logs "$1" 2>&1)
        grep -qE "$2" <<<"$log" && return 0
        sleep 1
    done
    return 1
}

e2e_require node xvfb-run WebKitWebDriver tauri-driver dbus-run-session dbus-send gnome-keyring-daemon docker go
( cd "$E2E_REPO_ROOT/apps/desktop/src-tauri" && cargo tauri --version >/dev/null 2>&1 ) \
    || { echo "SKIP: tauri-cli (cargo tauri) not available"; exit 75; }
e2e_npm_ready "$E2E_REPO_ROOT/apps/desktop/ui" "$E2E_DIR" || exit 1

echo "[tun] building the linux agent..."
( cd "$E2E_REPO_ROOT/apps/agent" && make build-linux >/dev/null 2>&1 ) && [ -x "$AGENT_BIN" ] \
    && ok "agent built" || { bad "agent build failed"; exit 1; }

e2e_init false
trap 'cleanup_extra; e2e_teardown' EXIT
e2e_up gateway && ok "gateway live on :$E2E_HTTPS_PORT" || { bad "gateway never came up"; exit 1; }

TOKEN=$(e2e_admin_token)
[ -n "$TOKEN" ] && ok "admin login" || { bad "admin login failed"; exit 1; }
SERVER_ID=$(e2e_api "$TOKEN" server e2e-server e2e.local)    || { bad "seed server"; exit 1; }
CONFIG_ID=$(e2e_api "$TOKEN" config e2e-frps localhost 7000) || { bad "seed FRP config"; exit 1; }

# Dedicated SSH target (a clean log: any connection here came through the tunnel).
SSH_C="ah-e2e-tssh-$$"
# Listed before the start: docker creates the container even when publishing its port
# fails, and cleanup_extra removes only what is listed.
TARGETS+=("$SSH_C")
docker run -d --name "$SSH_C" -p 127.0.0.1:2222:2222 \
    -e PASSWORD_ACCESS=true -e USER_NAME=e2e -e USER_PASSWORD=e2e -e LOG_STDOUT=true \
    "$SSH_IMAGE" >/dev/null || { echo "[e2e] SSH target ($SSH_C) failed to start — is 127.0.0.1:2222 in use? (4.126)" >&2; exit 1; }
wait_log "$SSH_C" "listening on port 2222" 40 && ok "SSH target up on :2222" || { bad "SSH target never came up"; docker logs --tail 20 "$SSH_C"; exit 1; }

# An SSH connection + an STCP tunnel LINKED to it (local_port 2222 -> the SSH
# container; the desktop resolves the connection through this tunnel).
# The connection's own host/port is a DEAD placeholder (≠ the target's published
# port), so if the tunnel resolve didn't fire, a direct open would fail and the
# target log would stay empty — proving the verified connection went via the tunnel.
CONN_ID=$(e2e_api "$TOKEN" connection ssh-tunnel ssh 127.0.0.1 22 e2e) || { bad "seed connection"; exit 1; }
e2e_api "$TOKEN" tunnel-conn "$SERVER_ID" "$CONFIG_ID" e2e-ssh-tun 2222 ssh "$CONN_ID" >/dev/null \
    && ok "seeded SSH connection + linked STCP tunnel" || { bad "seed tunnel"; exit 1; }

# Dedicated Web target (nginx) + a Web connection + linked STCP tunnel.
WEB_C="ah-e2e-tweb-$$"
TARGETS+=("$WEB_C")  # before the start, as the SSH target's
docker run -d --name "$WEB_C" -p 127.0.0.1:8080:80 nginx:alpine >/dev/null || { echo "[e2e] web target ($WEB_C) failed to start — is 127.0.0.1:8080 in use? (4.126)" >&2; exit 1; }
wait_log "$WEB_C" "worker process" 30 && ok "Web target up on :8080" || { bad "Web target never came up"; docker logs --tail 20 "$WEB_C"; exit 1; }
WCONN_ID=$(e2e_api "$TOKEN" web-connection web-tunnel "http://127.0.0.1:9") || { bad "seed web connection"; exit 1; }
e2e_api "$TOKEN" tunnel-conn "$SERVER_ID" "$CONFIG_ID" e2e-web-tun 8080 web "$WCONN_ID" >/dev/null \
    && ok "seeded Web connection + linked STCP tunnel" || { bad "seed web tunnel"; exit 1; }

# Dedicated RDP target (xrdp) + an RDP connection + linked STCP tunnel.
RDP_C="ah-e2e-trdp-$$"
TARGETS+=("$RDP_C")  # before the start, as the SSH target's
docker run -d --name "$RDP_C" -p 127.0.0.1:3389:3389 danielguerra/ubuntu-xrdp@sha256:1a00da32f4e486f2f5fd8f656fc23bb235987c219153a587894469cad300b12d >/dev/null || { echo "[e2e] RDP target ($RDP_C) failed to start — is 127.0.0.1:3389 in use? (4.126)" >&2; exit 1; }
wait_log "$RDP_C" "xrdp entered RUNNING state" 60 && { sleep 3; ok "RDP target up on :3389"; } || { bad "RDP target never came up"; docker logs --tail 20 "$RDP_C"; exit 1; }
RCONN_ID=$(e2e_api "$TOKEN" connection rdp-tunnel rdp 127.0.0.1 39999 e2e) || { bad "seed rdp connection"; exit 1; }
e2e_api "$TOKEN" tunnel-conn "$SERVER_ID" "$CONFIG_ID" e2e-rdp-tun 3389 rdp "$RCONN_ID" >/dev/null \
    && ok "seeded RDP connection + linked STCP tunnel" || { bad "seed rdp tunnel"; exit 1; }

# xdg-open shim so the Web open's open::that(url) fetches the (tunnel-resolved) URL.
SHIM_DIR="$E2E_WORK/bin"; mkdir -p "$SHIM_DIR"
AH_XDG_LOG="$E2E_WORK/xdg-open.log"; export AH_XDG_LOG
cat > "$SHIM_DIR/xdg-open" <<'SHIM'
#!/bin/sh
echo "$1" >> "$AH_XDG_LOG"
curl -s -m 5 "$1" >/dev/null 2>&1 || true
SHIM
chmod +x "$SHIM_DIR/xdg-open"

# frps reads the frps.toml the config wrote into the shared volume. Built from apps/frps (the
# supervisor), so --build: a local image from an earlier run would be stale.
e2e_dc up -d --build frps >/dev/null 2>&1 && ok "frps started" || { bad "frps failed"; e2e_dc logs --tail 30 frps; exit 1; }

# Provision an agent WITH FRP -> writes /etc/frp/frpc.toml + tunnel PKI to a volume.
# Two volumes: /etc/frp (frpc.toml) and /etc/adminhelper (the enrolled mTLS
# identity the frpc.toml references for its TLS to frps) — both shared with the
# frpc container below.
FRP_VOL="ah-e2e-frp-$$"; ID_VOL="ah-e2e-id-$$"
docker volume create "$FRP_VOL" >/dev/null; docker volume create "$ID_VOL" >/dev/null
PTOK=$(e2e_api "$TOKEN" provision-token "$SERVER_ID")
printf '%s\n' "$PTOK" | docker run --rm -i --network host -v "$AGENT_BIN:/agent:ro" -v "$FRP_VOL:/etc/frp" -v "$ID_VOL:/etc/adminhelper" debian:bookworm-slim \
    sh -c "/agent provision --url 'https://localhost:$E2E_HTTPS_PORT' --token-stdin --server-id '$SERVER_ID' --insecure" \
    > "$E2E_WORK/agent-prov.log" 2>&1
grep -q "frpc.toml geschrieben" "$E2E_WORK/agent-prov.log" \
    && ok "agent wrote the frpc.toml (STCP server config)" \
    || { bad "agent did not write frpc.toml"; sed 's/^/    /' "$E2E_WORK/agent-prov.log"; exit 1; }

# Run that frpc config as the STCP SERVER (exposes the SSH container via frps).
FRPC_C="ah-e2e-frpc-$$"
TARGETS+=("$FRPC_C")  # before the start, as the SSH target's
# No `-c` arg: the snowdreamtech/frpc image already defaults to
# `frpc -c /etc/frp/frpc.toml`, and its su-exec entrypoint mangles extra args.
docker run -d --name "$FRPC_C" --network host -v "$FRP_VOL:/etc/frp" -v "$ID_VOL:/etc/adminhelper" \
    "$FRPC_IMAGE" >/dev/null || { echo "[e2e] frpc container ($FRPC_C) failed to start (4.126)" >&2; exit 1; }
# Poll for the frps registration instead of a fixed sleep — it can lag on a loaded box (6.137).
frps_ok=0
for _ in $(seq 1 15); do
    frps_log=$(e2e_dc logs frps 2>/dev/null)
    grep -qiE "new proxy|start proxy success|stcp" <<<"$frps_log" && { frps_ok=1; break; }
    sleep 1
done
if [ "$frps_ok" = 1 ]; then
    ok "agent frpc registered the STCP server with frps"
else
    bad "agent frpc did not register with frps"
    echo "    frpc log:"; docker logs --tail 15 "$FRPC_C" 2>&1 | sed 's/^/    /'
    echo "    frps log:"; e2e_dc logs --tail 15 frps 2>&1 | sed 's/^/    /'
fi

# Device enrollment token (redeemed by the app over the certless :8444 plane).
ENROLL_TOKEN=$(e2e_dc exec -T server python -m app.cli mint-enroll-token --username admin 2>/dev/null | tr -d '\r\n')
[ -n "$ENROLL_TOKEN" ] && ok "minted enrollment token" || { bad "could not mint enrollment token"; exit 1; }

XDG_DATA_HOME="$E2E_WORK/xdg-data"; export XDG_DATA_HOME
# xfreerdp keeps the certificates it has seen under the config home, and the RDP target makes a
# new one on each start: with a store an earlier run left behind, /cert:tofu refuses the target.
XDG_CONFIG_HOME="$E2E_WORK/xdg-config"; export XDG_CONFIG_HOME
mkdir -p "$XDG_CONFIG_HOME"
mkdir -p "$XDG_DATA_HOME/com.admincave.adminhelper"
echo '{"mode": "server", "allowSelfSignedCerts": true}' > "$XDG_DATA_HOME/com.admincave.adminhelper/settings.json"

# The spec waits for the mark this watcher sets once the session client the app started reached
# xrdp (e2e_rdp_shim).
e2e_rdp_shim "$SHIM_DIR"
AH_RDP_MARKS="$E2E_WORK/rdp-marks"; mkdir -p "$AH_RDP_MARKS"; export AH_RDP_MARKS
(
    for _ in $(seq 1 1200); do
        e2e_rdp_session_seen "$RDP_C" && { touch "$AH_RDP_MARKS/client"; break; }
        sleep 0.5
    done
) &
RDP_WATCH=$!

echo "[tun] driving enroll → login → tunnels → ssh/web/rdp-through-tunnel under xvfb..."
export AH_SERVER_URL="$E2E_SERVER_URL" AH_ADMIN_USER="admin" AH_ADMIN_PASS="$E2E_ADMIN_PW" \
       AH_ENROLL_TOKEN="$ENROLL_TOKEN" E2E_DIR
export PATH="$SHIM_DIR:$PATH"  # the app inherits this -> open::that finds the xdg-open shim
dbus-run-session -- bash -c '
    e2e_keyring_start || exit 1
    cd "$E2E_DIR" && xvfb-run -a npx wdio run wdio.conf.js --spec test/specs/tunnel-connect.live.js
' && ok "GUI: enrolled, tunnels connected, opened ssh/web/rdp over the tunnels" || bad "GUI tunnel-connect spec failed"

# Verify at each target that the connection traversed its tunnel.
# Poll for the sshd log line instead of a fixed sleep — it can lag on a loaded box (6.137).
ssh_ok=0
for _ in $(seq 1 10); do
    ssh_log=$(docker logs "$SSH_C" 2>&1 | grep -E "Connection (closed by|from|received)|Accepted")
    grep -qE "127\.|172\.|10\.|192\.168\." <<<"$ssh_log" && { ssh_ok=1; break; }
    sleep 1
done
if [ "$ssh_ok" = 1 ]; then
    ok "sshd logged the SSH connection over the tunnel"
else
    bad "sshd saw no tunneled connection"; docker logs --tail 25 "$SSH_C"
fi

web_log=$(docker logs "$WEB_C" 2>&1)
if grep -qE "\"GET / HTTP" <<<"$web_log"; then
    ok "nginx logged the Web fetch over the tunnel"
else
    bad "nginx saw no tunneled fetch"
    echo "    xdg-open shim log:"; sed 's/^/    /' "$AH_XDG_LOG" 2>/dev/null
    docker logs --tail 15 "$WEB_C"
fi

if e2e_rdp_session_seen "$RDP_C"; then
    ok "xrdp logged the RDP session client over the tunnel"
else
    bad "xrdp saw no RDP session client over the tunnel"
    docker exec "$RDP_C" sh -c 'tail -25 /var/log/xrdp.log 2>/dev/null' 2>/dev/null
fi

echo ""
echo "desktop_e2e_connect_tunnel: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
