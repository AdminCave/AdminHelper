#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# upgrade_path_test.sh — the path every existing installation takes, and the only
# one that was never tested before a release: PREVIOUS RELEASE -> THIS CHECKOUT.
#
# Until now the upgrade was tried exactly once per release, by hand, on Kevin's
# own server. Both services run `alembic upgrade head` at startup, so a migration
# that only works on an empty database, or one that drops data seeded by the older
# schema, is invisible to every test that starts from scratch.
#
#   1  resolve the last PUBLISHED release (anonymous GitHub API, no prereleases)
#   2  bring the stack up from that tag's own docker-compose.yml and
#      ghcr.io/admincave/adminhelper/*:<tag>, and seed it through the admin API
#      (server, FRP config, tunnel, monitoring checks with ignore lists and a
#      template: upgrade_exceptions.py), back it up with the release's own
#      scripts/backup.sh and dry-run the exception migration with the checkout's
#      monitoring image: the monitoring database must not change (a release that
#      already has the exceptions must leave nothing to move: R-1942)
#   3  swap in the images built from THIS checkout, restart, and assert the seeds
#      are still readable, the ignore lists became exceptions (or, from a release
#      that has them, kept them unchanged) AND a fresh agent
#      report still lands; then restore the backup onto the release's images with
#      the checkout's scripts/restore.sh: the monitoring database is the one the
#      release had  -> UPGRADE_OK
#   4  run scripts/update.sh --ref <tag> for real against a second, independent
#      install directory: bundle download, minisign verification, atomic swap,
#      healthy `docker compose ps`  -> UPDATE_SH_OK (or UPDATE_SH_SKIP when that
#      release ships no runtime bundle — older tags do not)
#
# Dependency-gated (docker + compose v2, network to api.github.com and ghcr.io,
# go + make for the agent build, minisign for the update signature): exits 75 when
# anything is missing, so it is a SKIP on the dev box and a required step only on
# the hydrated test VM — where it belongs in AH_REQUIRED, or a permanently
# skipping step is invisible.
#
# Step 4 brings a SECOND stack up from the UNCHANGED docker-compose.yml, whose
# gateway maps host :443 (plus frps 7000/7443) — those ports must be free on the
# box. Its compose project is per-run and comes down on EXIT with the first one.
# restore.sh in step 3 starts every service of the release, frps included, so that
# stack comes down before step 4.
#
# Step 4 exercises the RELEASE's update.sh when the checkout's differs (the
# updater re-execs into the one it just unpacked, by design): what it proves is
# that a host on <tag> can move, not that the checkout's swap code is correct.
#
# Run: bash scripts/tests/upgrade_path_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail

# shellcheck source=scripts/tests/lib_e2e_stack.sh
. "$(cd "$(dirname "$0")" && pwd)/lib_e2e_stack.sh"

PASS=0
FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

GHCR="ghcr.io/admincave/adminhelper"
API="${AH_API_BASE:-https://api.github.com}"

e2e_require go make minisign
# The whole test is about a PUBLISHED release, so no network means no test —
# a SKIP, never a green run that compared the checkout with itself.
curl -fsS --max-time 15 -o /dev/null "$API/repos/AdminCave/AdminHelper" 2>/dev/null \
    || { echo "SKIP: $API not reachable"; exit 75; }

# ── 1. the last published release ────────────────────────────────────────────
# releases/latest excludes drafts and prereleases by definition — exactly the
# "previous release" a user would be coming from.
PREV=$(curl -fsSL --max-time 20 -H "Accept: application/vnd.github+json" \
        "$API/repos/AdminCave/AdminHelper/releases/latest" 2>/dev/null \
       | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)
case "$PREV" in
    v[0-9]*) ;;
    *) echo "SKIP: could not resolve the latest release tag (got '${PREV:-}')"; exit 75 ;;
esac
PREV_VER="${PREV#v}"
ok "previous release: $PREV"

# Every first-party image of that tag must exist, or there is nothing to upgrade
# FROM. A manifest probe costs one round-trip and turns a 20-minute timeout into
# an immediate, honest SKIP.
for img in server gateway ca-issuer monitoring; do
    docker manifest inspect "$GHCR/$img:$PREV_VER" >/dev/null 2>&1 \
        || { echo "SKIP: $GHCR/$img:$PREV_VER not on ghcr"; exit 75; }
done
ok "all four $PREV_VER images are on ghcr"

e2e_init false      # permissive edge: this test is about data + migrations

# Step 4's stack is a second compose project and is NOT covered by e2e_init's
# trap. Chain onto it so a signal takes both down.
UPD_PROJECT="ah-upd-$$"; UPD_DIR=""
upd_teardown() {
    [ -n "$UPD_DIR" ] || return 0
    ( cd "$UPD_DIR" && docker compose -p "$UPD_PROJECT" down -v --remove-orphans >/dev/null 2>&1 ) || true
    UPD_DIR=""
}
# The way back in step 3 runs restore.sh in an install directory of its own ($REL),
# whose containers write files as root there: e2e_teardown's rm could not remove them.
REL=""; REL_IMAGE=""
rel_teardown() {
    [ -n "$REL" ] && [ -n "$REL_IMAGE" ] && [ -d "$REL" ] || return 0
    dc_rel down >/dev/null 2>&1 || true
    docker run --rm --network none --entrypoint find -v "$REL:/dst" "$REL_IMAGE" \
        /dst -mindepth 1 -delete >/dev/null 2>&1 || true
}
# The checkout's compose file no longer names the volume of PostgreSQL 17, so its
# `down -v` leaves it: the move in step 3 keeps it as the way back.
upgrade_teardown() {
    upd_teardown; rel_teardown; e2e_teardown
    [ -z "$E2E_PROJECT" ] || docker volume rm "${E2E_PROJECT}_postgres-data" >/dev/null 2>&1 || true
}
trap upgrade_teardown EXIT

# ── the two compose stacks ───────────────────────────────────────────────────
# Phase 1 is the release's OWN docker-compose.yml with its images pinned; phase 2
# is the repo's file with its test overlay. Both use the SAME project name, so
# every named volume carries over — that carry-over IS the upgrade under test. The
# database moves from PostgreSQL 17 (postgres-data) to 18 (postgres18-data) by the
# block of update.sh that does it on a host (step 3).
# The checkout's compose file must not start the release:
# its services need what only this checkout ships (db-init runs app.db_roles, the
# services log in with roles the release never created), so the old stack would
# not come up, and if it did it would not be the release a user runs.
RELEASE_COMPOSE="$E2E_WORK/compose.release.yml"
curl -fsSL --max-time 20 -o "$RELEASE_COMPOSE" \
        "https://raw.githubusercontent.com/AdminCave/AdminHelper/$PREV/docker-compose.yml" 2>/dev/null \
    || git -C "$E2E_REPO_ROOT" show "$PREV:docker-compose.yml" > "$RELEASE_COMPOSE" 2>/dev/null \
    || { echo "SKIP: the docker-compose.yml of $PREV is neither on GitHub nor in the local clone"; exit 75; }
PREV_COMPOSE="$E2E_WORK/compose.prev.yml"
cat > "$PREV_COMPOSE" <<YAML
# generated by upgrade_path_test.sh — the released images, on the test ports
services:
  db-init:
    image: $GHCR/server:$PREV_VER
  server:
    image: $GHCR/server:$PREV_VER
    volumes:
      - test-data:/app/data
  scheduler:
    image: $GHCR/server:$PREV_VER
  gateway:
    image: $GHCR/gateway:$PREV_VER
    ports: !override
      - "\${ITEST_HTTPS_PORT:-18443}:443"
      - "\${ITEST_ENROLL_PORT:-8444}:8444"
      - "\${ITEST_REPO_PORT:-8445}:8445"
  ca-issuer:
    image: $GHCR/ca-issuer:$PREV_VER
  monitoring:
    image: $GHCR/monitoring:$PREV_VER
  frps:
    image: $GHCR/frps:$PREV_VER
volumes:
  test-data:
YAML

# --project-directory: the release file's relative mounts (./data, ./repo) resolve
# against the checkout, as they did when phase 1 ran the checkout's file.
dc_prev() { docker compose -p "$E2E_PROJECT" --project-directory "$E2E_REPO_ROOT" \
              -f "$RELEASE_COMPOSE" -f "$PREV_COMPOSE" --env-file "$E2E_WORK/.env" "$@"; }

# Every service of ours runs the release's image (R-1849), checked on the merged file
# before anything starts.
pins_off=$(dc_prev config --format json 2>"$E2E_WORK/config-prev.err" | e2e_release_pins_off "$GHCR" "$PREV_VER") \
    || pins_off="(docker compose config failed: $(head -3 "$E2E_WORK/config-prev.err"))"
[ -z "$pins_off" ] && ok "every service of $PREV with one of our images is pinned to $PREV_VER" \
    || { bad "services of $PREV not pinned to $PREV_VER: ${pins_off//$'\n'/ }"; exit 1; }

wait_gateway() {
    local code
    for _ in $(seq 1 120); do
        code=$(curl -k -s -o /dev/null -w '%{http_code}' --max-time 3 "$E2E_SERVER_URL/" 2>/dev/null || echo 000)
        [ "$code" != "000" ] && return 0
        sleep 2
    done
    return 1
}

# ── 2. the released stack, seeded ────────────────────────────────────────────
echo "[upgrade] starting the $PREV stack..."
if ! dc_prev up -d gateway monitoring >"$E2E_WORK/up-prev.log" 2>&1; then
    tail -30 "$E2E_WORK/up-prev.log"
    bad "the $PREV stack did not start"; exit 1
fi
wait_gateway && ok "$PREV stack live on :$E2E_HTTPS_PORT" \
    || { bad "$PREV gateway never answered"; dc_prev logs --tail 40 gateway; exit 1; }

TOKEN=$(e2e_admin_token)
[ -n "$TOKEN" ] && ok "admin login against $PREV" \
    || { bad "admin login failed on $PREV"; dc_prev logs --tail 40 server; exit 1; }
SERVER_ID=$(e2e_api "$TOKEN" server upgrade-srv upgrade.local) || { bad "seed server"; exit 1; }
CONFIG_ID=$(e2e_api "$TOKEN" config upgrade-frps localhost 7000) || { bad "seed FRP config"; exit 1; }
e2e_api "$TOKEN" tunnel "$SERVER_ID" "$CONFIG_ID" upgrade-tunnel 22 >/dev/null || { bad "seed tunnel"; exit 1; }
# A second populated table across the jump: `connections` is the one every suite
# that starts from scratch leaves empty, so a migration that only works on an
# empty table would pass everywhere else. (No credentials live here — those are
# in the desktop keyring; the model has no secret column.)
CONN_ID=$(e2e_api "$TOKEN" connection upgrade-conn ssh 192.0.2.42 22 root "$SERVER_ID") \
    || { bad "seed connection"; exit 1; }
CONNS_BEFORE=$(e2e_api "$TOKEN" count-connections "$SERVER_ID" 2>/dev/null || echo 0)
# Without this the read-back after the upgrade would compare 0 with 0 — an
# assertion that cannot fail is worse than none, because it reads like coverage.
[ "${CONNS_BEFORE:-0}" -ge 1 ] || { bad "connection seed not readable on $PREV itself"; exit 1; }
BEFORE=$(e2e_api "$TOKEN" count-tunnels "$SERVER_ID" 2>/dev/null || echo 0)
[ "${BEFORE:-0}" -ge 1 ] && ok "seeded on $PREV (server $SERVER_ID, $BEFORE tunnel(s), connection $CONN_ID)" \
    || { bad "seeds not readable on $PREV itself"; exit 1; }

# ── monitoring: seed, backup and dry run on the release ──────────────────────
# Checks whose ignore lists and switches the checkout turns into exceptions: one per
# list key, a disabled one, and template checks with a value of their own.
# upgrade_exceptions.py holds the data and every assertion on it; each of its
# "ok"/"FAIL" lines counts here.
HELPER="$E2E_REPO_ROOT/scripts/tests/upgrade_exceptions.py"
py_asserts() {
    local out rc=0 line
    out=$(AH_E2E_TOKEN="$TOKEN" python3 "$HELPER" "$@" 2>"$E2E_WORK/helper.err") || rc=$?
    while IFS= read -r line; do
        if [[ $line =~ ^ok\ +(.*)$ ]]; then ok "${BASH_REMATCH[1]}"
        elif [[ $line =~ ^FAIL\ (.*)$ ]]; then bad "${BASH_REMATCH[1]}"
        elif [ -n "$line" ]; then echo "    $line"; fi
    done <<<"$out"
    # Exit 0: every assertion ran. Anything else is a step that was not checked.
    [ "$rc" = 0 ] || { bad "upgrade_exceptions.py $1 exited $rc"; sed 's/^/    /' "$E2E_WORK/helper.err" | tail -20; }
    return "$rc"
}
MON_STATE="$E2E_WORK/mon-state.json"
CHECKS_BEFORE="$E2E_WORK/checks-before.json"
py_asserts seed "$E2E_SERVER_URL" "$SERVER_ID" "$MON_STATE" || exit 1
py_asserts checks "$E2E_SERVER_URL" "$SERVER_ID" "$CHECKS_BEFORE" || exit 1

# An install directory of the release, as a host has one: its compose files, .env
# and scripts/backup.sh, with the checkout's scripts/restore.sh, because the
# release's own cannot restore over the newer schema (R-1846). Same compose project
# as the stack: the backup reads it, the restore at the end of step 3 writes it.
REL="$E2E_WORK/rel-host"
mkdir -p "$REL/scripts" "$REL/data"
cp "$RELEASE_COMPOSE" "$REL/docker-compose.yml"
cp "$PREV_COMPOSE" "$REL/compose.prev.yml"
{ cat "$E2E_WORK/.env"; echo "COMPOSE_PROJECT_NAME=$E2E_PROJECT"; } > "$REL/.env"
chmod 600 "$REL/.env"
curl -fsSL --max-time 20 -o "$REL/scripts/backup.sh" \
        "https://raw.githubusercontent.com/AdminCave/AdminHelper/$PREV/scripts/backup.sh" 2>/dev/null \
    || git -C "$E2E_REPO_ROOT" show "$PREV:scripts/backup.sh" > "$REL/scripts/backup.sh" 2>/dev/null \
    || { bad "the scripts/backup.sh of $PREV is neither on GitHub nor in the local clone"; exit 1; }
cp "$E2E_REPO_ROOT/scripts/restore.sh" "$REL/scripts/"
chmod +x "$REL/scripts/backup.sh" "$REL/scripts/restore.sh"
# The scripts see the environment of a host shell in that directory, not this one's.
in_rel() {
    (cd "$REL" && env -i PATH="$PATH" HOME="$HOME" COMPOSE_FILE=docker-compose.yml:compose.prev.yml \
        ${DOCKER_HOST:+DOCKER_HOST="$DOCKER_HOST"} ${DOCKER_CONTEXT:+DOCKER_CONTEXT="$DOCKER_CONTEXT"} "$@")
}
dc_rel() { in_rel docker compose "$@"; }
REL_IMAGE=$(dc_rel config --images postgres </dev/null 2>/dev/null)

BKDIR=$(mktemp -d -p "$E2E_WORK")
in_rel ./scripts/backup.sh --output "$BKDIR" > "$E2E_WORK/backup.log" 2>&1
brc=$?
mapfile -t BKS < <(find "$BKDIR" -maxdepth 1 -type f -name 'adminhelper-backup-*.tar.gz')
if [ "$brc" = 0 ] && [ "${#BKS[@]}" = 1 ]; then
    BK="${BKS[0]}"
    ok "backup of the $PREV stack with its own scripts/backup.sh"
else
    sed 's/^/    /' "$E2E_WORK/backup.log" | tail -20
    bad "the backup.sh of $PREV: exit $brc, ${#BKS[@]} archive(s)"; exit 1
fi

# The monitoring database as compared below: its schema and the rows of the tables
# that hold configuration, not the run-time tables the running checks write to.
# normalize sorts the rows and drops what differs between two dumps of the same data.
MON_TABLES=(alembic_version monitor_checks monitor_templates monitor_template_assignments
            monitor_template_tag_assignments monitor_seed_state monitor_check_tombstones
            monitor_module_tombstones monitor_alert_rules monitor_maintenance)
# $POSTGRES_PASSWORD is the container's, for its own shell to expand.
# shellcheck disable=SC2016
mon_snapshot() {    # <compose function> <out>
    local tables=() t
    for t in "${MON_TABLES[@]}"; do tables+=(-t "public.$t"); done
    "$1" exec -T postgres sh -c \
            'PGPASSWORD=$POSTGRES_PASSWORD pg_dump -h 127.0.0.1 -U adminhelper -d adminhelper_monitor -s -O -x' \
            > "$2.raw" 2> "$2.err" \
        && "$1" exec -T postgres sh -c \
            'PGPASSWORD=$POSTGRES_PASSWORD pg_dump -h 127.0.0.1 -U adminhelper -d adminhelper_monitor --data-only --strict-names "$@"' \
            sh "${tables[@]}" >> "$2.raw" 2>> "$2.err" \
        && python3 "$HELPER" normalize "$2.raw" > "$2" 2>> "$2.err"
}
mon_diff() { diff "$1" "$2" | head -20 | sed 's/^/    /'; sed 's/^/    /' "$2.err"; }
MON_S0="$E2E_WORK/mon-s0.sql"
mon_snapshot dc_prev "$MON_S0" || { bad "no dump of the monitoring database on $PREV"; sed 's/^/    /' "$MON_S0.err"; exit 1; }
# Two dumps without the seeds would compare equal as well: the seeds must be in it.
# The state also notes premigrated and the exceptions the release had: ids are the strings.
mapfile -t SEEDED < <(python3 -c 'import json, sys; print("\n".join(v for v in json.load(open(sys.argv[1])).values() if isinstance(v, str)))' "$MON_STATE")
unseen=0
for id in "${SEEDED[@]}"; do grep -qF -- "$id" "$MON_S0" || unseen=$((unseen + 1)); done
[ "${#SEEDED[@]}" -eq 9 ] && [ "$unseen" = 0 ] \
    && ok "the dump of the monitoring database holds all ${#SEEDED[@]} seeded checks and the template" \
    || { bad "the dump lacks $unseen of ${#SEEDED[@]} seeded ids (want 9)"; exit 1; }

# The dry run a user is told to make before the update: the checkout's monitoring
# image against the release's live database, migrations and all, in a transaction
# that is rolled back. The image is built here; `up --build` below reuses it.
e2e_dc build monitoring > "$E2E_WORK/build-monitoring.log" 2>&1 \
    || { tail -30 "$E2E_WORK/build-monitoring.log"; bad "the checkout's monitoring image did not build"; exit 1; }
DRYRUN_OVR="$E2E_WORK/compose.dryrun.yml"
# `config --images monitoring` names the images of its dependencies too: read the one.
DRYRUN_IMAGE=$(e2e_dc config --format json 2>/dev/null \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["monitoring"]["image"])' 2>/dev/null)
[ -n "$DRYRUN_IMAGE" ] || { bad "no image name for the checkout's monitoring service"; exit 1; }
printf 'services:\n  monitoring:\n    image: %s\n' "$DRYRUN_IMAGE" > "$DRYRUN_OVR"
# The image's entrypoint starts the service: the module needs python itself.
dc_prev -f "$DRYRUN_OVR" run --rm --no-deps -T --entrypoint python monitoring \
        -m app.exception_migration --dry-run --json > "$E2E_WORK/dryrun.json" 2> "$E2E_WORK/dryrun.err"
drc=$?
if [ "$drc" = 0 ]; then
    ok "dry run of the exception migration with the checkout's image against $PREV"
    py_asserts dry-run "$MON_STATE" "$E2E_WORK/dryrun.json"
else
    sed 's/^/    /' "$E2E_WORK/dryrun.err" | tail -20; bad "the dry run exited $drc"
fi
mon_snapshot dc_prev "$E2E_WORK/mon-s1.sql" && cmp -s "$MON_S0" "$E2E_WORK/mon-s1.sql" \
    && ok "the dry run left the monitoring database as it was" \
    || { bad "the monitoring database differs after the dry run"; mon_diff "$MON_S0" "$E2E_WORK/mon-s1.sql"; }

# ── 3. swap in the images from THIS checkout ─────────────────────────────────
# A release on PostgreSQL 17 first moves its data to 18 with the very block of
# scripts/update.sh a host runs, its `docker compose` aimed at this stack. The old
# volume must stay as it was: it is the way back.
if grep -q 'postgres18-data' "$RELEASE_COMPOSE"; then
    echo "  --   $PREV runs PostgreSQL 18 already: no move"
else
    PG_BLOCK=$(sed -n '/^# >>> pg18-migration$/,/^# <<< pg18-migration$/p' "$E2E_REPO_ROOT/scripts/update.sh")
    [ -n "$PG_BLOCK" ] || { bad "the pg18-migration block is not in scripts/update.sh"; exit 1; }
    mkdir -p "$E2E_WORK/pgmove/backups"
    ( cd "$E2E_WORK/pgmove" || exit 1
      log() { echo "[update] $*"; }
      say() { echo "$*"; }
      # e2e_dc itself calls docker compose: the guard lets that call through.
      docker() {
          if [ "${1:-}" = compose ] && [ -z "${_PG_E2E:-}" ]; then shift; _PG_E2E=1 e2e_dc "$@"
          else command docker "$@"; fi
      }
      eval "$PG_BLOCK"
      pg18_detect || { echo "detect: $PG_WHY"; exit 1; }
      [ "$PG_MIGRATE" = 1 ] || { echo "detect: no move due on the $PREV data"; exit 1; }
      pg18_space || { echo "space: $PG_WHY"; exit 1; }
      pg18_migrate || { echo "the move failed"; exit 1; }
      [ -z "$(find backups -mindepth 1)" ] || { echo "the dump was left in backups/"; exit 1; }
    ) > "$E2E_WORK/pgmove.log" 2>&1
    prc=$?
    sed 's/^/    /' "$E2E_WORK/pgmove.log"
    [ "$prc" = 0 ] && ok "the $PREV data moved from PostgreSQL 17 to 18 by the block of update.sh" \
        || { bad "the move to PostgreSQL 18 failed"; e2e_dc logs --tail 40 postgres; exit 1; }
    docker volume inspect "${E2E_PROJECT}_postgres-data" >/dev/null 2>&1 \
        && ok "the volume of PostgreSQL 17 is kept as the way back" \
        || bad "the volume of PostgreSQL 17 is gone after the move"
fi
# `up --build -d` recreates the containers against the same volumes; both
# services run `alembic upgrade head` on startup, which is the migration under test.
echo "[upgrade] rebuilding from the checkout and restarting..."
e2e_up gateway monitoring && ok "checkout stack live on the $PREV data" \
    || { bad "the checkout stack did not come up over the $PREV data"; e2e_dc logs --tail 40 server; exit 1; }

# The admin password is unchanged, so a successful login already proves the user
# table survived the migration.
TOKEN=$(e2e_admin_token)
[ -n "$TOKEN" ] && ok "admin login after the upgrade" \
    || { bad "admin login broke across the upgrade"; e2e_dc logs --tail 40 server; exit 1; }
AFTER=$(e2e_api "$TOKEN" count-tunnels "$SERVER_ID" 2>/dev/null || echo 0)
# -eq, not -ge: a migration that DUPLICATES rows is as broken as one that loses
# them, and -ge would call it a pass.
[ "${AFTER:-0}" -eq "$BEFORE" ] \
    && ok "tunnels still readable and unchanged after the upgrade ($BEFORE -> $AFTER)" \
    || bad "tunnel count changed across the upgrade ($BEFORE -> ${AFTER:-0})"
CONNS_AFTER=$(e2e_api "$TOKEN" count-connections "$SERVER_ID" 2>/dev/null || echo 0)
[ "${CONNS_AFTER:-0}" -eq "$CONNS_BEFORE" ] \
    && ok "connections still readable and unchanged ($CONNS_BEFORE -> $CONNS_AFTER, incl. $CONN_ID)" \
    || bad "connection count changed across the upgrade ($CONNS_BEFORE -> ${CONNS_AFTER:-0})"
# The checkout's monitoring service migrated at its start: the exceptions are there,
# the checks read as before, the switched-off ones are still off.
py_asserts after "$E2E_SERVER_URL" "$SERVER_ID" "$MON_STATE" "$CHECKS_BEFORE"

# A migrated database must still ACCEPT writes, not merely answer reads: a real
# agent enrolls against the upgraded stack and pushes one report.
AGENT_BIN="$E2E_REPO_ROOT/apps/agent/bin/adminhelper-agent"
( cd "$E2E_REPO_ROOT/apps/agent" && make build-linux >/dev/null 2>&1 ) && [ -x "$AGENT_BIN" ] \
    && ok "agent built" || bad "agent build failed"
if [ -x "$AGENT_BIN" ]; then
    PTOK=$(e2e_api "$TOKEN" provision-token "$SERVER_ID" 2>/dev/null)
    printf '%s\n' "$PTOK" | docker run --rm -i --network host -v "$AGENT_BIN:/agent:ro" debian:bookworm-slim \
        sh -c "/agent provision --url 'https://localhost:$E2E_HTTPS_PORT' --token-stdin --server-id '$SERVER_ID' --insecure; /agent run --once" \
        > "$E2E_WORK/agent.log" 2>&1
    grep -q "Report gesendet" "$E2E_WORK/agent.log" \
        && ok "a fresh agent report lands on the upgraded stack" \
        || { bad "agent report failed after the upgrade"; tail -20 "$E2E_WORK/agent.log" | sed 's/^/    /'; }
fi

# The way back: the release's backup onto the release's images, by restore.sh in the
# install directory of the release. The monitoring database must be the one the
# release had, schema included, not the migrated one.
echo "[upgrade] restoring the $PREV backup with scripts/restore.sh..."
in_rel ./scripts/restore.sh "$BK" --yes > "$E2E_WORK/restore.log" 2>&1
rrc=$?
if [ "$rrc" != 0 ]; then
    sed 's/^/    /' "$E2E_WORK/restore.log" | tail -30; bad "restore.sh exited $rrc"
else
    ok "restore.sh put the $PREV backup back onto the $PREV images"
    if wait_gateway && TOKEN=$(e2e_admin_token) && [ -n "$TOKEN" ]; then
        py_asserts restored "$E2E_SERVER_URL" "$SERVER_ID" "$MON_STATE" "$CHECKS_BEFORE"
    else
        bad "no admin login on the restored $PREV stack"
    fi
    mon_snapshot dc_rel "$E2E_WORK/mon-s2.sql" && cmp -s "$MON_S0" "$E2E_WORK/mon-s2.sql" \
        && ok "the monitoring database is the one $PREV had before the upgrade" \
        || { bad "the monitoring database differs from $PREV's after the restore"; mon_diff "$MON_S0" "$E2E_WORK/mon-s2.sql"; }
fi
# restore.sh started every service of the release, frps on 7000/7443 among them,
# which step 4's stack needs.
dc_rel down > "$E2E_WORK/rel-down.log" 2>&1 \
    || { bad "the restored $PREV stack did not come down"; sed 's/^/    /' "$E2E_WORK/rel-down.log"; }

[ "$FAIL" -eq 0 ] && echo "UPGRADE_OK"

# ── 4. scripts/update.sh for real, against a second install ──────────────────
# Its own directory and its own compose project: this is the host-side updater,
# not another copy of the stack above. The release must actually ship a runtime
# bundle — older tags do not, and that is a SKIP, not a failure.
#
# The JSON goes into a variable first: `curl … | grep -q` cannot tell "the asset
# is not there" from "the API did not answer", and the second one would print
# UPDATE_SH_SKIP for something that was never checked.
REL_JSON=""
if ! REL_JSON=$(curl -fsSL --max-time 20 -H "Accept: application/vnd.github+json" \
        "$API/repos/AdminCave/AdminHelper/releases/tags/$PREV" 2>/dev/null); then
    bad "could not ask GitHub for the assets of $PREV — update.sh path not verified"
elif grep -q "\"name\": *\"adminhelper-runtime-$PREV\.tar\.gz\"" <<<"$REL_JSON"; then
    INST="$E2E_WORK/install"; mkdir -p "$INST/scripts"
    cp "$E2E_REPO_ROOT/docker-compose.yml" "$INST/"
    # .env.example is NOT optional: update.sh snapshots (docker-compose.yml,
    # .env.example, scripts) before the swap, and GNU tar exits 2 on a missing
    # member — the updater would die before it changed anything. It is also what
    # drives the additive .env migration, i.e. the "new keys arrive" property.
    cp "$E2E_REPO_ROOT/.env.example" "$INST/"
    cp "$E2E_REPO_ROOT/scripts/update.sh" "$INST/scripts/"
    # A host in the PREVIOUS state: the image pins are what update.sh reads as
    # "installed", and the ports must not collide with the stack still running above.
    {
        sed -n 's/^\(DOMAIN\|SECRET_KEY\|POSTGRES_PASSWORD\|CA_ROOT_PASSPHRASE\|MONITOR_API_KEY\|ADMIN_PASSWORD\)=.*/&/p' "$E2E_WORK/.env"
        echo "MTLS_ENFORCE=false"
        echo "ENROLL_PORT=$(( E2E_HTTPS_PORT + 1 ))"
        echo "REPO_PORT=$(( E2E_HTTPS_PORT + 2 ))"
        # An OLDER pin than the target, so `--ref` actually MOVES the pins and the
        # assertion below observes something. Pinning $PREV_VER here would make it
        # a tautology: update.sh would write the string the test just wrote.
        # 0.0.1 never exists on ghcr and is never pulled — update.sh re-pins
        # before it pulls, and --ref skips the downgrade and same-version guards.
        for s in SERVER GATEWAY CA_ISSUER MONITORING; do
            case "$s" in SERVER) i=server ;; GATEWAY) i=gateway ;; CA_ISSUER) i=ca-issuer ;; *) i=monitoring ;; esac
            echo "${s}_IMAGE=$GHCR/$i:0.0.1"
        done
        # Per-run project: compose reads ./.env itself, the key is not in
        # .env.example so the additive migration leaves it alone, and two lanes on
        # one box would otherwise share containers.
        echo "COMPOSE_PROJECT_NAME=$UPD_PROJECT"
    } > "$INST/.env"
    # e2e_init's EXIT trap only knows the first stack. Without this, a SIGINT in
    # the middle of step 4 leaves containers and volumes behind while
    # `rm -rf "$E2E_WORK"` pulls their compose files out from under them.
    UPD_DIR="$INST"
    F4="$FAIL"                     # so the marker below reflects STEP 4, not step 3
    echo "[upgrade] scripts/update.sh --ref $PREV in $INST ..."
    ( cd "$INST" && bash scripts/update.sh --ref "$PREV" --skip-backup --no-rollback --yes ) \
        > "$E2E_WORK/update.log" 2>&1
    urc=$?
    tail -25 "$E2E_WORK/update.log" | sed 's/^/    /'
    if [ "$urc" -ne 0 ]; then
        bad "update.sh --ref $PREV exited $urc"
    else
        # Signature: the whole point of the bundle path. Without this assertion an
        # unarmed MINISIGN_PUBKEY would fall back to checksums and still be green.
        grep -q "Release-Signatur verifiziert (minisign)" "$E2E_WORK/update.log" \
            && ok "update.sh: the bundle's SHA256SUMS verified against the pinned key" \
            || bad "update.sh: no minisign verification in the log — checksum-only path?"
        # The version truth of an install is the image pin in .env; an install
        # directory has no VERSION marker by design (it is not in MANIFEST.sha256,
        # and install.sh removes it). A bundle with IMAGES (R-0460) pins tag AND
        # digest, one without it the tag alone. The release asset says which, not
        # anything the updater under test wrote: a bundle that cannot be read is red.
        PREV_BUNDLE="$E2E_WORK/runtime-$PREV.tar.gz"
        if ! curl -fsSL --max-time 60 -o "$PREV_BUNDLE" \
                "https://github.com/AdminCave/AdminHelper/releases/download/$PREV/adminhelper-runtime-$PREV.tar.gz" \
            || ! PREV_MEMBERS=$(tar tzf "$PREV_BUNDLE"); then
            bad "could not read the runtime bundle of $PREV — digest pin not decided"
            PREV_MEMBERS=""
        fi
        if grep -qxE '(\./)?IMAGES' <<<"$PREV_MEMBERS"; then
            want_pin="SERVER_IMAGE=$GHCR/server:${PREV_VER//./\\.}@sha256:[0123456789abcdef]\{64\}"
        else
            want_pin="SERVER_IMAGE=$GHCR/server:${PREV_VER//./\\.}"
        fi
        LC_ALL=C grep -qx "$want_pin" "$INST/.env" \
            && ok "update.sh: the image pins moved to $PREV_VER" \
            || bad "update.sh: SERVER_IMAGE not pinned to $PREV_VER after the update (want ${want_pin})"
        [ -x "$INST/scripts/install.sh" ] && [ -x "$INST/scripts/restore.sh" ] \
            && ok "update.sh: the runtime scripts were swapped in" \
            || bad "update.sh: runtime scripts missing after the swap"
        # --all is load-bearing: without it `ps` lists ONLY running containers, so
        # "nothing is in a non-running state" would be trivially true for a stack
        # that is entirely dead. Name the services that must be up as well. db-init
        # is a one-shot (since v0.47.0): it is healthy as `exited 0`, and only so.
        states="$( cd "$INST" && docker compose -p "$UPD_PROJECT" ps --all --format '{{.Service}} {{.State}} {{.ExitCode}}' 2>/dev/null )"
        notrunning="$(printf '%s\n' "$states" | grep -v '^$' | grep -v ' running [0-9]*$' | grep -vx 'db-init exited 0' | paste -sd' ' -)"
        missing=""
        for svc in postgres server gateway ca-issuer monitoring; do
            grep -q "^$svc running " <<<"$states" || missing="$missing $svc"
        done
        [ -z "$missing" ] && [ -z "$notrunning" ] \
            && ok "update.sh: the whole updated stack is up ($(printf '%s\n' "$states" | grep -c .) containers)" \
            || bad "update.sh: after the update — missing:${missing:- none} not running: ${notrunning:- none}"
    fi
    upd_teardown
    [ "$FAIL" -eq "$F4" ] && echo "UPDATE_SH_OK"
else
    # A plain echo, not ok(): "did not run" must never add to the passed count.
    echo "UPDATE_SH_SKIP"
    echo "  --   release $PREV ships no runtime bundle — update.sh path not applicable"
fi

echo ""
echo "upgrade_path_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
