#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# sse_push_e2e.sh — live E2E for the SSE push infrastructure: cross-instance
# Redis fan-out over real HTTP/SSE.
#
# This is the ONE path the server unit/integration tests cannot cover: that a
# notification raised on ONE worker reaches an SSE stream connected to ANOTHER
# worker. We boot TWO independent server processes (A:8081, B:8082) sharing one
# Postgres + Redis, then:
#
#   1. login against A                      -> JWT
#   2. subscribe (scope=all) against A
#   3. open the SSE stream against A         (registers on instance A only)
#   4. inject an event against B             (POST /api/internal/events)
#   5. expect A to receive the notification  (A <- Redis <- B = cross-instance)
#
# Two SEPARATE processes (not `uvicorn --workers 2`) make cross-instance
# DETERMINISTIC: Redis is the only path between them. Needs docker, plus the
# server venv (run.sh's: AH_VENV, default ~/.cache/ah-venv; override with
# VENV=...). SKIPs cleanly when docker is unavailable.
# Run: bash scripts/tests/sse_push_e2e.sh
set -euo pipefail

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "SKIP: docker not available"
  exit 75  # run.sh self-SKIP sentinel, not a green PASS (6.9)
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SERVER="$ROOT/apps/server"
VENV="${VENV:-${AH_VENV:-${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}/.cache/ah-venv}}"
PY="$VENV/bin"
# Build the venv on-demand instead of skipping — neither run.sh nor bootstrap_linux
# seeds it, so this cross-instance Redis fan-out path (the ONE thing unit tests can't
# cover) was systematically skipped on hydrated boxes. One-time ~1 min, then cached (6.70).
# The server's packages go in on every run, not only into a new venv: the venv is
# shared, monitoring and ca-issuer bring uvicorn but not PyJWT, bcrypt or redis, and
# part rest of the nightly run no longer has server-pytest to fill it (R-1338). A
# satisfied set costs seconds.
if [ ! -x "$PY/python" ]; then
  echo "[sse-e2e] creating venv at $VENV (one-time)..."
  python3 -m venv "$VENV" || { echo "SKIP: venv creation failed"; exit 75; }
fi
"$PY/pip" install -q -r "$SERVER/requirements.txt" \
  || { echo "SKIP: server packages could not be installed (no network?)"; exit 75; }

# Free host ports and a per-run suffix: a fixed 5433/6380/8081/8082 or fixed container names
# collided with a second run or a real stack on the same box.
free_port() {
  python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}
PG_PORT=$(free_port); REDIS_PORT=$(free_port); PORT_A=$(free_port); PORT_B=$(free_port)
export PORT_A PORT_B
PG_NAME="ah-sse-e2e-pg-$$"; REDIS_NAME="ah-sse-e2e-redis-$$"
export DATABASE_URL="postgresql+psycopg://adminhelper:adminhelper@localhost:$PG_PORT/adminhelper"
export REDIS_URL="redis://localhost:$REDIS_PORT/0"
export MONITOR_API_KEY="e2e-internal-key"
export SECRET_KEY="e2e-secret-key-not-for-production-32bytes"
export ADMIN_PASSWORD="e2e-admin-pw"
export MTLS_ENFORCE="false"
DATA_DIR="$(mktemp -d)"; export DATA_DIR  # separate assign: don't mask mktemp's exit (SC2155)
export WEB_CONCURRENCY="1"

PID_A=""; PID_B=""
cleanup() {
  [ -n "$PID_A" ] && kill "$PID_A" 2>/dev/null || true
  [ -n "$PID_B" ] && kill "$PID_B" 2>/dev/null || true
  docker rm -f "$PG_NAME" "$REDIS_NAME" >/dev/null 2>&1 || true
  rm -rf "$DATA_DIR" 2>/dev/null || true
}
trap cleanup EXIT

docker run -d --name "$PG_NAME" -e POSTGRES_USER=adminhelper -e POSTGRES_PASSWORD=adminhelper \
  -e POSTGRES_DB=adminhelper -p "127.0.0.1:$PG_PORT:5432" postgres:18-alpine >/dev/null
docker run -d --name "$REDIS_NAME" -p "127.0.0.1:$REDIS_PORT:6379" redis:8-alpine >/dev/null
echo "[stack] waiting for postgres..."
pg_ok=0
# Over TCP: the image's init server listens on the socket only, and alembic and
# uvicorn below connect through the published port.
for _ in $(seq 1 30); do docker exec "$PG_NAME" pg_isready -h 127.0.0.1 -U adminhelper >/dev/null 2>&1 && { pg_ok=1; break; }; sleep 1; done
# Abort loudly instead of falling into alembic/uvicorn against a dead DB (4.128).
[ "$pg_ok" = 1 ] || { echo "FAIL: postgres never became ready within 30s" >&2; exit 1; }

cd "$SERVER"
# From the source tree, not the image: the image copies apps/pycommon/ah_common next to app/,
# here it has to be on the path for alembic and both instances.
export PYTHONPATH="$ROOT/apps/pycommon${PYTHONPATH:+:$PYTHONPATH}"
echo "[stack] alembic upgrade head"
"$PY/alembic" upgrade head >/dev/null

# Up means an HTTP answer below 500: /api/auth/me answers 401 without a session, a 5xx is a broken
# instance and must not count as up.
wait_up() {
  local code
  for _ in $(seq 1 60); do
    code=$(curl -so /dev/null -w '%{http_code}' "http://127.0.0.1:$1/api/auth/me" 2>/dev/null) || true
    case "$code" in [1-4][0-9][0-9]) return 0 ;; esac
    sleep 0.5
  done
  echo "FAIL: the instance on port $1 never answered below 500 within 30s (last: ${code:-none})" >&2
  return 1
}

# Instance A first (it bootstraps the admin), then B, to avoid a startup race.
"$PY/uvicorn" app.main:app --host 127.0.0.1 --port "$PORT_A" >"$DATA_DIR/sse-e2e-a.log" 2>&1 & PID_A=$!
wait_up "$PORT_A" || exit 1
"$PY/uvicorn" app.main:app --host 127.0.0.1 --port "$PORT_B" >"$DATA_DIR/sse-e2e-b.log" 2>&1 & PID_B=$!
wait_up "$PORT_B" || exit 1
echo "[stack] both instances up"

"$PY/python" - <<'PYEOF'
import asyncio, os, sys
import httpx

A = f"http://127.0.0.1:{os.environ['PORT_A']}"
B = f"http://127.0.0.1:{os.environ['PORT_B']}"
KEY, PW = os.environ["MONITOR_API_KEY"], os.environ["ADMIN_PASSWORD"]


async def main() -> int:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"{A}/api/auth/login", json={"username": "admin", "password": PW})
        r.raise_for_status()
        token = r.json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        r = await c.put(f"{A}/api/users/me/notification-prefs", headers=auth, json={
            "email": None, "telegram_chat_id": None,
            "subscriptions": [{"scope_type": "all", "min_severity": "info", "enabled": True}]})
        r.raise_for_status()
        print("[e2e] logged in + subscribed (scope=all)")

    got = asyncio.Event()

    async def reader():
        async with httpx.AsyncClient(timeout=None) as sc:
            async with sc.stream("GET", f"{A}/api/notifications/stream",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "text/event-stream"}) as resp:
                print(f"[e2e] stream against A: HTTP {resp.status_code}")
                if resp.status_code != 200:
                    return
                async for line in resp.aiter_lines():
                    if line.startswith("event: notification"):
                        got.set(); return

    task = asyncio.create_task(reader())

    # No fixed settle time: the stream and its Redis subscription register at an unknown moment, and
    # an event published before that is lost. Inject once a second until A shows a frame, up to 30 s.
    rc = 1
    async with httpx.AsyncClient(timeout=10) as c:
        for attempt in range(1, 31):
            r = await c.post(f"{B}/api/internal/events", headers={"X-Internal-Key": KEY},
                             json={"event_type": "monitoring.check.transition", "severity": "critical",
                                   "category": "monitoring", "title": "E2E CPU critical"})
            r.raise_for_status()
            print(f"[e2e] event {attempt} injected on B -> {r.json()}")
            try:
                await asyncio.wait_for(got.wait(), timeout=1)
            except asyncio.TimeoutError:
                continue
            print("[e2e] PASS: A received the SSE notification after the event hit B (cross-instance fan-out)")
            rc = 0
            break
        else:
            print("[e2e] FAIL: no SSE frame on A within 30s")
    task.cancel()
    return rc


sys.exit(asyncio.run(main()))
PYEOF
echo "[stack] done"
