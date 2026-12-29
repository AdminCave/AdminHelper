#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# update_test.sh — hermetic sandbox test for scripts/update.sh.
#
# Serves a fake "GitHub release" over file:// (AH_API_BASE / AH_DL_BASE) so the
# real curl/checksum/extract/swap logic runs unchanged, and stubs `docker` so no
# real stack is touched. Covers: upgrade, --check, up-to-date no-op, the downgrade
# guard, --ref force, health-fail rollback, additive .env migration, the
# self-update re-exec hand-off, a failed image pull (rollback, --redeploy), a
# health-fail on a floating tag, a failed agent-repo refresh, a failed recreate,
# what --no-rollback names as the way on, a restore that fails, a missing .env, a
# .env write error in the migration, what a rollback removes, what the texts name
# for a floating tag, the temp dir a self-update leaves, the check of .env values,
# quotes and keys before the first compose call, held against the real `docker
# compose`, a failed swap of the runtime files, a failed rm or tar in the snapshot restore, a
# migration that cannot append to .env or read the new .env.example, and an update,
# a rollback and --check on a floating tag over a .env with bytes outside UTF-8 and
# a NUL byte, and with a terminal on stdin a read-only .env at the re-pin, at the
# rollback before and at the one after the deploy, and a read-only
# docker-compose.yml at the swap, and the move from PostgreSQL 17 to 18 by dump with
# its refusals, its rollback and the --redeploy guard.
#
# Run: bash scripts/tests/update_test.sh   (needs bash, curl with file://, coreutils, minisign,
#      docker compose; no daemon; a user that file rights bind: as root tests 38 and
#      40 cannot run, and the test ends with 75; the locale C.UTF-8: without it test
#      39 cannot run, and script from util-linux: without it test 40 cannot run, the
#      test then ends with 75 as well)

# ok()/bad() never fail, so the `cond && ok || bad` assertions are deliberate
# (not if-then-else); the │-prefix sed is a readability nicety.
# shellcheck disable=SC2015,SC2001
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
REAL_UPDATE="$REPO_ROOT/scripts/update.sh"
REPO="AdminCave/AdminHelper"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Sign the fake releases with a throwaway key so update.sh's now-armed signature
# verification runs end-to-end against the real (pinned-key) logic. Without
# minisign this used to neutralize the pinned key and run the checksum-only path
# instead — a green run for a test named after the signature path. SKIP (75) is
# the honest answer: not verified is not verified (CLAUDE.md, .claude/rules/testing.md).
command -v minisign >/dev/null 2>&1 \
  && minisign -G -W -p "$WORK/test.pub" -s "$WORK/test.key" >/dev/null 2>&1 \
  || { echo "SKIP: minisign missing or unusable — the signature path cannot be verified"; exit 75; }
TEST_PUBKEY=$(sed -n '2p' "$WORK/test.pub")
# The .env check is held against the real `docker compose config` (test 32), so
# compose is a precondition too; its path is taken before the stub below takes
# the name. It needs no daemon.
AH_TEST_REAL_DOCKER=$(command -v docker) && "$AH_TEST_REAL_DOCKER" compose version >/dev/null 2>&1 \
  || { echo "SKIP: docker compose missing — the .env check cannot be held against it"; exit 75; }
# Compose v5.8.0 (compose-go v2.17.0) stops at an empty key and reads the last line
# without a line break as a key; the check follows it. An older compose takes such
# a .env, so there its yes to the lines in ENV_V58 counts as a no (test 32).
COMPOSE_V58=0
compose_v=$("$AH_TEST_REAL_DOCKER" compose version --short 2>/dev/null) || compose_v=""
[ "$(printf '%s\n' 5.8.0 "${compose_v#v}" | sort -V | head -n 1)" != 5.8.0 ] || COMPOSE_V58=1

# --- a docker stub: succeeds at everything; `compose up --help` names --wait and
# --wait-timeout unless AH_TEST_NO_WAIT=1; a `compose up --wait` fails its health
# check with AH_TEST_HEALTH=1 at the first call of an update.sh run (marker per
# run under $AH_TEST_STUB_STATE) and with AH_TEST_HEALTH=always at every call;
# the pull honours AH_TEST_PULL; AH_TEST_UP_FAIL_ONCE=<marker> fails the first `compose
# up` (and creates the marker), AH_TEST_UP_FAIL=always every one;
# AH_TEST_UP_LOCK_ONCE=<marker> takes the write right of .env at the first
# `compose up` (and creates the marker); AH_TEST_DOCKER_LOG records every call,
# one per line; the Alembic query (`compose exec -T postgres psql`) answers
# AH_TEST_REV_SERVER / AH_TEST_REV_MONITOR (default r1) for -d adminhelper /
# adminhelper_monitor, after the install dir's first `compose up` the *_AFTER
# value if set, and fails with AH_TEST_REV_FAIL=1; AH_TEST_STOP_FAIL=1 fails the
# stop of the migrating services (`compose stop server …`), AH_TEST_STACK_STOP_FAIL=1
# the stop of the whole stack (`compose stop`), and so does
# AH_TEST_NO_SCHEDULER_IN=<ver> while the compose file of <ver> is in place (no
# scheduler service before 0.38.0); AH_TEST_PULL_LOG
# records, per pull, SERVER_IMAGE from the environment and the SERVER_IMAGE line of .env; AH_TEST_PULL_BLOCK=<marker> and
# AH_TEST_UP_BLOCK=<marker> create <marker>.started at the pull or `compose up -d`
# and wait up to 30 s for <marker>, AH_TEST_STOP_BLOCK=<marker> the same at the
# stop of the migrating services, AH_TEST_HELP_BLOCK=<marker> at `compose up --help`.
# The move to PostgreSQL 18: AH_TEST_VOLS=<dir> holds one file per volume of the
# project ahproj (`compose config` names it, `volume inspect` and `volume rm` look
# there, AH_TEST_VOLRM_FAIL=1 fails the rm); AH_TEST_PG_CID is the running postgres
# container, AH_TEST_PG_MOUNTS its volumes, AH_TEST_PG_SIZE the cluster size (default
# 1000), the Docker root is the install dir; the dump (`run --rm --network
# container:…`) fails with AH_TEST_DUMP_FAIL=1, `compose up … postgres` creates the
# new volume or fails with AH_TEST_PG_UP_FAIL=1, the restore (`psql -v
# ON_ERROR_STOP=1` on stdin) lands in <dir>/restored.sql and fails with
# AH_TEST_RESTORE_FAIL=1, the DROP DATABASE with AH_TEST_DROP_FAIL=1; once that
# `compose up` ran (until `compose rm … postgres`) postgres is AH_TEST_PG18_CID
# (default cid18) on AH_TEST_PG18_MOUNTS (default ahproj_postgres18-data) and
# answers server_version_num with AH_TEST_PG18_VERNUM (default 180001). The lookup
# of the postgres container fails with AH_TEST_PG_PS_FAIL=before|after that `compose
# up`, reading its volumes with AH_TEST_PG_INSPECT_FAIL=before|after ---
BIN="$WORK/bin"
mkdir -p "$BIN"
cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
[ -z "${AH_TEST_DOCKER_LOG:-}" ] || printf '%s\n' "$*" >> "$AH_TEST_DOCKER_LOG"
block() {
  : > "$1.started"
  for _ in $(seq 300); do [ -e "$1" ] && return; sleep 0.1; done
}
case "$*" in
  "compose pull"*)
    [ -z "${AH_TEST_PULL_LOG:-}" ] \
      || printf 'env=%s dotenv=%s\n' "${SERVER_IMAGE:-}" "$(grep -m1 '^SERVER_IMAGE=' .env)" >> "$AH_TEST_PULL_LOG"
    [ -z "${AH_TEST_PULL_BLOCK:-}" ] || [ -e "$AH_TEST_PULL_BLOCK" ] || block "$AH_TEST_PULL_BLOCK" ;;
  "compose up --help") [ -z "${AH_TEST_HELP_BLOCK:-}" ] || [ -e "$AH_TEST_HELP_BLOCK" ] || block "$AH_TEST_HELP_BLOCK" ;;
  "compose up -d"*) [ -z "${AH_TEST_UP_BLOCK:-}" ] || [ -e "$AH_TEST_UP_BLOCK" ] || block "$AH_TEST_UP_BLOCK" ;;
  "compose stop server "*)
    [ -z "${AH_TEST_STOP_BLOCK:-}" ] || [ -e "$AH_TEST_STOP_BLOCK" ] || block "$AH_TEST_STOP_BLOCK" ;;
esac
case "$*" in
  "compose config") [ -z "${AH_TEST_VOLS:-}" ] || echo "name: ahproj"; exit 0 ;;
  "compose config --services") printf '%s\n' postgres db-init server; exit 0 ;;
  "compose config --images postgres") echo "postgres:18-alpine@sha256:0000"; exit 0 ;;
  "volume inspect "*) [ -n "${AH_TEST_VOLS:-}" ] && [ -e "$AH_TEST_VOLS/$3" ]; exit ;;
  "volume rm "*)
    [ "${AH_TEST_VOLRM_FAIL:-}" != 1 ] || { echo "stub: volume is in use" >&2; exit 1; }
    rm -f "$AH_TEST_VOLS/$3"; exit 0 ;;
  "compose ps -q postgres"|"inspect -f "*)
    phase=before; [ -z "${AH_TEST_VOLS:-}" ] || [ ! -e "$AH_TEST_VOLS/.pg18-up" ] || phase=after
    case "$1" in compose) fail=${AH_TEST_PG_PS_FAIL:-} ;; *) fail=${AH_TEST_PG_INSPECT_FAIL:-} ;; esac
    [ "$fail" != "$phase" ] || { echo "stub: docker does not answer" >&2; exit 1; } ;;
esac
case "$*" in
  "compose ps -q postgres")
    if [ -n "${AH_TEST_VOLS:-}" ] && [ -e "$AH_TEST_VOLS/.pg18-up" ]; then
      [ -z "${AH_TEST_PG18_CID-cid18}" ] || echo "${AH_TEST_PG18_CID-cid18}"
    else [ -z "${AH_TEST_PG_CID:-}" ] || echo "$AH_TEST_PG_CID"; fi
    exit 0 ;;
  "inspect -f "*" cid18") echo "${AH_TEST_PG18_MOUNTS-ahproj_postgres18-data}"; exit 0 ;;
  "inspect -f "*) echo "${AH_TEST_PG_MOUNTS:-}"; exit 0 ;;
  "exec cid18 psql "*"SHOW server_version_num") echo "${AH_TEST_PG18_VERNUM-180001}"; exit 0 ;;
  "compose rm -f -s postgres") [ -z "${AH_TEST_VOLS:-}" ] || rm -f "$AH_TEST_VOLS/.pg18-up"; exit 0 ;;
  "exec "*" psql "*) echo "${AH_TEST_PG_SIZE:-1000}"; exit 0 ;;
  "info -f "*) pwd; exit 0 ;;
  # backups/pg/ for pg-backup and the move of older dumps (R-1841): the stub runs the same
  # script on the host directory the -v maps to /b, as this user instead of the ids the
  # call names, which it logs with the mode.
  "run --rm --network none -v "*":/b --entrypoint sh "*)
    [ -z "${AH_TEST_CHMOD_FAIL:-}" ] || exit 125
    [ -z "${AH_TEST_PGDIR_LOG:-}" ] || printf '%s %s\n' "${14}" "${15}" >> "$AH_TEST_PGDIR_LOG"
    exec sh -c "${11}" sh "${6%:/b}" "$(id -u):$(id -g)" "${15}" ;;
  "run --rm --network container:"*)
    [ "${AH_TEST_DUMP_FAIL:-}" != 1 ] || { echo "stub: pg_dumpall failed" >&2; exit 1; }
    printf '%s\n' '-- PostgreSQL database cluster dump' 'CREATE ROLE adminhelper;' \
      'ALTER ROLE adminhelper WITH SUPERUSER LOGIN;' 'CREATE ROLE ah_server;' '\connect adminhelper' \
      'CREATE ROLE adminhelper;'
    exit 0 ;;
  "compose up -d --wait --wait-timeout "*" postgres")
    [ "${AH_TEST_PG_UP_FAIL:-}" != 1 ] || { echo "stub: postgres is unhealthy" >&2; exit 1; }
    : > "$AH_TEST_VOLS/ahproj_postgres18-data"; : > "$AH_TEST_VOLS/.pg18-up"; exit 0 ;;
  "compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 "*)
    case "$*" in
      *" -c DROP DATABASE adminhelper")
        [ "${AH_TEST_DROP_FAIL:-}" != 1 ] || { echo "stub: drop failed" >&2; exit 1; } ;;
      *)
        cat > "$AH_TEST_VOLS/restored.sql"
        [ "${AH_TEST_RESTORE_FAIL:-}" != 1 ] || { echo "ERROR:  stub: restore failed" >&2; exit 3; } ;;
    esac
    exit 0 ;;
  "compose up --help")
    if [ "${AH_TEST_NO_WAIT:-0}" = 1 ]; then echo "  -d, --detach   Detached mode"
    else printf '%s\n' "  -d, --detach   Detached mode" "      --wait   Wait for services" \
      "      --wait-timeout int   Maximum duration in seconds to wait"; fi
    exit 0 ;;
  "compose pull"*)
    [ "${AH_TEST_PULL:-0}" = 0 ] && exit 0
    [ -z "${AH_TEST_ENV_LOCK:-}" ] || : > "$AH_TEST_ENV_LOCK"
    # AH_TEST_SNAP_SWAP=1 replaces the run's snapshot in backups/ with another archive.
    if [ "${AH_TEST_SNAP_SWAP:-}" = 1 ]; then
      for s in backups/runtime-prev-*.tar.gz; do "$AH_TEST_REAL_TAR" czf "$s" -C / dev/null 2>/dev/null; done
    fi
    echo "stub: pull failed" >&2; exit 1 ;;
  "compose stop server "*)
    [ "${AH_TEST_STOP_FAIL:-}" != 1 ] || { echo "stub: stop failed" >&2; exit 1; }
    case "$*" in *scheduler*)
      [ -z "${AH_TEST_NO_SCHEDULER_IN:-}" ] || ! grep -q "marker: ${AH_TEST_NO_SCHEDULER_IN}\$" docker-compose.yml \
        || { echo "no such service: scheduler" >&2; exit 1; } ;;
    esac ;;
  "compose stop")
    [ "${AH_TEST_STACK_STOP_FAIL:-}" != 1 ] || { echo "stub: stop failed" >&2; exit 1; } ;;
  "compose exec -T postgres psql "*)
    [ "${AH_TEST_REV_FAIL:-}" != 1 ] || { echo "stub: psql failed" >&2; exit 1; }
    case "$*" in
      *" -d adminhelper_monitor "*) rev=${AH_TEST_REV_MONITOR:-r1} after=${AH_TEST_REV_MONITOR_AFTER:-} ;;
      *) rev=${AH_TEST_REV_SERVER:-r1} after=${AH_TEST_REV_SERVER_AFTER:-} ;;
    esac
    [ -z "$after" ] || [ ! -e "$AH_TEST_STUB_STATE/up$(pwd | tr / _)" ] || rev=$after
    echo "$rev"; exit 0 ;;
  "compose up"*)
    # the revision query runs in a subshell of update.sh, so the marker is per install dir
    : > "$AH_TEST_STUB_STATE/up$(pwd | tr / _)"
    [ "${AH_TEST_UP_FAIL:-}" != always ] || { echo "stub: up failed" >&2; exit 1; }
    if [ -n "${AH_TEST_UP_FAIL_ONCE:-}" ] && [ ! -e "$AH_TEST_UP_FAIL_ONCE" ]; then
      : > "$AH_TEST_UP_FAIL_ONCE"; echo "stub: up failed" >&2; exit 1
    fi
    if [ -n "${AH_TEST_UP_LOCK_ONCE:-}" ] && [ ! -e "$AH_TEST_UP_LOCK_ONCE" ]; then
      : > "$AH_TEST_UP_LOCK_ONCE"; chmod a-w .env
    fi
    case " $* " in
      *" --wait "*)
        # $PPID is the update.sh process: the rollback's start of the same run passes
        health_marker="$AH_TEST_STUB_STATE/health-$PPID"
        if [ "${AH_TEST_HEALTH:-0}" = always ] \
          || { [ "${AH_TEST_HEALTH:-0}" = 1 ] && [ ! -e "$health_marker" ]; }; then
          : > "$health_marker"; [ -z "${AH_TEST_ENV_LOCK:-}" ] || : > "$AH_TEST_ENV_LOCK"
          echo "stub: container adminhelper-server-1 is unhealthy" >&2; exit 1
        fi ;;
    esac
    exit 0 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$BIN/docker"
# --- a curl wrapper: real curl for everything, except that AH_TEST_REPO_HTTP=<code>
# fails the agent-repo asset with that HTTP status (file:// has no HTTP layer) ---
AH_TEST_REAL_CURL=$(command -v curl); export AH_TEST_REAL_CURL
cat > "$BIN/curl" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *adminhelper-agent-repo-*)
    [ -z "${AH_TEST_REPO_HTTP:-}" ] || { printf '%s' "$AH_TEST_REPO_HTTP"; exit 22; } ;;
esac
exec "$AH_TEST_REAL_CURL" "$@"
EOF
chmod +x "$BIN/curl"
# --- a grep wrapper: real grep for everything, except that AH_TEST_GREP_ENOSPC=1
# sends upsert_env's filter of the SERVER_IMAGE line to /dev/full (a real ENOSPC),
# and AH_TEST_GREP_KEY_FAIL=1 fails the migration's check for NEW_FEATURE_FLAG
# with exit 2, grep's "error" ---
AH_TEST_REAL_GREP=$(command -v grep); export AH_TEST_REAL_GREP
cat > "$BIN/grep" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *"-vE ^#?[[:space:]]*SERVER_IMAGE="*)
    [ "${AH_TEST_GREP_ENOSPC:-}" != 1 ] || exec "$AH_TEST_REAL_GREP" "$@" > /dev/full ;;
  *"-qE ^[[:space:]]*(export[[:space:]]+)?NEW_FEATURE_FLAG"*)
    [ "${AH_TEST_GREP_KEY_FAIL:-}" != 1 ] || { echo "stub: grep failed" >&2; exit 2; } ;;
esac
exec "$AH_TEST_REAL_GREP" "$@"
EOF
chmod +x "$BIN/grep"
# --- a find wrapper: real find for everything, except that AH_TEST_FIND_FAIL=1
# fails the `find repo -mindepth 1 -delete` that empties ./repo ---
AH_TEST_REAL_FIND=$(command -v find); export AH_TEST_REAL_FIND
cat > "$BIN/find" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "repo -mindepth 1 -delete")
    [ "${AH_TEST_FIND_FAIL:-}" != 1 ] || { echo "stub: find failed" >&2; exit 1; } ;;
esac
exec "$AH_TEST_REAL_FIND" "$@"
EOF
chmod +x "$BIN/find"
# --- a cp wrapper: real cp for everything, except that AH_TEST_CP_FAIL=<path> fails
# the copy to <path>.ah-new as a full disk does half way: the copy is there but
# empty, and cp exits 1 ---
AH_TEST_REAL_CP=$(command -v cp); export AH_TEST_REAL_CP
cat > "$BIN/cp" <<'EOF'
#!/usr/bin/env bash
if [ -n "${AH_TEST_CP_FAIL:-}" ] && [ "${!#}" = "${AH_TEST_CP_FAIL}.ah-new" ]; then
  : > "${!#}"; echo "stub: cp failed" >&2; exit 1
fi
exec "$AH_TEST_REAL_CP" "$@"
EOF
chmod +x "$BIN/cp"
# --- an rm wrapper: real rm for everything, except that AH_TEST_RM_FAIL=<path>
# fails `rm -f <path>` and leaves the file where it is ---
AH_TEST_REAL_RM=$(command -v rm); export AH_TEST_REAL_RM
cat > "$BIN/rm" <<'EOF'
#!/usr/bin/env bash
if [ -n "${AH_TEST_RM_FAIL:-}" ] && [ "$*" = "-f $AH_TEST_RM_FAIL" ]; then
  echo "stub: rm failed" >&2; exit 1
fi
exec "$AH_TEST_REAL_RM" "$@"
EOF
chmod +x "$BIN/rm"
# --- a tar wrapper: real tar for everything, except that AH_TEST_TAR_FAIL=1 fails
# the restore's unpack of the runtime snapshot (`xzf <tmp>/runtime-prev.tar.gz`)
# before it unpacks anything; writing the snapshot and unpacking the bundle or the
# agent repo go through ---
AH_TEST_REAL_TAR=$(command -v tar); export AH_TEST_REAL_TAR
# --- an od wrapper: AH_TEST_OD_HEX fixes the random hex od reads from /dev/urandom ---
AH_TEST_REAL_OD=$(command -v od); export AH_TEST_REAL_OD
cat > "$BIN/od" <<'EOF'
#!/usr/bin/env bash
[ -z "${AH_TEST_OD_HEX:-}" ] || { echo " $AH_TEST_OD_HEX"; exit 0; }
exec "$AH_TEST_REAL_OD" "$@"
EOF
chmod +x "$BIN/od"
cat > "$BIN/tar" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "xzf "*/runtime-prev.tar.gz)
    [ "${AH_TEST_TAR_FAIL:-}" != 1 ] || { echo "stub: tar failed" >&2; exit 1; } ;;
esac
exec "$AH_TEST_REAL_TAR" "$@"
EOF
chmod +x "$BIN/tar"
# --- an mv wrapper: real mv for everything; once the swap has put the new
# .env.example in place, AH_TEST_MV_LOCK=env takes the write right of .env and
# AH_TEST_MV_LOCK=example the read right of .env.example. The migration appends and
# reads with the shell's own redirections, which no wrapper reaches ---
AH_TEST_REAL_MV=$(command -v mv); export AH_TEST_REAL_MV
cat > "$BIN/mv" <<'EOF'
#!/usr/bin/env bash
# AH_TEST_ENV_LOCK names a marker the docker stub sets when a pull or a health
# check fails: from then on a .env working copy does not go onto .env (test 26).
if [ -n "${AH_TEST_ENV_LOCK:-}" ] && [ -e "$AH_TEST_ENV_LOCK" ] && [ "${*: -1}" = .env ]; then
  case "${*: -2:1}" in *.env.ah-*) echo "stub: mv onto .env failed" >&2; exit 1 ;; esac
fi
# AH_TEST_MV_TERM names a marker: while it exists, the first mv of a .env working
# copy onto .env sends update.sh SIGTERM instead of moving (test 40b).
if [ -n "${AH_TEST_MV_TERM:-}" ] && [ -e "$AH_TEST_MV_TERM" ] && [ "${*: -1}" = .env ]; then
  case "${*: -2:1}" in *.env.ah-*) rm -f "$AH_TEST_MV_TERM"; kill -TERM "$PPID"; exit 1 ;; esac
fi
"$AH_TEST_REAL_MV" "$@" || exit
[ "$*" = "-fT .env.example.ah-new .env.example" ] || exit 0
case "${AH_TEST_MV_LOCK:-}" in
  env) chmod a-w .env ;;
  example) chmod a-r .env.example ;;
esac
EOF
chmod +x "$BIN/mv"
# getent stub: STUB_PASSWD names a passwd file to answer from; unset, no account exists.
cat > "$BIN/getent" <<'EOF'
#!/usr/bin/env bash
[ "$1" = passwd ] && [ -n "${STUB_PASSWD:-}" ] || exit 2
"$AH_TEST_REAL_GREP" -E "^[^:]*:[^:]*:$2:" "$STUB_PASSWD" || exit 2
EOF
chmod +x "$BIN/getent"
# gosu stand-in for the backups/pg pass: the image's gosu drops to the dump user; here the
# command runs as this user, and AH_TEST_GOSU_LOG records the ids and the command. The
# dump user may not search backups/ (0700, not its own), so an absolute path fails here
# as it does in the image.
cat > "$BIN/gosu" <<'EOF'
#!/usr/bin/env bash
[ -z "${AH_TEST_GOSU_LOG:-}" ] || printf '%s\n' "$*" >> "$AH_TEST_GOSU_LOG"
for a in "${@:2}"; do
    case $a in /*) echo "gosu stub: $a: Permission denied" >&2; exit 1 ;; esac
done
shift; exec "$@"
EOF
chmod +x "$BIN/gosu"
export PATH="$BIN:$PATH"
AH_TEST_STUB_STATE="$WORK/stub-state"; mkdir -p "$AH_TEST_STUB_STATE"; export AH_TEST_STUB_STATE

# --- build a fixture source tree for version $1 into dir $2 -------------------
# Real ops scripts + the under-test update.sh, but stub backup.sh/init-secrets.sh
# (their internals aren't what this test exercises). The compose carries a version
# marker so a swap is observable; the new version's .env.example gains an extra key.
make_src() {
  local ver="$1" dir="$2"
  mkdir -p "$dir/scripts"
  cp "$REAL_UPDATE" "$dir/scripts/update.sh"
  # Point the fixture's update.sh at the throwaway test key so its pinned
  # production key doesn't reject the locally-built fake release.
  sed -i "s|^MINISIGN_PUBKEY=.*|MINISIGN_PUBKEY=\"$TEST_PUBKEY\"|" "$dir/scripts/update.sh"
  for s in install backup restore uninstall init-secrets; do
    cp "$REPO_ROOT/scripts/$s.sh" "$dir/scripts/$s.sh" 2>/dev/null || true
  done
  # stub the two scripts update.sh invokes, so the flow stays hermetic
  printf '#!/usr/bin/env bash\nmkdir -p backups; : > backups/adminhelper-backup-test.tar.gz\necho "[backup] OK -> backups/adminhelper-backup-test.tar.gz (0)"\n' > "$dir/scripts/backup.sh"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$dir/scripts/init-secrets.sh"
  printf '# fixture restore of %s\n' "$ver" >> "$dir/scripts/restore.sh"
  chmod +x "$dir"/scripts/*.sh
  printf '# fixture-compose marker: %s\nservices: {}\n' "$ver" > "$dir/docker-compose.yml"
  {
    printf 'SERVER_IMAGE=ghcr.io/admincave/adminhelper/server:latest\n'
    printf 'DOMAIN=localhost\n'
    [ "$ver" = "0.34.0" ] && printf 'NEW_FEATURE_FLAG=on\n'
  } > "$dir/.env.example"
}

# --- publish a release fixture: bundle + SHA256SUMS + latest API JSON ---------
make_release() {
  local ver="$1" src="$2" dlroot="$3" apiroot="$4" latest="${5:-}" images="${6:-}"
  local tag="v$ver" assetdir="$dlroot/$REPO/releases/download/v$ver"
  mkdir -p "$assetdir" "$apiroot/repos/$REPO/releases"
  local stage; stage=$(mktemp -d)
  mkdir -p "$stage/scripts"
  cp "$src/docker-compose.yml" "$src/.env.example" "$stage/"
  cp "$src"/scripts/*.sh "$stage/scripts/"
  printf '%s\n' "$tag" > "$stage/VERSION"
  # images: the content of the bundle's IMAGES file (R-0460); empty = none, as before.
  local listed="docker-compose.yml .env.example scripts"
  [ -z "$images" ] || { printf '%s' "$images" > "$stage/IMAGES"; listed="docker-compose.yml .env.example IMAGES scripts"; }
  # shellcheck disable=SC2086 # word-splitting the list is the point
  ( cd "$stage" && find $listed -type f | sort | xargs sha256sum > MANIFEST.sha256 )
  tar czf "$assetdir/adminhelper-runtime-$tag.tar.gz" -C "$stage" .
  ( cd "$assetdir" && sha256sum "adminhelper-runtime-$tag.tar.gz" > SHA256SUMS )
  minisign -S -s "$WORK/test.key" -m "$assetdir/SHA256SUMS" \
    -x "$assetdir/SHA256SUMS.minisig" </dev/null >/dev/null 2>&1 \
    || { echo "FATAL: minisign cannot sign the fixture"; exit 1; }
  [ -n "$latest" ] && printf '{"tag_name": "%s", "prerelease": false, "draft": false}\n' "$latest" \
    > "$apiroot/repos/$REPO/releases/latest"
  rm -rf "$stage"
}

# --- add file $2 as release $1's agent-repo asset, listed in the signed
# SHA256SUMS; with $3=tamper a byte is appended after the checksum is taken ---
publish_agent_repo() {
  local ver="$1" file="$2" tamper="${3:-}"
  local assetdir="$DL/$REPO/releases/download/v$ver" asset="adminhelper-agent-repo-v$ver.tar.gz"
  cp "$file" "$assetdir/$asset"
  ( cd "$assetdir" && sha256sum "$asset" >> SHA256SUMS )
  [ -z "$tamper" ] || printf 'x' >> "$assetdir/$asset"
  minisign -S -s "$WORK/test.key" -m "$assetdir/SHA256SUMS" \
    -x "$assetdir/SHA256SUMS.minisig" </dev/null >/dev/null 2>&1 \
    || { echo "FATAL: minisign cannot sign the agent-repo fixture"; exit 1; }
}

# --- seed an install dir pinned to version $1 from source $2 ------------------
make_install() {
  local ver="$1" src="$2" dir="$3"
  mkdir -p "$dir/scripts" "$dir/backups"
  cp "$src/docker-compose.yml" "$src/.env.example" "$dir/"
  cp "$src"/scripts/*.sh "$dir/scripts/"
  chmod +x "$dir"/scripts/*.sh
  {
    printf 'SERVER_IMAGE=ghcr.io/admincave/adminhelper/server:%s\n' "$ver"
    printf 'GATEWAY_IMAGE=ghcr.io/admincave/adminhelper/gateway:%s\n' "$ver"
    printf 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:%s\n' "$ver"
    printf 'CA_ISSUER_IMAGE=ghcr.io/admincave/adminhelper/ca-issuer:%s\n' "$ver"
    printf 'MONITORING_IMAGE=ghcr.io/admincave/adminhelper/monitoring:%s\n' "$ver"
    printf 'DOMAIN=localhost\nSECRET_KEY=already-set\nMONITOR_API_KEY=already-set\n'
    printf 'POSTGRES_PASSWORD=already-set\nCA_ROOT_PASSPHRASE=already-set\n'
  } > "$dir/.env"
}

# Every image pin in the .env of install dir $1 on version $2, one line each.
pinned_on() {
  local k
  for k in SERVER:server GATEWAY:gateway FRPS:frps CA_ISSUER:ca-issuer MONITORING:monitoring; do
    [ "$(LC_ALL=C grep -a -c -x -F "${k%%:*}_IMAGE=ghcr.io/admincave/adminhelper/${k#*:}:$2" "$1/.env")" = 1 ] \
      || return 1
  done
}

# shared fixture sources + a release server with both versions published
SRC_OLD="$WORK/src-0.33.0"; SRC_NEW="$WORK/src-0.34.0"
make_src 0.33.0 "$SRC_OLD"
make_src 0.34.0 "$SRC_NEW"
DL="$WORK/dl"; API="$WORK/api"
make_release 0.33.0 "$SRC_OLD" "$DL" "$API"          # published, not "latest" yet
export AH_API_BASE="file://$API"
export AH_DL_BASE="file://$DL"

run_update() { ( cd "$1" || exit 1; shift; AH_TEST_HEALTH="${AH_TEST_HEALTH:-0}" bash ./scripts/update.sh "$@" ) ; }

# ── 1. upgrade: 0.33.0 install, latest = 0.34.0 ──────────────────────────────
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0   # latest now points at 0.34.0
INST="$WORK/inst1"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -eq 0 ] && ok "upgrade exit 0" || bad "upgrade exit $rc"
grep -q 'server:0.34.0' "$INST/.env" && ok "image re-pinned to 0.34.0" || bad "image not re-pinned"
grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.34.0' "$INST/.env" \
  && ok "frps image re-pinned to 0.34.0" || bad "frps image not re-pinned"
grep -q 'marker: 0.34.0' "$INST/docker-compose.yml" && ok "compose swapped" || bad "compose not swapped"
ls "$INST"/backups/runtime-prev-*.tar.gz >/dev/null 2>&1 && ok "runtime snapshot written" || bad "no snapshot"

# ── 2. --check is a dry run (no changes) ─────────────────────────────────────
INST="$WORK/inst2"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Update verfuegbar' <<<"$out"; } && ok "--check reports update" || bad "--check output: $out"
grep -q 'server:0.33.0' "$INST/.env" && ok "--check left .env untouched" || bad "--check mutated .env"
# A floating tag has no version: the texts name the tag (":main"; without a
# SERVER_IMAGE line ":latest", the compose default), never "unknown".
INST="$WORK/inst2b"; make_install main "$SRC_OLD" "$INST"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: :main ' <<<"$out" && ! grep -q unknown <<<"$out"; } \
  && ok "--check on :main names :main" || bad "--check on :main: rc=$rc $out"
out=$(run_update "$INST" --redeploy --skip-backup 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Version unveraendert: :main)' <<<"$out" && ! grep -q unknown <<<"$out"; } \
  && ok "--redeploy on :main names :main" || bad "--redeploy on :main: rc=$rc $out"
sed -i '/^SERVER_IMAGE=/d' "$INST/.env"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: :latest ' <<<"$out" && ! grep -q unknown <<<"$out"; } \
  && ok "--check without a SERVER_IMAGE line names :latest" || bad "--check without SERVER_IMAGE: rc=$rc $out"
# An image without a tag is :latest as well; one pinned by digest is named by the
# digest, not by the hex after its last ':'.
printf 'SERVER_IMAGE=ghcr.io/admincave/adminhelper/server\n' >> "$INST/.env"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: :latest ' <<<"$out"; } \
  && ok "--check with an untagged SERVER_IMAGE names :latest" || bad "--check untagged: rc=$rc $out"
sed -i '/^SERVER_IMAGE=/d' "$INST/.env"
DIGEST="sha256:$(printf '0123456789abcdef%.0s' 1 2 3 4)"
printf 'SERVER_IMAGE=ghcr.io/admincave/adminhelper/server@%s\n' "$DIGEST" >> "$INST/.env"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q "Installiert: @$DIGEST " <<<"$out"; } \
  && ok "--check with a digest-pinned SERVER_IMAGE names the digest" || bad "--check digest: rc=$rc $out"

# ── 3. already up to date → no-op ────────────────────────────────────────────
INST="$WORK/inst3"; make_install 0.34.0 "$SRC_NEW" "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Bereits auf der neuesten' <<<"$out"; } && ok "up-to-date no-op" || bad "up-to-date: rc=$rc $out"
ls "$INST"/backups/runtime-prev-*.tar.gz >/dev/null 2>&1 && bad "no-op wrote a snapshot" || ok "no-op wrote nothing"

# ── 4. downgrade guard: installed 0.34.0, latest regressed to 0.33.0 ─────────
make_release 0.33.0 "$SRC_OLD" "$DL" "$API" v0.33.0   # latest now (wrongly) 0.33.0
INST="$WORK/inst4"; make_install 0.34.0 "$SRC_NEW" "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'kein stiller Downgrade' <<<"$out"; } && ok "downgrade refused" || bad "downgrade not refused: rc=$rc"
grep -q 'server:0.34.0' "$INST/.env" && ok "downgrade left .env at 0.34.0" || bad "downgrade mutated .env"

# ── 5. --ref forces an explicit move (downgrade allowed) ─────────────────────
INST="$WORK/inst5"; make_install 0.34.0 "$SRC_NEW" "$INST"
out=$(run_update "$INST" --ref v0.33.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'server:0.33.0' "$INST/.env"; } && ok "--ref forced downgrade" || bad "--ref force: rc=$rc"

# ── 6. health-fail → automatic rollback ──────────────────────────────────────
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0   # latest back to 0.34.0
INST="$WORK/inst6"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_HEALTH=1 run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -ne 0 ] && ok "health-fail exits non-zero" || bad "health-fail exit $rc"
grep -q 'server:0.33.0' "$INST/.env" && ok "rolled back image pin to 0.33.0" || bad "pin not rolled back"
grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.33.0' "$INST/.env" \
  && ok "rolled back frps image pin to 0.33.0" || bad "frps pin not rolled back"
grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" && ok "rolled back compose to 0.33.0" || bad "compose not rolled back"

# ── 7. additive .env migration brings the new key over ───────────────────────
INST="$WORK/inst7"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q '^NEW_FEATURE_FLAG=on' "$INST/.env"; } && ok "new .env key migrated" || bad "env migration missing"
# A key there only as a comment is missing to compose (an empty CA_ROOT_PASSPHRASE=
# has to stay, .env.example says): the migration appends it. An active line counts
# as compose reads it, with blanks, "export " or ':' too, and gets no second one.
for pre in '# NEW_FEATURE_FLAG=off' '#NEW_FEATURE_FLAG=off' '  NEW_FEATURE_FLAG=off' 'export NEW_FEATURE_FLAG=off' \
    'NEW_FEATURE_FLAG = off' 'NEW_FEATURE_FLAG: off'; do
  INST="$WORK/inst7-$(printf '%s' "$pre" | tr -c 'A-Za-z' _)"; make_install 0.33.0 "$SRC_OLD" "$INST"
  printf '%s\n' "$pre" >> "$INST/.env"
  out=$(run_update "$INST" 2>&1); rc=$?
  case $pre in '#'*) want=1 ;; *) want=0 ;; esac
  { [ $rc -eq 0 ] && [ "$(grep -c '^NEW_FEATURE_FLAG=on$' "$INST/.env")" = "$want" ] && grep -qxF "$pre" "$INST/.env"; } \
    && ok "[$pre] in .env: the migration appends NEW_FEATURE_FLAG=on $want time(s)" || bad "[$pre]: rc=$rc $(grep NEW_FEATURE "$INST/.env") $out"
done

# A .env that ends without a newline: the new key gets a line of its own and the
# last line keeps its value (R-1692).
INST="$WORK/inst7-noeol"; make_install 0.33.0 "$SRC_OLD" "$INST"
printf 'LAST_KEY=wert' >> "$INST/.env"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -qx 'LAST_KEY=wert' "$INST/.env" && grep -qx 'NEW_FEATURE_FLAG=on' "$INST/.env"; } \
  && ok ".env without a final newline: the new key on its own line, the last value intact" \
  || bad ".env without newline: rc=$rc $(grep -E 'LAST_KEY|NEW_FEATURE' "$INST/.env")"

# ── 7b. runtime snapshots: the newest three stay (R-1714) ─────────────────────
INST="$WORK/inst7b"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"
for n in 1 2 3 4; do : > "$INST/backups/runtime-prev-2020010${n}T000000Z.tar.gz"; done
: > "$INST/backups/adminhelper-backup-20200101T000000Z.tar.gz"
out=$(run_update "$INST" 2>&1); rc=$?
left=$(cd "$INST/backups" && find . -maxdepth 1 -name 'runtime-prev-*' -printf '%f\n' | sort | tr '\n' ' ')
{ [ $rc -eq 0 ] && [ "$(wc -w <<<"$left")" = 3 ] \
  && grep -q 'runtime-prev-20200103T000000Z' <<<"$left" && grep -q 'runtime-prev-20200104T000000Z' <<<"$left" \
  && ! grep -q '2020010[12]' <<<"$left"; } \
  && ok "three runtime snapshots stay: the new one and the two newest old ones" || bad "snapshots left: rc=$rc $left"
[ -e "$INST/backups/adminhelper-backup-20200101T000000Z.tar.gz" ] \
  && ok "full backups are not pruned" || bad "a full backup was deleted"
grep -q 'backups/ holds' <<<"$out" && ok "the update names the size of backups/" || bad "no size line"
# A clock set back between updates leaves older snapshots with newer names: this
# run's snapshot, the rollback's only basis, stays all the same.
INST="$WORK/inst7c"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"
for n in 1 2 3; do : > "$INST/backups/runtime-prev-2099010${n}T000000Z.tar.gz"; done
out=$(run_update "$INST" 2>&1); rc=$?
left=$(cd "$INST/backups" && find . -maxdepth 1 -name 'runtime-prev-*' -printf '%f\n' | sort | tr '\n' ' ')
{ [ $rc -eq 0 ] && [ "$(wc -w <<<"$left")" = 3 ] && grep -q 'runtime-prev-20990102T' <<<"$left" \
  && grep -q 'runtime-prev-20990103T' <<<"$left" && grep -qE 'runtime-prev-20[0-8]' <<<"$left"; } \
  && ok "this run's snapshot stays even when older ones carry newer names" || bad "future-dated snapshots: rc=$rc $left"

# pg-backup writes only to backups/pg/ (R-1841): the update makes it owner-only for the
# image's postgres and moves the dumps an older pg-backup left in backups/ there,
# owner-only (R-1761). A dump whose name pg/ holds already stays where it is, owner-only.
INST="$WORK/inst7d"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups/pg"; B="$INST/backups"
: > "$B/adminhelper-2026-01-01_00-00.dump"; chmod 644 "$B/adminhelper-2026-01-01_00-00.dump"
: > "$B/adminhelper_monitor-2026-01-01_00-00.dump"; chmod 600 "$B/adminhelper_monitor-2026-01-01_00-00.dump"
echo old > "$B/adminhelper-2026-01-02_00-00.dump"; chmod 644 "$B/adminhelper-2026-01-02_00-00.dump"
echo new > "$B/pg/adminhelper-2026-01-02_00-00.dump"
: > "$B/adminhelper-backup-20260101T000000Z.tar.gz"
out=$(AH_TEST_PGDIR_LOG="$WORK/pgdir7d.log" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$B/pg")" = 700 ] \
  && [ "$(stat -c %a "$B/pg/adminhelper-2026-01-01_00-00.dump")" = 600 ] \
  && [ "$(stat -c %a "$B/pg/adminhelper_monitor-2026-01-01_00-00.dump")" = 600 ] \
  && [ ! -e "$B/adminhelper-2026-01-01_00-00.dump" ] && [ ! -e "$B/adminhelper_monitor-2026-01-01_00-00.dump" ] \
  && [ "$(cat "$B/pg/adminhelper-2026-01-02_00-00.dump")" = new ] \
  && [ "$(cat "$B/adminhelper-2026-01-02_00-00.dump")" = old ] \
  && [ "$(stat -c %a "$B/adminhelper-2026-01-02_00-00.dump")" = 600 ] \
  && [ -e "$B/adminhelper-backup-20260101T000000Z.tar.gz" ] \
  && [ "$(cat "$WORK/pgdir7d.log")" = "70:70 move" ]; } \
  && ok "older dumps move to backups/pg/ (0700, uid of postgres), owner-only; the archives stay" \
  || bad "dump move: rc=$rc $(ls -la "$B" "$B/pg" | tr '\n' ' ') log=$(cat "$WORK/pgdir7d.log" 2>/dev/null)"
# The pass that cannot run (no image, docker run fails) warns, the update goes on.
INST="$WORK/inst7f"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"; : > "$INST/backups/adminhelper-2026-01-01_00-00.dump"
out=$(AH_TEST_CHMOD_FAIL=1 run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'could not prepare backups/pg/ for pg-backup' <<<"$out"; } \
  && ok "a failed pass over backups/pg/ warns and the update goes on" || bad "pg dir pass failure: rc=$rc"
# A link named like a dump is no dump: it stays, and its target keeps its mode.
INST="$WORK/inst7e"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"; : > "$WORK/outside-7e"; chmod 644 "$WORK/outside-7e"
ln -s "$WORK/outside-7e" "$INST/backups/link.dump"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$WORK/outside-7e")" = 644 ] && [ -L "$INST/backups/link.dump" ] \
  && [ ! -e "$INST/backups/pg/link.dump" ]; } \
  && ok "a link in backups/ named like a dump stays and leaves its target alone" \
  || bad "link target: rc=$rc mode $(stat -c %a "$WORK/outside-7e")"
# backups/pg as a link: the link goes, a directory takes its place, and nothing reaches
# the link's target (R-1877). A file there is refused with a warning.
INST="$WORK/inst7g"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups" "$WORK/outside-7g"; chmod 755 "$WORK/outside-7g"
ln -s "$WORK/outside-7g" "$INST/backups/pg"
: > "$INST/backups/adminhelper-2026-01-01_00-00.dump"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'backups/pg was a link: replaced by a directory' <<<"$out" \
  && ! grep -q 'could not prepare backups/pg/ for pg-backup' <<<"$out" \
  && [ ! -L "$INST/backups/pg" ] && [ "$(stat -c %a "$INST/backups/pg")" = 700 ] \
  && [ -e "$INST/backups/pg/adminhelper-2026-01-01_00-00.dump" ] \
  && [ "$(stat -c %a "$WORK/outside-7g")" = 755 ] && [ -z "$(ls -A "$WORK/outside-7g")" ]; } \
  && ok "backups/pg as a link: replaced by a directory (0700), the link's target untouched" \
  || bad "pg link: rc=$rc $(ls -la "$INST/backups" "$WORK/outside-7g" | tr '\n' ' ')"
INST="$WORK/inst7h"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"; echo keep > "$INST/backups/pg"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'could not prepare backups/pg/ for pg-backup' <<<"$out" \
  && [ "$(cat "$INST/backups/pg")" = keep ]; } \
  && ok "backups/pg as a file: warned, the file stays" || bad "pg file: rc=$rc"
# The pass changes no owner or mode through a link: the chown of the dumps runs with -h,
# and a dump whose name is taken at the target, a link included, stays where it is (a
# BusyBox mv onto a directory fails, so the script checks first). A chown in front of the
# real one logs its arguments.
INST="$WORK/inst7j"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups/pg" "$WORK/outside-7j" "$WORK/chown7j"
: > "$INST/backups/adminhelper-2026-01-01_00-00.dump"
: > "$INST/backups/adminhelper-2026-01-02_00-00.dump"
ln -s "$WORK/outside-7j" "$INST/backups/pg/adminhelper-2026-01-02_00-00.dump"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' "$WORK/chown7j.log" "$(command -v chown)" \
  > "$WORK/chown7j/chown"; chmod +x "$WORK/chown7j/chown"
out=$(PATH="$WORK/chown7j:$PATH" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q -- '^-h [0-9]*:[0-9]* .*/pg/adminhelper-2026-01-01_00-00\.dump$' "$WORK/chown7j.log" \
  && [ "$(grep -c '\.dump' "$WORK/chown7j.log")" = "$(grep -c '^-h .*\.dump' "$WORK/chown7j.log")" ] \
  && [ -z "$(ls -A "$WORK/outside-7j")" ] && [ -e "$INST/backups/adminhelper-2026-01-02_00-00.dump" ]; } \
  && ok "the pass over the dumps follows no link (chown -h, the move leaves a link at the target alone)" \
  || bad "pg pass through links: rc=$rc log=$(tr '\n' ' ' < "$WORK/chown7j.log" 2>/dev/null) $(ls -A "$WORK/outside-7j")"
# Inside backups/pg/, which pg-backup writes, the modes change as the dump user (gosu with
# the ids of the call), never as root: no lchmod, so only that keeps a link from carrying
# a mode change out of the directory (R-1876). It works inside the directory by relative
# paths: it may not search backups/.
INST="$WORK/inst7k"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups/pg"; : > "$INST/backups/pg/adminhelper-2026-01-01_00-00.dump"
chmod 644 "$INST/backups/pg/adminhelper-2026-01-01_00-00.dump"
out=$(AH_TEST_GOSU_LOG="$WORK/gosu7k.log" run_update "$INST" 2>&1); rc=$?
ids="$(id -u):$(id -g)"
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$INST/backups/pg/adminhelper-2026-01-01_00-00.dump")" = 600 ] \
  && grep -qx "$ids chmod 0700 \." "$WORK/gosu7k.log" \
  && grep -qx "$ids find \. -maxdepth 1 -type f -name \\*.dump -exec chmod go= {} +" "$WORK/gosu7k.log"; } \
  && ok "the modes inside backups/pg/ change as the dump user, not as root" \
  || bad "pg modes as dump user: rc=$rc log=$(tr '\n' ' ' < "$WORK/gosu7k.log" 2>/dev/null)"
# --redeploy prepares backups/pg/ as well: the way back the docs name for it.
INST="$WORK/inst7i"; make_install 0.34.0 "$SRC_NEW" "$INST"
mkdir -p "$INST/backups"; : > "$INST/backups/adminhelper-2026-01-01_00-00.dump"
out=$(run_update "$INST" --redeploy --skip-backup 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$INST/backups/pg" 2>/dev/null)" = 700 ] \
  && [ -e "$INST/backups/pg/adminhelper-2026-01-01_00-00.dump" ]; } \
  && ok "--redeploy prepares backups/pg/ and moves older dumps" || bad "--redeploy pg dir: rc=$rc $out"

# ── 8. self-update: on-disk update.sh differs → re-exec into the release's one ─
INST="$WORK/inst8"; make_install 0.33.0 "$SRC_OLD" "$INST"
printf '\n# stale local marker — forces a self-update hand-off\n' >> "$INST/scripts/update.sh"
# Its own TMPDIR, so the temp dirs of both runs are where the test can see them.
mkdir -p "$WORK/tmp8"
out=$(TMPDIR="$WORK/tmp8" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'uebergebe an die neue Version' <<<"$out"; } && ok "self-update re-exec triggered" || bad "no re-exec: rc=$rc"
{ grep -q 'server:0.34.0' "$INST/.env" && ! grep -q 'stale local marker' "$INST/scripts/update.sh"; } \
  && ok "re-exec completed + canonical update.sh placed" || bad "re-exec did not complete cleanly"
# The exec skips the first run's EXIT trap: its TMP (the new update.sh, the bundle)
# stayed behind. The new updater removes it with its own.
[ -z "$(find "$WORK/tmp8" -mindepth 1)" ] \
  && ok "the self-update left nothing in TMPDIR" \
  || bad "the self-update left in TMPDIR: $(find "$WORK/tmp8" -mindepth 1 -maxdepth 2 -printf '%P ')"
# Gegenprobe: the variable alone removes nothing. A normal run from
# ./scripts/update.sh leaves the directory it names, update-new.sh and all.
INST="$WORK/inst8b"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$WORK/foreign8"; : > "$WORK/foreign8/update-new.sh"
out=$(AH_UPDATE_PARENT_TMP="$WORK/foreign8" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'uebergebe an die neue Version' <<<"$out" && [ -e "$WORK/foreign8/update-new.sh" ]; } \
  && ok "AH_UPDATE_PARENT_TMP without the re-exec removes nothing" || bad "foreign dir: rc=$rc, left: $(ls -A "$WORK/foreign8" 2>&1)"

# ── 9. tampered bundle → checksum mismatch → fail-closed abort, install intact ─
# The supply-chain defence CLAUDE.md calls out as fail-closed must actually abort;
# without this a stray `|| true` in the checksum/signature path stays green (6.10).
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst9"; make_install 0.33.0 "$SRC_OLD" "$INST"
printf 'x' >> "$DL/$REPO/releases/download/v0.34.0/adminhelper-runtime-v0.34.0.tar.gz"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.33.0' "$INST/.env"; } \
  && ok "tampered bundle rejected (checksum; install untouched)" || bad "tampered bundle NOT rejected: rc=$rc"

# The signature negatives run unconditionally now that minisign is a precondition.
# ── 10. SHA256SUMS signed by a FOREIGN key → signature verify fails → abort ──
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst10"; make_install 0.33.0 "$SRC_OLD" "$INST"
minisign -G -W -p "$WORK/evil.pub" -s "$WORK/evil.key" >/dev/null 2>&1
minisign -S -s "$WORK/evil.key" -m "$DL/$REPO/releases/download/v0.34.0/SHA256SUMS" \
  -x "$DL/$REPO/releases/download/v0.34.0/SHA256SUMS.minisig" </dev/null >/dev/null 2>&1
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.33.0' "$INST/.env"; } \
  && ok "foreign-key signature rejected (fail-closed)" || bad "foreign-key sig NOT rejected: rc=$rc"

# ── 11. missing .minisig with an armed pubkey → fail-closed abort ────────────
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst11"; make_install 0.33.0 "$SRC_OLD" "$INST"
rm -f "$DL/$REPO/releases/download/v0.34.0/SHA256SUMS.minisig"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.33.0' "$INST/.env"; } \
  && ok "missing signature rejected (fail-closed)" || bad "missing sig NOT rejected: rc=$rc"

# ── 12. agent-repo asset present → unpacked into ./repo (exercises 4.58/4.59) ─
# Nothing published an agent-repo asset before, so update_agent_repo's fetch +
# checksum + ./repo swap was entirely untested (6.143).
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
ASSETDIR="$DL/$REPO/releases/download/v0.34.0"
mkdir -p "$WORK/repostage/dists"; printf 'repo-marker-0.34.0\n' > "$WORK/repostage/dists/Release"
tar czf "$ASSETDIR/adminhelper-agent-repo-v0.34.0.tar.gz" -C "$WORK/repostage" .
( cd "$ASSETDIR" && sha256sum "adminhelper-agent-repo-v0.34.0.tar.gz" >> SHA256SUMS )
minisign -S -s "$WORK/test.key" -m "$ASSETDIR/SHA256SUMS" \
  -x "$ASSETDIR/SHA256SUMS.minisig" </dev/null >/dev/null 2>&1 \
  || { echo "FATAL: minisign cannot sign the agent-repo fixture"; exit 1; }
INST="$WORK/inst12"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'repo-marker-0.34.0' "$INST/repo/dists/Release" 2>/dev/null; } \
  && ok "agent-repo asset unpacked into ./repo" || bad "agent-repo not updated: rc=$rc"

# ── 12b. bundle and agent repo are unpacked with --no-same-owner (R-1979) ────
# As root, tar keeps the owners recorded in the archive. A tar wrapper logs every call.
TARLOG="$WORK/tar.log"; TARBIN="$WORK/tarbin"; mkdir -p "$TARBIN"; : > "$TARLOG"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nexec %s "$@"\n' "$TARLOG" "$(command -v tar)" > "$TARBIN/tar"
chmod +x "$TARBIN/tar"
INST="$WORK/inst12b"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(PATH="$TARBIN:$PATH" run_update "$INST" 2>&1); rc=$?
nb=$(grep -c '^xzf .*adminhelper-runtime-v0.34.0.tar.gz .*--no-same-owner' "$TARLOG")
nr=$(grep -c '^xzf .*adminhelper-agent-repo-v0.34.0.tar.gz .*--no-same-owner' "$TARLOG")
nx=$(grep -c '^xzf .*adminhelper-' "$TARLOG")
{ [ $rc -eq 0 ] && [ "$nb" -ge 1 ] && [ "$nr" -ge 1 ] && [ "$nx" = $((nb + nr)) ]; } \
  && ok "bundle and agent repo unpacked with --no-same-owner" || bad "unpack without --no-same-owner: rc=$rc bundle=$nb repo=$nr all=$nx"
! grep -q 'belong to another account' <<<"$out" \
  && ok "an install owned by the updating account draws no owner warning" || bad "owner warning on a clean install"

# ── 12c. paths owned by another account are named with the fix (R-1979) ──────
# Installs before R-1979 left them to the UID of the release runner. A stat stub reports
# scripts/ and scripts/update.sh as another UID; a test user cannot chown for real. Derived
# from our own UID: a fixed 1001 is the UID of the GitHub runner itself.
FOREIGN_UID=$(( $(id -u) + 1 ))
STATBIN="$WORK/statbin"; mkdir -p "$STATBIN"
cat > "$STATBIN/stat" <<EOF
#!/usr/bin/env bash
$(command -v stat) "\$@" | sed -E 's#^[0-9]+ (scripts|scripts/update\.sh)\$#$FOREIGN_UID \\1#'
EOF
chmod +x "$STATBIN/stat"
INST="$WORK/inst12c"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(PATH="$STATBIN:$PATH" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q '2 path(s) of the install directory belong to another account (scripts scripts/update.sh)' <<<"$out" \
  && grep -q "Fix: chown $(id -u):$(id -g) scripts scripts/update.sh\$" <<<"$out"; } \
  && ok "foreign-owned paths are named with the chown fix" || bad "foreign owner not named: rc=$rc"

# ── 13. unarmed pubkey → warn + checksum-only, and it must FAIL OPEN on purpose ─
# Making minisign a precondition removed the only coverage of this branch
# (update.sh's `[ -z "$MINISIGN_PUBKEY" ] && return 0`). It is live production
# code that accepts an unsigned bundle by design, so it needs a test of its own:
# a future edit that empties the pubkey must not ship a silently-unsigned updater.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst13"; make_install 0.33.0 "$SRC_OLD" "$INST"
# The signature file stays: update.sh downloads it before it looks at the pubkey,
# so the unarmed branch is only reachable with the .minisig present — a signed
# release met by an updater that carries no key.
sed -i 's|^MINISIGN_PUBKEY=.*|MINISIGN_PUBKEY=""|' "$INST/scripts/update.sh"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'server:0.34.0' "$INST/.env"; } \
  && ok "unarmed pubkey: update proceeds on the checksum alone" \
  || bad "unarmed path broken: rc=$rc"
grep -q 'Release-Signatur nicht konfiguriert' <<<"$out" \
  && ok "unarmed pubkey warns that only transport integrity was checked" \
  || bad "no warning on the unarmed path"

# ...but the checksum still has to hold, or the unarmed path would accept anything.
make_release 0.35.0 "$SRC_NEW" "$DL" "$API" v0.35.0
INST="$WORK/inst13b"; make_install 0.33.0 "$SRC_OLD" "$INST"
sed -i 's|^MINISIGN_PUBKEY=.*|MINISIGN_PUBKEY=""|' "$INST/scripts/update.sh"
printf 'x' >> "$DL/$REPO/releases/download/v0.35.0/adminhelper-runtime-v0.35.0.tar.gz"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.33.0' "$INST/.env"; } \
  && ok "unarmed pubkey still rejects a tampered bundle (checksum)" \
  || bad "unarmed path accepted a tampered bundle: rc=$rc"

# ── 14. pull fails after the swap → rollback to the installed state ──────────
# The pull runs after the files are swapped and every image is re-pinned. Stopping
# there left .env on the new version: the next run reported "up to date" while the
# containers still ran the old images. The stub fails the pull as a whole, so the
# rollback cannot depend on which image was missing.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst14"; make_install 0.33.0 "$SRC_OLD" "$INST"
cp "$INST/.env" "$WORK/inst14.env"
DLOG="$WORK/inst14.docker"
out=$(AH_TEST_PULL=1 AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -ne 0 ] && ok "pull failure exits non-zero" || bad "pull failure exit $rc"
cmp -s "$WORK/inst14.env" "$INST/.env" \
  && ok "pull failure restored .env (every image pin back on 0.33.0)" || bad "pull failure left .env changed"
{ grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" && cmp -s "$SRC_OLD/.env.example" "$INST/.env.example"; } \
  && ok "pull failure rolled back the runtime files" || bad "runtime files not rolled back"
grep -q 'FEHLER: Ziehen der Images fehlgeschlagen.*zurueckgerollt' <<<"$out" \
  && ok "pull failure message names the rollback" || bad "no rollback message"
{ grep -q '^compose pull' "$DLOG" && ! grep -q '^compose up -d' "$DLOG"; } \
  && ok "pull failure recreated no container" || bad "pull failure: docker calls $(tr '\n' ';' < "$DLOG")"

# ── 14b. the snapshot: built in the run's temp dir, kept in backups/ ─────────
# The name is predictable: a link standing there is replaced, not written through,
# and no working copy stays behind. A snapshot swapped in backups/ after the run
# wrote it changes nothing: the rollback unpacks the one in the temp dir. A link on
# the working name (AH_TEST_OD_HEX fixes it, as a racer who saw it would) stops the
# run before anything changes, and the link's target keeps content and mode.
INST="$WORK/inst14b"; make_install 0.33.0 "$SRC_OLD" "$INST"
mkdir -p "$INST/backups"; : > "$WORK/inst14b.victim"
for s in $(seq 0 59); do
  ln -s "$WORK/inst14b.victim" "$INST/backups/runtime-prev-$(date -u -d "+${s} seconds" +%Y%m%dT%H%M%SZ).tar.gz"
done
out=$(run_update "$INST" 2>&1); rc=$?
snap=$(cd "$INST/backups" && find . -maxdepth 1 -type f -name 'runtime-prev-*.tar.gz' -printf '%f\n')
{ [ $rc -eq 0 ] && [ ! -s "$WORK/inst14b.victim" ] && [ -n "$snap" ] \
    && [ "$(stat -c %a "$INST/backups/$snap")" = 600 ] \
    && [ -z "$(find "$INST/backups" -maxdepth 1 -name '.runtime-prev-*')" ]; } \
  && ok "the snapshot replaces a link on its name, owner-only, no work dir left" \
  || bad "snapshot write: rc=$rc snap=$snap victim=$(stat -c %s "$WORK/inst14b.victim")"
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst14c"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_PULL=1 AH_TEST_SNAP_SWAP=1 run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'zurueckgerollt' <<<"$out" && ! grep -q 'UNVOLLSTAENDIG' <<<"$out" \
    && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml"; } \
  && ok "a snapshot swapped in backups/ does not reach the rollback" \
  || bad "swapped snapshot: rc=$rc $out"
INST2="$WORK/inst14d"; make_install 0.33.0 "$SRC_OLD" "$INST2"
mkdir -p "$INST2/backups"; printf 'keep\n' > "$WORK/inst14d.victim"; chmod 644 "$WORK/inst14d.victim"
ln -s "$WORK/inst14d.victim" "$INST2/backups/.runtime-prev-00112233445566ff"
out=$(AH_TEST_OD_HEX=00112233445566ff run_update "$INST2" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Laufzeit-Snapshot fehlgeschlagen' <<<"$out" \
    && [ "$(cat "$WORK/inst14d.victim")" = keep ] && [ "$(stat -c %a "$WORK/inst14d.victim")" = 644 ] \
    && grep -q 'marker: 0.33.0' "$INST2/docker-compose.yml"; } \
  && ok "a link on the snapshot's working name stops the run, its target untouched" \
  || bad "link on the working name: rc=$rc victim=$(cat "$WORK/inst14d.victim") $out"

# ── 15. ...and the next run tries the update again ──────────────────────────
: > "$DLOG"
out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'Bereits auf der neuesten' <<<"$out" && grep -q 'Update 0.33.0 -> 0.34.0' <<<"$out"; } \
  && ok "after a pull failure the next run retries the update" || bad "no retry after a pull failure: rc=$rc"
{ grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.34.0' "$INST/.env" \
    && grep -q 'marker: 0.34.0' "$INST/docker-compose.yml"; } \
  && ok "the retry lands on 0.34.0" || bad "the retry did not land on 0.34.0"
# A working pull keeps today's order: pull, then recreate.
[ "$(grep -E '^compose (pull|up -d)' "$DLOG" | tr '\n' ';')" = "compose pull;compose up -d --wait --wait-timeout 600;" ] \
  && ok "a working pull is followed by the recreate" || bad "docker calls: $(tr '\n' ';' < "$DLOG")"

# ── 16. pull failure on a floating tag: the pins come back too ──────────────
# installed_version is "unknown" for :main, so no version to re-pin from — unless
# .env itself returns, the next run would call 0.34.0 current.
INST="$WORK/inst16"; make_install main "$SRC_OLD" "$INST"
cp "$INST/.env" "$WORK/inst16.env"
out=$(AH_TEST_PULL=1 run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && cmp -s "$WORK/inst16.env" "$INST/.env"; } \
  && ok "pull failure on :main restored the floating pins" || bad "floating pins not restored: rc=$rc"
{ ! grep -q unknown <<<"$out" && grep -q 'FEHLER: .*zurueckgerollt auf :main,' <<<"$out"; } \
  && ok "pull failure on :main names :main, not unknown" || bad "pull failure on :main: $out"

# ── 17. --no-rollback: a pull failure leaves the new files for inspection ────
INST="$WORK/inst17"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_PULL=1 run_update "$INST" --no-rollback 2>&1); rc=$?
# The pins reach .env only after the pull, so they stay on 0.33.0; the new runtime
# files stay for inspection.
{ [ $rc -ne 0 ] && grep -q 'FEHLER: Ziehen der Images fehlgeschlagen.*--no-rollback' <<<"$out" \
    && grep -q 'marker: 0.34.0' "$INST/docker-compose.yml" && pinned_on "$INST" 0.33.0; } \
  && ok "--no-rollback keeps the new files and the old pins after a pull failure" || bad "--no-rollback pull failure: rc=$rc"
# --redeploy would pull the old pins; --ref applies the release again.
{ grep -q 'FEHLER: Ziehen der Images fehlgeschlagen.*--no-rollback.*Image-Pins unveraendert.*--ref v0\.34\.0' <<<"$out" \
    && ! grep -q -- '--redeploy' <<<"$(grep 'FEHLER: ' <<<"$out")"; } \
  && ok "--no-rollback pull failure names --ref v0.34.0, not --redeploy" || bad "--no-rollback message: $out"

# ── 18. --redeploy: nothing is swapped, a failed pull only needs a message ───
INST="$WORK/inst18"; make_install 0.34.0 "$SRC_NEW" "$INST"
cp "$INST/.env" "$WORK/inst18.env"
DLOG="$WORK/inst18.docker"
out=$(AH_TEST_PULL=1 AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --redeploy 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'FEHLER: Ziehen der Images fehlgeschlagen' <<<"$out"; } \
  && ok "--redeploy pull failure exits with a message" || bad "--redeploy pull failure: rc=$rc"
{ cmp -s "$WORK/inst18.env" "$INST/.env" && grep -q '^compose pull' "$DLOG" && ! grep -q '^compose up -d' "$DLOG"; } \
  && ok "--redeploy pull failure recreated nothing" || bad "--redeploy pull failure: docker calls $(tr '\n' ';' < "$DLOG")"
out=$(run_update "$INST" --redeploy 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Re-Deploy fertig' <<<"$out"; } \
  && ok "--redeploy with a working pull still recreates" || bad "--redeploy: rc=$rc"

# ── 19. health-fail on a floating tag: the old pins come back, the rest stays ─
# installed_version is "unknown" for :main, so there is no version to re-pin from:
# left on 0.34.0, the next run called the install current while the old images
# ran on. The containers did run, so only the pin lines go back; the keys the
# migration added stay. An install from before the frps image has no FRPS_IMAGE
# line, and the rollback must not invent one.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst19"; make_install main "$SRC_OLD" "$INST"
sed -i '/^FRPS_IMAGE=/d' "$INST/.env"
grep -E '_IMAGE=' "$INST/.env" | sort > "$WORK/inst19.pins"
out=$(AH_TEST_HEALTH=1 run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -ne 0 ] && ok "health-fail on :main exits non-zero" || bad "health-fail on :main exit $rc"
{ ! grep -q unknown <<<"$out" && grep -q 'Update :main -> 0.34.0' <<<"$out" \
    && grep -q 'Image-Pins auf :main zurueck' <<<"$out" && grep -q 'FEHLER: .*zurueckgerollt auf :main\.' <<<"$out"; } \
  && ok "health-fail on :main names :main, not unknown" || bad "health-fail on :main: $out"
grep -E '_IMAGE=' "$INST/.env" | sort | cmp -s - "$WORK/inst19.pins" \
  && ok "health-fail on :main restored the floating pins (none added)" \
  || bad "floating pins after health-fail: $(grep -E '_IMAGE=' "$INST/.env" | tr '\n' ';')"
grep -q '^NEW_FEATURE_FLAG=on' "$INST/.env" \
  && ok "health-fail kept the keys the migration added" || bad "health-fail dropped the migrated keys"
{ [ "$(stat -c %a "$INST/.env")" = 600 ] && ! compgen -G "$INST/.env.ah-*" >/dev/null; } \
  && ok "the pin restore left .env at 0600 and no copy behind" \
  || bad "pin restore: .env mode $(stat -c %a "$INST/.env"), copies left: $(compgen -G "$INST/.env.ah-*" | tr '\n' ' ')"
grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
  && ok "health-fail on :main rolled back compose" || bad "compose not rolled back on :main"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'Bereits auf der neuesten' <<<"$out" \
    && grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.34.0' "$INST/.env"; } \
  && ok "after a floating health-fail the next run retries and lands on 0.34.0" \
  || bad "no retry after a floating health-fail: rc=$rc"

# ── 20. agent-repo refresh fails after the re-pin → rolled back like a pull ──
# update_agent_repo runs after every image is re-pinned and before the pull. Each
# way it can fail (HTTP error, checksum, unpack) stopped update.sh with .env on
# 0.34.0, and the next run called the install current. Nothing has run yet, so
# the whole .env comes back, and ./repo keeps the installed packages.
REPO_GOOD="$WORK/agent-repo-good.tar.gz"
tar czf "$REPO_GOOD" -C "$WORK/repostage" .
printf 'not a tarball\n' > "$WORK/agent-repo-garbage.tar.gz"
for how in http checksum unpack; do
  make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
  http=""
  case $how in
    http)     publish_agent_repo 0.34.0 "$REPO_GOOD"; http=500 ;;
    checksum) publish_agent_repo 0.34.0 "$REPO_GOOD" tamper ;;
    unpack)   publish_agent_repo 0.34.0 "$WORK/agent-repo-garbage.tar.gz" ;;
  esac
  INST="$WORK/inst20-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  mkdir -p "$INST/repo/dists"; printf 'repo-marker-0.33.0\n' > "$INST/repo/dists/Release"
  cp "$INST/.env" "$WORK/inst20-$how.env"
  DLOG="$WORK/inst20-$how.docker"; : > "$DLOG"
  out=$(AH_TEST_REPO_HTTP="$http" AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
  { [ $rc -ne 0 ] && grep -q 'FEHLER: .*zurueckgerollt' <<<"$out"; } \
    && ok "agent-repo failure ($how) exits with the rollback message" || bad "agent-repo failure ($how): rc=$rc"
  { cmp -s "$WORK/inst20-$how.env" "$INST/.env" && [ ! -e "$INST/.env.ah-new" ]; } \
    && ok "agent-repo failure ($how) restored .env" || bad "agent-repo failure ($how) left .env changed"
  grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
    && ok "agent-repo failure ($how) rolled back the runtime files" || bad "agent-repo failure ($how): compose not rolled back"
  grep -qx 'repo-marker-0.33.0' "$INST/repo/dists/Release" 2>/dev/null \
    && ok "agent-repo failure ($how) kept the installed ./repo" || bad "agent-repo failure ($how) changed ./repo"
  # The preflight's `compose version` proves the log is written at all.
  { grep -q '^compose version' "$DLOG" && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
    && ok "agent-repo failure ($how) touched no container" || bad "agent-repo failure ($how): docker calls $(tr '\n' ';' < "$DLOG")"
done
# Once the asset can be had, the next run retries instead of calling 0.34.0 current.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
publish_agent_repo 0.34.0 "$REPO_GOOD"
out=$(run_update "$WORK/inst20-http" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Update 0.33.0 -> 0.34.0' <<<"$out" \
    && grep -q 'repo-marker-0.34.0' "$WORK/inst20-http/repo/dists/Release"; } \
  && ok "after an agent-repo failure the next run retries and lands on 0.34.0" \
  || bad "no retry after an agent-repo failure: rc=$rc"

# ── 21. --no-rollback: an agent-repo failure leaves the new files, names the way on
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst21"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_REPO_HTTP=500 run_update "$INST" --no-rollback 2>&1); rc=$?
# The repo refresh comes before the pull, and the pins after it.
{ [ $rc -ne 0 ] && grep -q 'marker: 0.34.0' "$INST/docker-compose.yml" && pinned_on "$INST" 0.33.0 \
    && grep -q 'Image-Pins unveraendert' <<<"$out"; } \
  && ok "--no-rollback keeps the new state after an agent-repo failure" \
  || bad "--no-rollback agent-repo failure: rc=$rc $out"
# --redeploy never calls update_agent_repo: it would start 0.34.0 on the old ./repo.
msg=$(grep 'FEHLER: ' <<<"$out")
{ grep -q -- '--no-rollback.*\./repo.*--ref v0\.34\.0' <<<"$msg" && ! grep -q -- '--redeploy' <<<"$msg"; } \
  && ok "--no-rollback agent-repo failure names only --ref v0.34.0 and the ./repo state" \
  || bad "--no-rollback agent-repo message: $msg"

# ── 22. no .env: abort before the backup and the snapshot ────────────────────
INST="$WORK/inst22"; make_install 0.33.0 "$SRC_OLD" "$INST"
rm "$INST/.env"
out=$(run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
{ [ $rc -ne 0 ] && grep -q 'FEHLER: .env fehlt' <<<"$out"; } \
  && ok "missing .env aborts with its own message" || bad "missing .env: rc=$rc"
{ ! ls "$INST"/backups/*.tar.gz >/dev/null 2>&1 && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
    && [ ! -e "$INST/.env" ]; } \
  && ok "missing .env: no backup, no snapshot, nothing swapped" \
  || bad "missing .env: backups/ holds $(find "$INST/backups" -mindepth 1 -printf '%f ')"

# ── 23. the recreate fails → rolled back like a failed health check ─────────
# A failed `compose up` ended update.sh with .env on 0.34.0 and nothing rolled
# back: the next run called the install current. Some containers may have
# started on 0.34.0, so this takes the health-fail rollback (pins only, restart).
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst23"; make_install 0.33.0 "$SRC_OLD" "$INST"
DLOG="$WORK/inst23.docker"; : > "$DLOG"
out=$(AH_TEST_UP_FAIL_ONCE="$WORK/inst23.upfail" AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
{ [ $rc -ne 0 ] && grep -q 'FEHLER: stack start or health check failed (docker compose up --wait).*zurueckgerollt auf 0.33.0' <<<"$out"; } \
  && ok "a failed recreate exits with the rollback message" || bad "failed recreate: rc=$rc"
{ grep -qx 'SERVER_IMAGE=ghcr.io/admincave/adminhelper/server:0.33.0' "$INST/.env" \
    && grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.33.0' "$INST/.env" \
    && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml"; } \
  && ok "a failed recreate rolled back the pins and the runtime files" || bad "failed recreate: not rolled back"
[ "$(grep -c '^compose up -d' "$DLOG")" = 2 ] \
  && ok "a failed recreate restarts the installed state" || bad "failed recreate: docker calls $(tr '\n' ';' < "$DLOG")"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Update 0.33.0 -> 0.34.0' <<<"$out" && grep -q 'server:0.34.0' "$INST/.env"; } \
  && ok "after a failed recreate the next run retries and lands on 0.34.0" \
  || bad "no retry after a failed recreate: rc=$rc"

# ── 24. --no-rollback: a failed recreate stays, the message names the way on ─
# A bare re-run calls 0.34.0 current; --ref skips the downgrade guard.
INST="$WORK/inst24"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_UP_FAIL_ONCE="$WORK/inst24.upfail" run_update "$INST" --no-rollback 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.34.0' "$INST/.env" \
    && grep -q 'FEHLER: stack start or health check failed.*--no-rollback.*--redeploy.*--ref v0\.33\.0' <<<"$out"; } \
  && ok "--no-rollback after a failed recreate keeps the state, names --redeploy and --ref v0.33.0" \
  || bad "--no-rollback failed recreate: rc=$rc $out"
# The containers ran, so Alembic may have migrated the database already.
msg=$(grep 'FEHLER: ' <<<"$out")
grep -q 'Alembic.*\./scripts/restore\.sh \./backups/<neuestes>\.tar\.gz' <<<"$msg" \
  && ok "--no-rollback after a failed recreate names Alembic and restore.sh" || bad "--no-rollback failed recreate: $msg"

# ── 25. --no-rollback after a failed health check names the way on ──────────
INST="$WORK/inst25"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_HEALTH=1 run_update "$INST" --no-rollback 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'server:0.34.0' "$INST/.env" \
    && grep -q 'FEHLER: stack start or health check failed.*--no-rollback.*--redeploy.*--ref v0\.33\.0' <<<"$out"; } \
  && ok "--no-rollback health-fail names --redeploy and --ref v0.33.0" || bad "--no-rollback health-fail: rc=$rc $out"
msg=$(grep 'FEHLER: ' <<<"$out")
grep -q 'Alembic.*\./scripts/restore\.sh \./backups/<neuestes>\.tar\.gz' <<<"$msg" \
  && ok "--no-rollback health-fail names Alembic and restore.sh" || bad "--no-rollback health-fail: $msg"
# A floating tag has no release to name: --ref would pin a version, not :main.
INST="$WORK/inst25b"; make_install main "$SRC_OLD" "$INST"
out=$(AH_TEST_HEALTH=1 run_update "$INST" --no-rollback 2>&1); rc=$?
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q -- '--no-rollback.*--redeploy.*von Hand' <<<"$msg" && ! grep -q -- '--ref' <<<"$msg"; } \
  && ok "--no-rollback health-fail on :main names --redeploy and no --ref" || bad "--no-rollback health-fail on :main: $msg"
grep -q 'Alembic.*\./scripts/restore\.sh \./backups/<neuestes>\.tar\.gz' <<<"$msg" \
  && ok "--no-rollback health-fail on :main names Alembic and restore.sh" || bad "--no-rollback health-fail on :main: $msg"

# ── 26. a restore that fails is not reported as a rollback ──────────────────
# An mv that fails once the pull or the health check failed makes the .env
# restore fail; the closing message must say the rollback is incomplete, not
# "zurueckgerollt".
for how in pull health; do
  INST="$WORK/inst26-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  if [ "$how" = pull ]; then
    out=$(AH_TEST_ENV_LOCK="$WORK/envlock26-$how" AH_TEST_PULL=1 run_update "$INST" 2>&1); rc=$?
  else
    out=$(AH_TEST_ENV_LOCK="$WORK/envlock26-$how" AH_TEST_HEALTH=1 run_update "$INST" 2>&1); rc=$?
  fi
  echo "$out" | sed 's/^/    │ /'
  msg=$(grep 'FEHLER: ' <<<"$out")
  { [ $rc -ne 0 ] && grep -q 'WARN: .*UNVOLLSTAENDIG' <<<"$out" \
      && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && ! grep -q 'zurueckgerollt' <<<"$msg"; } \
    && ok "failed .env restore ($how): the closing message says incomplete" \
    || bad "failed .env restore ($how): rc=$rc $msg"
  grep -q 'stub: mv onto .env failed' <<<"$out" \
    && ok "failed .env restore ($how): the restore hit the failing mv" \
    || bad "failed .env restore ($how): the mv stub never refused"
  ! compgen -G "$INST/.env.ah-*" >/dev/null && ok "failed .env restore ($how): no .env.ah-* copy left" \
    || bad "failed .env restore ($how): copies left: $(compgen -G "$INST/.env.ah-*" | tr '\n' ' ')"
done

# ── 27. the installed state does not start again: the rollback is incomplete ─
# Every `compose up` fails, the rollback's restart of 0.33.0 too. Files and pins
# are back, but the old stack is not running, so that is no rollback either.
INST="$WORK/inst27"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_UP_FAIL=always run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'server:0.33.0' "$INST/.env" \
    && grep -q 'WARN: Start des Stands 0.33.0 fehlgeschlagen.*UNVOLLSTAENDIG' <<<"$out"; } \
  && ok "a failed restart of the installed state warns" || bad "failed restart of 0.33.0: rc=$rc"
{ grep -q 'stack start or health check failed.*UNVOLLSTAENDIG' <<<"$msg" && ! grep -q 'zurueckgerollt' <<<"$msg"; } \
  && ok "a failed restart of the installed state: the closing message says incomplete" \
  || bad "failed restart of 0.33.0: closing message '$msg'"
# The restart's own reason reaches the operator, as the first recreate's does.
[ "$(grep -c 'stub: up failed' <<<"$out")" = 2 ] \
  && ok "both failed starts show docker's reason" || bad "docker's reason swallowed: $out"

# ── 28. a .env write error in the migration → rolled back, .env as it was ────
# upsert_env filtered .env into a temp file with `|| true` and moved the result
# over .env: a grep that hit a full disk left a .env with nothing but the pins,
# and the update went on to "Fertig". Nothing has run yet, so the whole .env
# comes back and no container is touched.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst28"; make_install 0.33.0 "$SRC_OLD" "$INST"
cp "$INST/.env" "$WORK/inst28.env"
DLOG="$WORK/inst28.docker"; : > "$DLOG"
out=$(AH_TEST_GREP_ENOSPC=1 AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
{ [ $rc -ne 0 ] && grep -q 'FEHLER: \.env-Migration fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
  && ok "a .env write error exits with the rollback message" || bad ".env write error: rc=$rc"
cmp -s "$WORK/inst28.env" "$INST/.env" \
  && ok "a .env write error restored .env byte for byte" || bad ".env write error left .env changed"
left=$(find "$INST" -maxdepth 1 -name '.env*' ! -name .env ! -name .env.example -printf '%f ')
[ -z "$left" ] && ok "a .env write error left no copy of .env behind" || bad ".env write error left: $left"
grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
  && ok "a .env write error rolled back the runtime files" || bad ".env write error: compose not rolled back"
# The pull comes before the pin now and touches no container.
{ grep -q '^compose version' "$DLOG" && ! grep -q '^compose up -d' "$DLOG"; } \
  && ok "a .env write error touched no container" || bad ".env write error: docker calls $(tr '\n' ';' < "$DLOG")"
# --no-rollback: .env may be half migrated, so only --ref re-applies the release.
INST="$WORK/inst28b"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_GREP_ENOSPC=1 run_update "$INST" --no-rollback 2>&1); rc=$?
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q -- '\.env-Migration fehlgeschlagen.*--no-rollback.*--ref v0\.34\.0' <<<"$msg" \
    && ! grep -q -- '--redeploy' <<<"$msg"; } \
  && ok "--no-rollback .env write error names only --ref v0.34.0" || bad "--no-rollback .env write error: $msg"

# ── 29. a rollback removes what only the new release brought ────────────────
# tar only adds and overwrites: after a rollback from 0.36.0 a script only 0.36.0
# ships was still there, and so was an agent-repo file the installed ./repo never
# had. ./repo goes back in place, its inode (the gateway's bind mount) unchanged.
SRC_X="$WORK/src-0.36.0"; make_src 0.36.0 "$SRC_X"
printf '#!/usr/bin/env bash\necho new\n' > "$SRC_X/scripts/added-in-036.sh"
make_release 0.36.0 "$SRC_X" "$DL" "$API"
mkdir -p "$WORK/repo036/dists"
printf 'repo-marker-0.36.0\n' > "$WORK/repo036/dists/Release"; printf 'new\n' > "$WORK/repo036/dists/InRelease"
tar czf "$WORK/repo036.tar.gz" -C "$WORK/repo036" .
publish_agent_repo 0.36.0 "$WORK/repo036.tar.gz"
for how in health pull; do
  INST="$WORK/inst29-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  mkdir -p "$INST/repo/dists"; printf 'repo-marker-0.33.0\n' > "$INST/repo/dists/Release"
  files=$(cd "$INST" && find repo -type f | sort); inode=$(stat -c %i "$INST/repo")
  if [ "$how" = pull ]; then
    out=$(AH_TEST_PULL=1 run_update "$INST" --ref v0.36.0 2>&1); rc=$?
  else
    out=$(AH_TEST_HEALTH=1 run_update "$INST" --ref v0.36.0 2>&1); rc=$?
  fi
  echo "$out" | sed 's/^/    │ /'
  # The repo refresh in the output: the swap and the new ./repo did happen.
  { [ $rc -ne 0 ] && grep -q 'Aktualisiere Paket-Repo' <<<"$out" \
      && grep -q 'FEHLER: .*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
    && ok "$how failure after the swap to 0.36.0 exits with the rollback message" || bad "$how failure on 0.36.0: rc=$rc"
  [ ! -e "$INST/scripts/added-in-036.sh" ] \
    && ok "$how rollback removed the script only 0.36.0 ships" || bad "$how rollback left scripts/added-in-036.sh"
  { [ "$(cd "$INST" && find repo -type f | sort)" = "$files" ] \
      && grep -qx 'repo-marker-0.33.0' "$INST/repo/dists/Release"; } \
    && ok "$how rollback put ./repo back as it was" \
    || bad "$how rollback: ./repo holds $(cd "$INST" && find repo -type f | sort | tr '\n' ' ')"
  [ "$(stat -c %i "$INST/repo")" = "$inode" ] \
    && ok "$how rollback kept the inode of ./repo" || bad "$how rollback replaced ./repo"
done
# Without a ./repo before the update, the one the update created stays empty.
INST="$WORK/inst29-norepo"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_HEALTH=1 run_update "$INST" --ref v0.36.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Aktualisiere Paket-Repo' <<<"$out" \
    && [ -d "$INST/repo" ] && [ -z "$(find "$INST/repo" -mindepth 1)" ]; } \
  && ok "a rollback leaves the ./repo the update created empty" \
  || bad "rollback without a prior ./repo: rc=$rc, ./repo holds $(find "$INST/repo" -mindepth 1 -printf '%P ' 2>&1)"

# ── 30. a '${' compose cannot read stops update.sh before anything changes ───
# compose ends every call that reads .env with "Invalid template" when a value
# holds a '${' that starts no valid placeholder. update.sh ran on through backup,
# swap and re-pin and failed only at the pull; now it stops before the first
# compose call, names the line and keeps the key and the value (either may be a
# secret) out: zz9pasted is a secret pasted by mistake, read as a key.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
# The '${' is the point: literal .env lines, not expansions.
# shellcheck disable=SC2016
ENV_BAD=('SMTP_PASSWORD=zz9probe${q' 'SMTP_PASSWORD=zz9probe${}cd' 'SMTP_PASSWORD=zz9probe${1x}cd'
  'SMTP_PASSWORD=zz9probe${cd}${' 'SMTP_PASSWORD=zz9probe#${' 'export X=zz9probe${' 'X: zz9probe${'
  'zz9pasted=zz9probe${q')
# The line goes at the end of a fresh 0.33.0 install, the update runs in $2 mode;
# leaves out=, rc=, msg= (the FEHLER line), lineno= (the line's number) and DLOG=
# for the assertions.
run_env_case() {
  local line="$1" dir="$2"; shift 2
  INST="$dir"; make_install 0.33.0 "$SRC_OLD" "$INST"
  printf '%s\n' "$line" >> "$INST/.env"; cp "$INST/.env" "$INST.env"; lineno=$(wc -l < "$INST/.env")
  DLOG="$INST.docker"; : > "$DLOG"
  out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" "$@" 2>&1); rc=$?
  msg=$(grep 'FEHLER: ' <<<"$out")
}
# Exit, message (the one about '${', or the pattern $4), nothing of the value,
# nothing changed, no backup or snapshot, no docker call but `compose version`.
assert_env_stop() {
  local line="$1" what="$2" re="${3:-}"
  [ -n "$re" ] \
    || re="FEHLER: \.env: the value starting in line $lineno holds a '\\\${' that starts no valid placeholder.*Invalid template"
  { [ $rc -ne 0 ] && grep -q "$re" <<<"$msg"; } \
    && ok "$what [$line] stops with the line number in the message" || bad "$what [$line]: rc=$rc $out"
  ! grep -q zz9 <<<"$out" \
    && ok "$what [$line] keeps the value out of the output" || bad "$what [$line] printed the value: $out"
  { cmp -s "$INST.env" "$INST/.env" && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
      && ! ls "$INST"/backups/*.tar.gz >/dev/null 2>&1 && ! grep -qvxE 'compose (version|up --help)' "$DLOG"; } \
    && ok "$what [$line] changed nothing: no backup, no snapshot, no compose call" \
    || bad "$what [$line]: backups/ holds $(find "$INST/backups" -mindepth 1 -printf '%f ') docker calls $(tr '\n' ';' < "$DLOG")"
}
n=0
for line in "${ENV_BAD[@]}"; do
  n=$((n + 1))
  run_env_case "$line" "$WORK/inst30-$n"
  assert_env_stop "$line" "update"
done
for mode in --redeploy --check; do
  run_env_case "${ENV_BAD[0]}" "$WORK/inst30${mode#-}" "$mode"
  assert_env_stop "${ENV_BAD[0]}" "$mode"
done
# A quote that never closes ends every compose call as well, and compose's message
# quotes the value: update.sh stops the same way and names the line.
run_env_case 'SMTP_PASSWORD="zz9secret' "$WORK/inst30-quote"
assert_env_stop 'SMTP_PASSWORD="zz9secret' "update" \
  "FEHLER: \.env: the value starting in line $lineno has a quote that is never closed"
# A '$' before a name that is not set: compose warns on every call and quotes the
# name, which is part of the value; a ${NAME?WORD} that fails quotes WORD.
# shellcheck disable=SC2016
for line in 'SMTP_PASSWORD=zz9a$zz9b' 'SMTP_PASSWORD=ab${zz9b?zz9c}'; do
  run_env_case "$line" "$WORK/inst30-var$((++n))"
  assert_env_stop "$line" "update" \
    "FEHLER: \.env: the value starting in line $lineno holds a '\\\$' that docker compose reads as a variable that is not set"
done

# ── 31. a '$' compose can read does not stop the update ─────────────────────
# shellcheck disable=SC2016
ENV_GOOD=('SMTP_PASSWORD=ab$$cd' "SMTP_PASSWORD='ab\${cd'" 'SMTP_PASSWORD="ab$$"' 'SMTP_PASSWORD=ab${DOMAIN}x'
  'SMTP_PASSWORD=ab${ZZ:-${DOMAIN}}' 'SMTP_PASSWORD=ab #${' '# X=${' 'SMTP_PASSWORD=ab$DOMAIN'
  'SMTP_PASSWORD=ab${ZZ:+$YY}')
n=0
for line in "${ENV_GOOD[@]}"; do
  n=$((n + 1))
  run_env_case "$line" "$WORK/inst31-$n"
  # The pull and the recreate in the docker log: the log the stops above are
  # checked against does record compose calls.
  { [ $rc -eq 0 ] && grep -q 'server:0.34.0' "$INST/.env" && grep -q '^compose pull' "$DLOG" \
      && grep -q '^compose up -d' "$DLOG"; } \
    && ok "update with [$line] runs through" || bad "update with [$line]: rc=$rc $out"
done

# ── 32. the check says no exactly where the real `docker compose` says no ────
# Differential: for every line, update.sh --check fails iff `docker compose config
# -q` fails in the same install dir. The extra lines are forms compose was probed
# with: a space or '/' in the name, an open default, a double-quoted '${', a key
# with blanks, a backslash (escapes in double quotes only), more '$$' runs, text
# after a closing quote (compose reads it as the next assignment). The
# DOCKER_HOST is a dead socket: compose judges the .env without a daemon.
# shellcheck disable=SC2016
ENV_MORE=('X=ab${a b}cd' 'X=ab${x/y/z}cd' 'X=ab${cd:-${ef}' 'X="ab${cd"' '  X = ab${ '
  'X=ab\${' 'X="ab\\${"' 'X= #${' 'X="ab${cd" # c'
  'X=ab$${cd' 'X=ab$$$${' 'X=ab${ZZ:-$DOMAIN}' 'X=ab$1cd' 'X=ab$' 'X="ab\${cd"' 'X="ab\"\${"'
  'X=ab${ZZ:-$${}' "X='ab\${cd' # c" 'X="ab" #${'
  'X="ab" Y=${' "X='ab' Y=\${" 'X="ab"Y=${' 'X="ab" Y=${DOMAIN}' 'X="ab" Y="a" Z=${')
# A quoted value runs over several lines up to its closing quote. Its next lines
# are part of it, not keys of their own: `zz9frag: ab${q` is literal text in single
# quotes, a '${' of P in double quotes. A placeholder ends at the line end.
ENV_MULTI=($'P=\'line1\nzz9frag: ab${q\n\'' $'P="line1\nzz9frag=ab${q\n"' $'P="line1\nzz9frag=${DOMAIN}\n"'
  $'P=\'a\\\'b\nzz9frag: ab${q\n\'' $'P="a ${ZZ:-\nb}"' $'P=\'a\n  b\'\nQ=ab${q'
  $'P=\'a\nb\' Q=ab${q' $'P="a\nb" Q=${DOMAIN}')
# Appends $1 to a fresh install's .env and holds --check against `docker compose
# config -q` there; leaves shown=, base= (the lines before $1), out=, ours=, theirs=.
DIFF_ENV=()
# Compose 2.38.2 also warns about a name in a default or an alternative it does not
# evaluate, v5.6.1 does not; the value is the same in both. For these lines only
# compose's exit counts.
# shellcheck disable=SC2016
ENV_LAZY=('SMTP_PASSWORD=ab${ZZ:+$YY}' 'X=ab${zz9q+$zz9r}' 'X=ab${DOMAIN:-$zz9r}' 'X=ab${DOMAIN:?$zz9r}'
  $'E=\nX=${E:+$zz9r}')
# shellcheck disable=SC2016
ENV_V58=('=zz9v' '=ab$zz9q' ' =zz9v')
env_differential() {
  local line="$1"
  n=$((n + 1)); shown=${line//$'\n'/\\n}
  INST="$WORK/inst32-$n"; make_install 0.33.0 "$SRC_OLD" "$INST"
  base=$(wc -l < "$INST/.env")
  printf '%s\n' "$line" >> "$INST/.env"
  # DIFF_ENV: variables both calls see in their environment (NAME=VALUE).
  out=$(for kv in "${DIFF_ENV[@]}"; do export "${kv?}"; done; run_update "$INST" --check 2>&1); ours=$?
  ( for kv in "${DIFF_ENV[@]}"; do export "${kv?}"; done
    cd "$INST" && DOCKER_HOST="unix://$WORK/no-docker.sock" "$AH_TEST_REAL_DOCKER" compose config -q ) \
    >/dev/null 2>"$INST.compose"; theirs=$?
  # compose's warning about a variable that is not set counts as its no: it quotes
  # a part of the value and drops it.
  local lazy=0 l
  for l in "${ENV_LAZY[@]}"; do [ "$l" != "$line" ] || lazy=1; done
  [ "$lazy" -eq 1 ] || ! grep -q 'variable is not set' "$INST.compose" || theirs=1
  for l in "${ENV_V58[@]}"; do [ "$l" != "$line" ] || [ "$COMPOSE_V58" -eq 1 ] || theirs=1; done
  # A refusal has to be the check's own, not --check failing for another reason.
  { [ "$((ours != 0))" = "$((theirs != 0))" ] \
      && { [ "$ours" -eq 0 ] || grep -qE 'FEHLER: \.env: the (value starting|entry) in line' <<<"$out"; }; } \
    && ok "[$shown]: --check and docker compose agree ($([ "$theirs" -eq 0 ] && echo accepted || echo rejected))" \
    || bad "[$shown]: --check rc=$ours, docker compose config rc=$theirs ($(head -c 200 "$INST.compose")) $out"
}
n=0
for line in "${ENV_BAD[@]}" "${ENV_GOOD[@]}" "${ENV_MORE[@]}" "${ENV_MULTI[@]}"; do
  env_differential "$line"
  # A refusal names the key of the value's first line, and nothing of the lines
  # after it shows up in the output.
  case $line in
    *zz9frag*)
      { ! grep -q zz9frag <<<"$out" && { [ "$ours" -eq 0 ] || grep -q "the value starting in line $((base + 1)) holds" <<<"$out"; }; } \
        && ok "[$shown]: the output holds nothing of the value's next lines" || bad "[$shown]: $out" ;;
  esac
done
# A '$' before a name: compose takes the keys above it in .env (DOMAIN) and the
# environment (HOME) as set, a later key or a key without a value not; a default,
# an alternative and a WORD count only where compose evaluates them; with ':' an
# empty value counts as not set. A refusal names the line, never the name or WORD.
# shellcheck disable=SC2016
ENV_VARS=('X=ab$zz9q' 'X=ab${zz9q}' 'X="ab$zz9q"' 'X=ab${zz9q?zz9w}' 'X=ab${zz9q:?zz9w}' 'X=ab$HOME'
  'X=ab$DOMAIN' 'X=ab${zz9q:-d}' 'X=ab${zz9q+$zz9r}' 'X=ab${zz9q:-$zz9r}' 'X=ab${DOMAIN:-$zz9r}'
  'X=ab${DOMAIN:+$zz9r}' 'X=ab${DOMAIN:?$zz9r}' 'X=ab${zz9q-${zz9r?zz9w}}' 'X=ab$$zz9q' 'X=$zz9q # c'
  $'E=\nX=${E?zz9w}' $'E=\nX=${E:?zz9w}' $'E=\nX=${E:-$zz9r}' $'E=\nX=${E:+$zz9r}' $'zz9q\nX=$zz9q'
  $'X=$zz9l\nzz9l=1' $'E=\'v\'\nX=${E:?zz9w}' $'X=a\nX=${X:?zz9w}')
# The environment ranks above a key of the file: empty there, a key set above
# does not help; set there, a key left empty above does not count.
ENV_VARS_ENV=('zz9e=|'$'zz9e=v\nX=${zz9e:?zz9w}' 'zz9e=|'$'zz9e=v\nX=${zz9e:-$zz9r}'
  'zz9e=v|'$'zz9e=\nX=${zz9e:+$zz9r}' 'zz9e=v|'$'zz9e=\nX=${zz9e:?zz9w}')
for line in "${ENV_VARS[@]}" "${ENV_VARS_ENV[@]}"; do
  case $line in zz9e=*'|'*) DIFF_ENV=("${line%%|*}"); line=${line#*|} ;; *) DIFF_ENV=() ;; esac
  env_differential "$line"
  [ "$ours" -ne 0 ] || continue
  { grep -qE "the value starting in line $((base + 1))|the value starting in line $((base + 2))" <<<"$out" \
      && ! grep -q zz9 <<<"$out"; } \
    && ok "[$shown]: the refusal names the line and nothing of the value" || bad "[$shown]: $out"
done
DIFF_ENV=()
# Quotes and keys: a quote never closed, text after a closing quote that is no key,
# and a key compose does not take end every compose call too, and compose's message
# quotes the line. A refusal of a value (SMTP_PASSWORD, P) names the line it starts
# in, also for an error after a closing quote, else the line of the entry, and
# nothing marked zz9. Then:
# a key line after a value over two lines (its number counts them), text after a
# quote closed one line down, a tab in a key (skipped like a blank), and blanks
# beyond ASCII that compose skips in front of a statement, after "export" and in
# front of a value (U+00A0, U+2007, U+202F, U+2003), whatever the caller's locale.
# shellcheck disable=SC2016
ENV_KEYS=('SMTP_PASSWORD="zz9secret' "SMTP_PASSWORD='zz9secret" 'SMTP_PASSWORD="zz9sec${ret'
  "P='zz9ab'zz9cd'zz9ef\${q'" 'P="zz9ab"zz9cd"zz9ef"' '"SMTP_PASSWORD"=zz9secret' 'zz9stray!line'
  'SMTP PASSWORD=zz9secret' 'P="zz9ab"zz9cd' 'a.b-c[0]=zz9v' 'zz9strayline'
  "P='zz9a'zz9b=\"zz9c" "P='zz9a'zz9b='zz9c'zz9d!" "P='zz9a'zz9b=zz9c\${q"
  $'Q="zz9a\nzz9b"\nzz9bad!key' $'P="zz9a\nzz9b"zz9c"' $'SMTP\tPASSWORD=zz9v'
  $'\xc2\xa0# zz9c' $'\xc2\xa0export K=zz9v' $'P="zz9a"\xc2\xa0# c' $'\xe2\x80\x87# zz9c'
  $'\xe2\x80\xaf# zz9c' $'\xe2\x80\x83# zz9c' $'X=\xc2\xa0\'zz9${q\'' '=zz9v' '=ab$zz9q' ' =zz9v')
# Characters beyond ASCII in a key are judged under C.UTF-8; without it test 39
# ends the run with 75. A BOM within .env, a no-break space before the '=', a
# U+2000 after "export " (compose skips it in front of a statement, not there).
[ "$(LC_ALL=C.UTF-8 locale charmap 2>/dev/null)" != UTF-8 ] \
  || ENV_KEYS+=('ÄKEY=zz9v' $'\xef\xbb\xbfSMTP_PASSWORD=zz9v' $'X \xc2\xa0=zz9v'
    $'export \xe2\x80\x80K=zz9v')
for line in "${ENV_KEYS[@]}"; do
  env_differential "$line"
  [ "$ours" -ne 0 ] || continue
  case $line in
    SMTP_PASSWORD=*|P=*) want="the value starting in line $((base + 1)) " ;;
    *) want="the entry in line $((base + $(grep -c '' <<<"$line"))) " ;;
  esac
  { grep -qF "$want" <<<"$out" && ! grep -q zz9 <<<"$out"; } \
    && ok "[$shown]: the refusal names '${want% }' and nothing of the value" || bad "[$shown]: $out"
done
# A BOM at the start of .env is compose's to drop, not a character of the first key
# (bom); the last line, without a line break and without '=' or ':', is a key like
# any other since compose v5.8.0: a name alone passes (eof), a space in it is an
# error (eof-space), and the refusal names the line and nothing of it.
for how in bom eof eof-space; do
  INST="$WORK/inst32-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  case $how in
    bom) sed -i '1s/^/\xef\xbb\xbf/' "$INST/.env" ;;
    eof) printf 'zz9a' >> "$INST/.env" ;;
    eof-space) printf 'zz9a zz9b' >> "$INST/.env" ;;
  esac
  base=$(grep -c '' "$INST/.env")
  out=$(run_update "$INST" --check 2>&1); ours=$?
  ( cd "$INST" && DOCKER_HOST="unix://$WORK/no-docker.sock" "$AH_TEST_REAL_DOCKER" compose config -q ) \
    >/dev/null 2>"$INST.compose"; theirs=$?
  if [ "$how" = eof-space ]; then
    { [ "$ours" -ne 0 ] && { [ "$COMPOSE_V58" -eq 0 ] || [ "$theirs" -ne 0 ]; } \
        && grep -qF "the entry in line $base " <<<"$out" && ! grep -q zz9 <<<"$out"; } \
      && ok "$how: --check refuses the .env, names line $base and nothing of it" \
      || bad "$how: --check rc=$ours, docker compose config rc=$theirs $out"
  else
    { [ "$ours" -eq 0 ] && [ "$theirs" -eq 0 ]; } \
      && ok "$how: --check and docker compose accept the .env" \
      || bad "$how: --check rc=$ours, docker compose config rc=$theirs $out"
  fi
done
# Without a UTF-8 locale env_key_ok lets a character beyond ASCII pass, so a key of
# such characters alone is no empty key. The probe that finds the locale is turned
# off in a copy of the function, as glibc keeps C.UTF-8 built in.
KEY_FN="$WORK/env_key_ok.sh"
sed -n '/^env_key_ok() {/,/^}/p' "$REAL_UPDATE" | sed "s/probe=\\$'\\\\xc3\\\\x84'/probe=xx/" > "$KEY_FN"
# shellcheck disable=SC1090
if grep -q 'probe=xx' "$KEY_FN" && . "$KEY_FN"; then
  rc=0; env_key_ok $'\xc3\x84\xc3\x96' || rc=$?
  [ "$rc" -eq 0 ] && ok "without UTF-8 a key beyond ASCII alone passes" || bad "without UTF-8: a key beyond ASCII alone rc=$rc"
  rc=0; env_key_ok '' || rc=$?
  [ "$rc" -ne 0 ] && ok "without UTF-8 an empty key is refused" || bad "without UTF-8: an empty key rc=$rc"
else
  bad "env_key_ok could not be taken from update.sh with its probe turned off"
fi
# Such a key may still be blanks only: trimmed, it is empty, and the check refuses it
# like any bad key instead of using it as an array index (R-1821). The whole .env check
# runs from a copy with the probe turned off, under C.UTF-8: only there [[:space:]] knows
# U+2003, whatever the caller's locale. Without C.UTF-8 the test ends with 75.
BLANK_SKIP=""
CHECK_FN="$WORK/env_check.sh"; CHECK_DIR="$WORK/env-check-blank"; mkdir -p "$CHECK_DIR"
sed -n '/^# >>> env check/,/^# <<< env check$/p' "$REAL_UPDATE" | sed "s/probe=\\$'\\\\xc3\\\\x84'/probe=xx/" > "$CHECK_FN"
printf 'A=1\nexport \xe2\x80\x83=zz9v\n' > "$CHECK_DIR/.env"
if [ "$(LC_ALL=C.UTF-8 locale charmap 2>/dev/null)" != UTF-8 ]; then
  BLANK_SKIP="the case of a key of blanks only needs the locale C.UTF-8, this system has none"
  echo "  SKIP $BLANK_SKIP"
elif grep -q 'probe=xx' "$CHECK_FN"; then
  # shellcheck disable=SC1090
  out=$( export LC_ALL=C.UTF-8 && cd "$CHECK_DIR" && die() { echo "FEHLER: $*"; exit 1; } && . "$CHECK_FN" && check_env_templates 2>&1 ); rc=$?
  { [ "$rc" -ne 0 ] && grep -qF "the entry in line 2 has a key docker compose rejects" <<<"$out" && ! grep -q zz9 <<<"$out"; } \
    && ok "with the UTF-8 probe off a key of blanks only is refused with its line" || bad "probe off: a key of blanks only rc=$rc out=[$out]"
else
  bad "the .env check could not be taken from update.sh with its probe turned off"
fi

# ── 33. a failing part of the .env migration rolls back like the re-pin (28) ──
# Only the re-pin had a test: an init-secrets.sh that fails, or a key check whose
# grep fails (exit 2), went unchecked, so dropping the `|| return 1` or the
# `*) return 1` behind them left the suite green.
SRC_IS="$WORK/src-0.37.0"; make_src 0.37.0 "$SRC_IS"
printf '#!/usr/bin/env bash\necho "stub: init-secrets failed" >&2; exit 1\n' > "$SRC_IS/scripts/init-secrets.sh"
make_release 0.37.0 "$SRC_IS" "$DL" "$API"
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
for how in init-secrets key-check; do
  INST="$WORK/inst33-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  cp "$INST/.env" "$INST.env"; DLOG="$INST.docker"; : > "$DLOG"
  if [ "$how" = init-secrets ]; then
    out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.37.0 2>&1); rc=$?
  else
    out=$(AH_TEST_GREP_KEY_FAIL=1 AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.34.0 2>&1); rc=$?
  fi
  echo "$out" | sed 's/^/    │ /'
  { [ $rc -ne 0 ] && grep -q 'FEHLER: \.env-Migration fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
    && ok "a failing $how exits with the rollback message" || bad "failing $how: rc=$rc"
  { cmp -s "$INST.env" "$INST/.env" && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml"; } \
    && ok "a failing $how restored .env and the runtime files" || bad "failing $how: not rolled back"
  { grep -q '^compose version' "$DLOG" && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
    && ok "a failing $how touched no container" || bad "failing $how: docker calls $(tr '\n' ';' < "$DLOG")"
done

# ── 34. a failed step of the snapshot restore makes the rollback incomplete ──
# restore_snapshot counts each failed step (rm, find -delete, tar). Nothing tested
# that count, so a dropped `|| rc=1` would report a rollback that left the new
# ./repo in place. The release has no agent-repo asset, so the only `find -delete`
# is the restore's.
for how in pull health; do
  INST="$WORK/inst34-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  mkdir -p "$INST/repo/dists"; printf 'repo-marker-0.33.0\n' > "$INST/repo/dists/Release"
  if [ "$how" = pull ]; then
    out=$(AH_TEST_FIND_FAIL=1 AH_TEST_PULL=1 run_update "$INST" 2>&1); rc=$?
  else
    out=$(AH_TEST_FIND_FAIL=1 AH_TEST_HEALTH=1 run_update "$INST" 2>&1); rc=$?
  fi
  echo "$out" | sed 's/^/    │ /'
  msg=$(grep 'FEHLER: ' <<<"$out")
  { [ $rc -ne 0 ] && grep -q 'stub: find failed' <<<"$out" \
      && grep -q 'WARN: Snapshot-Restore fehlgeschlagen.*UNVOLLSTAENDIG' <<<"$out" \
      && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && ! grep -q 'zurueckgerollt' <<<"$msg"; } \
    && ok "a failed find -delete in the $how rollback: the closing message says incomplete" \
    || bad "failed find -delete ($how): rc=$rc $msg"
done

# ── 35. a failed swap of the runtime files rolls back like a failed migration ─
# The swap ran unchecked under set -e: a copy that hit a full disk, a directory in
# the way of a copy or an rm that failed ended update.sh with the tool's message,
# half the files swapped and nothing rolled back. 0.38.0 has its own .env.example
# and a script only it ships; it no longer ships install.sh and uninstall.sh, which
# the swap removes in that order once every file is placed. The copy of
# scripts/restore.sh comes after .env.example, the compose and added-in-038.sh.
SRC_SW="$WORK/src-0.38.0"; make_src 0.38.0 "$SRC_SW"
printf 'ADDED_IN_038=on\n' >> "$SRC_SW/.env.example"
printf '#!/usr/bin/env bash\necho new\n' > "$SRC_SW/scripts/added-in-038.sh"
rm "$SRC_SW/scripts/install.sh" "$SRC_SW/scripts/uninstall.sh"
make_release 0.38.0 "$SRC_SW" "$DL" "$API"
for how in cp dir rm; do
  INST="$WORK/inst35-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
  cp "$INST/.env" "$INST.env"; DLOG="$INST.docker"; : > "$DLOG"
  case $how in
    cp)  stub='stub: cp failed'
         out=$(AH_TEST_CP_FAIL=scripts/restore.sh AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.38.0 2>&1); rc=$? ;;
    dir) stub=''; mkdir "$INST/scripts/restore.sh.ah-new"
         out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.38.0 2>&1); rc=$? ;;
    rm)  stub='stub: rm failed'
         out=$(AH_TEST_RM_FAIL=scripts/uninstall.sh AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.38.0 2>&1); rc=$? ;;
  esac
  echo "$out" | sed 's/^/    │ /'
  { [ $rc -ne 0 ] && { [ -z "$stub" ] || grep -q "$stub" <<<"$out"; } \
      && grep -q 'FEHLER: Tausch der Laufzeit-Dateien fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
    && ok "a failed swap ($how) exits with the rollback message" || bad "failed swap ($how): rc=$rc"
  cmp -s "$INST.env" "$INST/.env" \
    && ok "a failed swap ($how) left .env byte for byte" || bad "failed swap ($how) changed .env"
  { grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" && cmp -s "$SRC_OLD/.env.example" "$INST/.env.example" \
      && [ ! -e "$INST/scripts/added-in-038.sh" ]; } \
    && ok "a failed swap ($how) rolled back the runtime files, the script only 0.38.0 ships is gone" \
    || bad "failed swap ($how): runtime files not rolled back"
  { cmp -s "$SRC_OLD/scripts/install.sh" "$INST/scripts/install.sh" \
      && cmp -s "$SRC_OLD/scripts/uninstall.sh" "$INST/scripts/uninstall.sh"; } \
    && ok "a failed swap ($how) kept the scripts 0.38.0 no longer ships" \
    || bad "failed swap ($how): scripts/ holds $(find "$INST/scripts" -mindepth 1 -printf '%f ')"
  # Neither the copy cp left half written nor anything in the directory in the way.
  left=$(cd "$INST" && find . \( -name '*.ah-new' ! -type d \) -o -path './scripts/restore.sh.ah-new/*' | tr '\n' ' ')
  [ -z "$left" ] && ok "a failed swap ($how) left no copy behind" || bad "failed swap ($how) left: $left"
  { grep -q '^compose version' "$DLOG" && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
    && ok "a failed swap ($how) touched no container" || bad "failed swap ($how): docker calls $(tr '\n' ';' < "$DLOG")"
done

# ── 36. --no-rollback: a failed swap leaves the files, .env was never touched ─
# The swap comes before the migration, so .env still holds the old pins: the text
# names no new ones, and only --ref brings the release back (--redeploy would start
# the old images on the half new compose).
INST="$WORK/inst36"; make_install 0.33.0 "$SRC_OLD" "$INST"
cp "$INST/.env" "$INST.env"
out=$(AH_TEST_CP_FAIL=scripts/restore.sh run_update "$INST" --ref v0.38.0 --no-rollback 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'stub: cp failed' <<<"$out" && grep -q 'marker: 0.38.0' "$INST/docker-compose.yml" \
    && [ -e "$INST/scripts/added-in-038.sh" ] && [ ! -e "$INST/scripts/restore.sh.ah-new" ] \
    && cmp -s "$INST.env" "$INST/.env"; } \
  && ok "--no-rollback keeps the files of a failed swap and the old .env" \
  || bad "--no-rollback failed swap: rc=$rc, compose $(head -1 "$INST/docker-compose.yml")"
{ grep -q -- 'Tausch der Laufzeit-Dateien fehlgeschlagen.*--no-rollback.*--ref v0\.38\.0' <<<"$msg" \
    && ! grep -q 'Image-Pins' <<<"$msg" && ! grep -q -- '--redeploy' <<<"$msg"; } \
  && ok "--no-rollback failed swap names --ref v0.38.0 and no new pins" || bad "--no-rollback failed swap: $msg"

# ── 37. a failed rm or tar in the snapshot restore: the rollback is incomplete ─
# Test 34 holds the count to the find -delete only, so dropping the `|| rc=1`
# behind the rm of a path the update added, or behind the tar that unpacks the
# snapshot, still reported a rollback. The rm fails for the script only 0.36.0
# ships (29), which then stays; the tar unpacks nothing, so 0.36.0's files stay.
for step in rm tar; do
  for how in pull health; do
    INST="$WORK/inst37-$step-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
    rmfail=""; tarfail=""; pull=0; health=0
    case $step in
      rm)  rmfail=scripts/added-in-036.sh ;;
      tar) tarfail=1 ;;
    esac
    case $how in
      pull)   pull=1 ;;
      health) health=1 ;;
    esac
    out=$(AH_TEST_RM_FAIL="$rmfail" AH_TEST_TAR_FAIL="$tarfail" AH_TEST_PULL=$pull AH_TEST_HEALTH=$health \
      run_update "$INST" --ref v0.36.0 2>&1); rc=$?
    echo "$out" | sed 's/^/    │ /'
    msg=$(grep 'FEHLER: ' <<<"$out")
    { [ $rc -ne 0 ] && grep -q "stub: $step failed" <<<"$out" \
        && grep -q 'WARN: Snapshot-Restore fehlgeschlagen.*UNVOLLSTAENDIG' <<<"$out" \
        && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && ! grep -q 'zurueckgerollt' <<<"$msg"; } \
      && ok "a failed $step in the $how rollback: the closing message says incomplete" \
      || bad "failed $step ($how): rc=$rc $msg"
    case $step in
      rm)  [ -e "$INST/scripts/added-in-036.sh" ] ;;
      tar) grep -q 'marker: 0.36.0' "$INST/docker-compose.yml" ;;
    esac \
      && ok "a failed $step in the $how rollback: files of 0.36.0 are still in place, as the message says" \
      || bad "failed $step ($how): compose $(head -1 "$INST/docker-compose.yml"), scripts/ holds $(find "$INST/scripts" -mindepth 1 -printf '%f ')"
  done
done

# ── 38. a migration that cannot append to .env or read .env.example ─────────
# Only the key check and init-secrets.sh (33) and the re-pin (28) had a test:
# without the `|| return 1` behind the append of a new key or behind the read of
# the new .env.example, the migration went on, re-pinned the images and the update
# ended in "Fertig" without NEW_FEATURE_FLAG. Both are the shell's own redirections,
# so the mv wrapper takes the right away once the swap has placed .env.example.
# File rights do not bind root (CAP_DAC_OVERRIDE): there the cases cannot run, and
# not run is not green, so the test then ends with 75.
RIGHTS_SKIP=""
probe="$WORK/rights-probe"; : > "$probe"; chmod 000 "$probe"
if ( : >> "$probe" ) 2>/dev/null || ( : < "$probe" ) 2>/dev/null; then
  RIGHTS_SKIP="test 38 (the migration cannot append to .env or read .env.example) needs a user that file rights bind, $(id -un) is not one"
  echo "  SKIP $RIGHTS_SKIP"
else
  for how in append read; do
    INST="$WORK/inst38-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
    cp "$INST/.env" "$INST.env"; DLOG="$INST.docker"; : > "$DLOG"
    case $how in
      append) lock="env";     file=.env;         what="append to .env" ;;
      read)   lock="example"; file=.env.example; what="read .env.example" ;;
    esac
    # LC_ALL=C: the shell's "Permission denied" untranslated.
    out=$(LC_ALL=C AH_TEST_MV_LOCK=$lock AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.34.0 2>&1); rc=$?
    echo "$out" | sed 's/^/    │ /'
    { [ $rc -ne 0 ] && grep -qF ": $file: Permission denied" <<<"$out" \
        && grep -q 'FEHLER: \.env-Migration fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
      && ok "a migration that cannot $what exits with the rollback message" || bad "cannot $what: rc=$rc"
    { cmp -s "$INST.env" "$INST/.env" && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
        && cmp -s "$SRC_OLD/.env.example" "$INST/.env.example"; } \
      && ok "a migration that cannot $what restored .env and the runtime files" \
      || bad "cannot $what: not rolled back"
    { grep -q '^compose version' "$DLOG" && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
      && ok "a migration that cannot $what touched no container" \
      || bad "cannot $what: docker calls $(tr '\n' ';' < "$DLOG")"
  done
fi

# ── 39. bytes outside UTF-8 and a NUL byte in .env: update and rollback keep them
# grep takes a file for binary once it holds a NUL byte or a byte the caller's
# locale cannot decode, and leaves lines out (exit 0, "binary file matches" on
# stderr). With a NUL byte upsert_env wrote .env back as nothing but the pins,
# installed_version found no SERVER_IMAGE, so the texts named the install
# ":latest", and the rollback after a failed health check put the pins back the
# same way (R-0530). The runs use C.UTF-8; the test reads .env byte for byte (-a,
# LC_ALL=C) and holds it against lines written down apart, never read back from
# the file. Without C.UTF-8 the case cannot run, and the test then ends with 75.
LOCALE_SKIP=""
if [ "$(LC_ALL=C.UTF-8 locale charmap 2>/dev/null)" != UTF-8 ]; then
  LOCALE_SKIP="test 39 (bytes outside UTF-8 in .env) needs the locale C.UTF-8, this system has none"
  echo "  SKIP $LOCALE_SKIP"
else
  make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
  PINS='^(SERVER|GATEWAY|FRPS|CA_ISSUER|MONITORING)_IMAGE='
  for how in update health-fail; do
    INST="$WORK/inst39-$how"; make_install 0.33.0 "$SRC_OLD" "$INST"
    # What has to stay: the fresh install's lines but the pins (plain ASCII), then
    # the two new ones, appended to both. A key stands behind the NUL byte: grep
    # without -a ends the line there, and the migration took NEW_FEATURE_FLAG for set.
    grep -vE "$PINS" "$INST/.env" > "$INST.keep"
    printf 'SMTP_FROM=M\374ller\nX=a\0NEW_FEATURE_FLAG=off\n' | tee -a "$INST/.env" >> "$INST.keep"
    health=0; [ "$how" = update ] || health=1
    out=$(LC_ALL=C.UTF-8 AH_TEST_HEALTH=$health run_update "$INST" 2>&1); rc=$?
    echo "$out" | sed 's/^/    │ /'
    if [ "$how" = update ]; then
      { [ $rc -eq 0 ] && grep -q 'Update 0\.33\.0 -> 0\.34\.0' <<<"$out" && ! grep -q ':latest' <<<"$out"; } \
        && ok "$how over a Latin-1 and a NUL line exits 0 and names 0.33.0 as installed" || bad "$how: rc=$rc"
      pinned_on "$INST" 0.34.0 && ok "$how over a Latin-1 and a NUL line pins every image on 0.34.0" \
        || bad "$how: pins $(LC_ALL=C grep -a -E "$PINS" "$INST/.env" | tr '\n' ' ')"
      [ "$(LC_ALL=C grep -a -c -x NEW_FEATURE_FLAG=on "$INST/.env")" = 1 ] \
        && ok "$how over a Latin-1 and a NUL line migrates NEW_FEATURE_FLAG, one line" \
        || bad "$how: $(LC_ALL=C grep -a -c '^NEW_FEATURE_FLAG=' "$INST/.env") NEW_FEATURE_FLAG lines"
    else
      { [ $rc -ne 0 ] && grep -q 'FEHLER: .*zurueckgerollt auf 0\.33\.0\.' <<<"$out"; } \
        && ok "$how over a Latin-1 and a NUL line rolls back to 0.33.0" || bad "$how: rc=$rc"
      pinned_on "$INST" 0.33.0 && ok "$how over a Latin-1 and a NUL line puts every pin back on 0.33.0" \
        || bad "$how: pins $(LC_ALL=C grep -a -E "$PINS" "$INST/.env" | tr '\n' ' ')"
    fi
    LC_ALL=C grep -a -v -E "$PINS|^NEW_FEATURE_FLAG=" "$INST/.env" | cmp -s - "$INST.keep" \
      && ok "$how over a Latin-1 and a NUL line: every other line byte for byte as it was, both of them too" \
      || bad "$how: .env now $(cat -v "$INST/.env" | tr '\n' ' ')"
  done
  # A floating tag has no version, so installed_label reads SERVER_IMAGE itself.
  INST="$WORK/inst39-main"; make_install main "$SRC_OLD" "$INST"
  printf 'X=a\0b\n' >> "$INST/.env"
  out=$(LC_ALL=C.UTF-8 run_update "$INST" --check 2>&1); rc=$?
  { [ $rc -eq 0 ] && grep -q 'Installiert: :main ' <<<"$out"; } \
    && ok "--check on :main over a NUL line names :main" || bad "--check on :main over a NUL line: rc=$rc $out"
fi

# Of two SERVER_IMAGE lines compose takes the last, and so do both readers (R-2594).
INST="$WORK/inst39-two"; make_install 0.33.0 "$SRC_OLD" "$INST"
sed -i '1i SERVER_IMAGE=ghcr.io/example/server:0.99.0' "$INST/.env"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: 0\.33\.0 ' <<<"$out"; } \
  && ok "--check names the version of the last SERVER_IMAGE line" || bad "--check on two SERVER_IMAGE lines: rc=$rc $out"
INST="$WORK/inst39-two-main"; make_install main "$SRC_OLD" "$INST"
sed -i '1i SERVER_IMAGE=ghcr.io/example/server:latest' "$INST/.env"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: :main ' <<<"$out"; } \
  && ok "--check names the tag of the last SERVER_IMAGE line" || bad "--check on two tags: rc=$rc $out"

# ── 40. read-only files and a terminal on stdin: replaced without a question ──
# GNU mv asks before it replaces a file it may not write when stdin is a terminal
# and -f is missing, and waits for the answer. update.sh replaces .env at the
# re-pin and in both rollbacks: with it read-only it hung, the question unseen
# under a wrapper that collects the output, and the update ended neither done nor
# rolled back (R-0538). The swap's mv reads the manifest on its loop's stdin and
# never saw the terminal, so its case was green before as well: it holds the -f
# there against a loop whose stdin becomes the terminal. The runs get a
# pseudo-terminal from script (util-linux) whose input never comes and never
# ends: a FIFO this test holds open, so no process outlives the test. With
# /dev/null, script passes on an EOF, mv takes it for "no" and leaves the file out
# instead of waiting. timeout ends a run that waits with 124. The cases: a .env
# 0444 that holds NEW_FEATURE_FLAG already (the migration appends nothing, the
# re-pin replaces it); test 38's append, whose rollback puts the old .env back over
# the locked one; a docker-compose.yml 0444 for the swap; a .env the stub locks at
# the recreate, for the pin restore after a failed health check. mv asks only
# about a file it may not write, so as root (see 38) the cases prove nothing; that
# and a system without script mean they cannot run, and the test then ends with 75.
TTY_SKIP=""
if ! command -v script >/dev/null 2>&1; then
  TTY_SKIP="test 40 (read-only files on a terminal) needs script from util-linux, this system has none"
elif [ -n "$RIGHTS_SKIP" ]; then
  TTY_SKIP="test 40 (read-only files on a terminal) needs a user that file rights bind, $(id -un) is not one"
fi
if [ -n "$TTY_SKIP" ]; then
  echo "  SKIP $TTY_SKIP"
else
  mkfifo "$WORK/tty-in"; exec {TTY_IN}<>"$WORK/tty-in"
  # "$@" in dir $1 on that terminal; prints the output without the terminal's \r.
  on_tty() {
    local dir="$1"; shift
    ( cd "$dir" && SHELL="$BASH" timeout 60 script -qec "$(printf '%q ' "$@")" /dev/null <&"$TTY_IN" ) | tr -d '\r'
    return "${PIPESTATUS[0]}"
  }
  make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0

  INST="$WORK/inst40-repin"; make_install 0.33.0 "$SRC_OLD" "$INST"
  printf 'NEW_FEATURE_FLAG=on\n' >> "$INST/.env"; chmod 444 "$INST/.env"
  out=$(on_tty "$INST" bash ./scripts/update.sh --ref v0.34.0 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
  [ $rc -eq 0 ] && ok "re-pin over a read-only .env on a terminal exits 0, no question" \
    || bad "re-pin over a read-only .env on a terminal: exit $rc (124: mv waited for an answer)"
  pinned_on "$INST" 0.34.0 && ok "re-pin over a read-only .env on a terminal pins every image on 0.34.0" \
    || bad "re-pin over a read-only .env on a terminal: pins $(grep -E '_IMAGE=' "$INST/.env" | tr '\n' ' ')"

  INST="$WORK/inst40-append"; make_install 0.33.0 "$SRC_OLD" "$INST"
  cp "$INST/.env" "$INST.env"
  out=$(LC_ALL=C AH_TEST_MV_LOCK=env on_tty "$INST" bash ./scripts/update.sh --ref v0.34.0 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
  [ $rc -ne 0 ] && [ $rc -ne 124 ] \
    && ok "rollback before the deploy over a read-only .env on a terminal exits non-zero without waiting" \
    || bad "rollback before the deploy over a read-only .env on a terminal: exit $rc (124: mv waited for an answer)"
  grep -qF ': .env: Permission denied' <<<"$out" \
    && ok "rollback before the deploy over a read-only .env on a terminal names the denied .env" \
    || bad "rollback before the deploy over a read-only .env on a terminal: no ': .env: Permission denied' in the output"
  grep -q 'FEHLER: \.env-Migration fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' <<<"$out" \
    && ok "rollback before the deploy over a read-only .env on a terminal prints the rollback message" \
    || bad "rollback before the deploy over a read-only .env on a terminal: no 'zurueckgerollt auf 0.33.0' message"
  cmp -s "$INST.env" "$INST/.env" \
    && ok "rollback before the deploy over a read-only .env on a terminal restored .env byte for byte" \
    || bad "rollback before the deploy over a read-only .env on a terminal: .env now $(tr '\n' ' ' < "$INST/.env")"

  INST="$WORK/inst40-compose"; make_install 0.33.0 "$SRC_OLD" "$INST"
  chmod 444 "$INST/docker-compose.yml"
  out=$(on_tty "$INST" bash ./scripts/update.sh --ref v0.34.0 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
  [ $rc -eq 0 ] && ok "swap over a read-only docker-compose.yml on a terminal exits 0, no question" \
    || bad "swap over a read-only docker-compose.yml on a terminal: exit $rc (124: mv waited for an answer)"
  grep -q 'marker: 0.34.0' "$INST/docker-compose.yml" \
    && ok "swap over a read-only docker-compose.yml on a terminal placed 0.34.0's" \
    || bad "swap over a read-only docker-compose.yml on a terminal: compose $(head -1 "$INST/docker-compose.yml")"

  INST="$WORK/inst40-health"; make_install 0.33.0 "$SRC_OLD" "$INST"
  out=$(AH_TEST_UP_LOCK_ONCE="$INST.uplock" AH_TEST_HEALTH=1 on_tty "$INST" bash ./scripts/update.sh --ref v0.34.0 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
  { [ $rc -ne 0 ] && [ -e "$INST.uplock" ] \
      && grep -q 'FEHLER: stack start or health check failed.*zurueckgerollt auf 0\.33\.0\.' <<<"$out"; } \
    && ok "rollback after the deploy over a read-only .env on a terminal exits with the rollback message" \
    || bad "rollback after the deploy over a read-only .env on a terminal: exit $rc (124: mv waited for an answer)"
  pinned_on "$INST" 0.33.0 \
    && ok "rollback after the deploy over a read-only .env on a terminal put every pin back on 0.33.0" \
    || bad "rollback after the deploy over a read-only .env on a terminal: pins $(grep -E '_IMAGE=' "$INST/.env" | tr '\n' ' ')"
fi

# ── 40b. a signal between mktemp and mv: no .env working copy stays (R-0592) ─
# SIGTERM arrives where pin_images would put its copy in place of .env; the
# rollback writes a copy of its own. Both go, .env is the old one byte for byte.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst40b"; make_install 0.33.0 "$SRC_OLD" "$INST"
cp "$INST/.env" "$INST.env"; : > "$WORK/mvterm40b"
out=$(AH_TEST_MV_TERM="$WORK/mvterm40b" run_update "$INST" --ref v0.34.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && [ ! -e "$WORK/mvterm40b" ] && grep -q 'interrupted by SIGTERM.*zurueckgerollt auf 0\.33\.0' <<<"$out"; } \
  && ok "SIGTERM while .env is written rolls back" \
  || { echo "$out" | sed 's/^/    │ /'; bad "SIGTERM while .env is written: rc=$rc"; }
! compgen -G "$INST/.env.ah-*" >/dev/null && ok "SIGTERM while .env is written leaves no .env.ah-* copy" \
  || bad "copies left after SIGTERM: $(compgen -G "$INST/.env.ah-*" | tr '\n' ' ')"
cmp -s "$INST.env" "$INST/.env" && ok "SIGTERM while .env is written: .env byte for byte the old one" \
  || bad "SIGTERM while .env is written: .env now $(tr '\n' ' ' < "$INST/.env")"

# ── 41. the install directory is at most 0750 after an update, a container UID is named ──
INST="$WORK/inst41"; make_install 0.33.0 "$SRC_OLD" "$INST"; chmod 0755 "$INST"
printf '%s\n' 'root:x:0:0::/root:/bin/sh' 'pg:x:70:70::/var/lib/pg:/bin/sh' > "$WORK/passwd41"
out=$(STUB_PASSWD="$WORK/passwd41" run_update "$INST" --check 2>&1)
[ "$(stat -c %a "$INST")" = 755 ] && ok "--check leaves the directory mode alone" \
  || bad "--check changed the mode to $(stat -c %a "$INST")"
grep -q "WARNING: host account 'pg' has UID 70" <<<"$out" \
  && ok "--check names the account with UID 70 too" || bad "--check: no warning for UID 70"
out=$(STUB_PASSWD="$WORK/passwd41" run_update "$INST" 2>&1); rc=$?
[ $rc -eq 0 ] && ok "a host account with a container UID does not stop the update" || bad "update exit $rc"
[ "$(stat -c %a "$INST")" = 750 ] && ok "install directory 0750 after the update" \
  || bad "install directory mode $(stat -c %a "$INST")"
grep -q "WARNING: host account 'pg' has UID 70" <<<"$out" \
  && ok "the account with UID 70 is named" || bad "no warning for UID 70: $(grep -i warn <<<"$out")"
chmod 0700 "$INST"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$INST")" = 700 ]; } && ok "a stricter 0700 stays 0700 after the update" \
  || bad "0700 after the update: exit $rc, mode $(stat -c %a "$INST")"
# a chmod that refuses to close the directory (the caller is not its owner)
FAILCHMOD="$WORK/failchmod"; mkdir -p "$FAILCHMOD"
# shellcheck disable=SC2016 # the stub expands its own arguments
printf '#!/bin/sh\n[ "$1" = g-w,o-rwx ] && [ "$2" = . ] && exit 1\nexec %s "$@"\n' "$(command -v chmod)" > "$FAILCHMOD/chmod"
chmod +x "$FAILCHMOD/chmod"
chmod 0755 "$INST"
out=$(PATH="$FAILCHMOD:$PATH" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q "WARNING: could not close" <<<"$out"; } \
  && ok "a chmod that fails is a warning, the update goes on" \
  || bad "failing chmod: exit $rc, $(grep -i warn <<<"$out")"

# ── 42. every start waits for the healthchecks: compose up --wait ───────────
# The rollback started the old state with a bare `up -d` and called it rolled
# back; a stack whose old state is unhealthy too is an incomplete rollback.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
INST="$WORK/inst42"; make_install 0.33.0 "$SRC_OLD" "$INST"
DLOG="$WORK/inst42.docker"; : > "$DLOG"
out=$(AH_TEST_HEALTH=always AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && ! grep -q 'zurueckgerollt' <<<"$msg"; } \
  && ok "an unhealthy old state after the rollback is incomplete, not rolled back" || bad "unhealthy rollback: rc=$rc $msg"
{ grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" && pinned_on "$INST" 0.33.0; } \
  && ok "an unhealthy old state: runtime files and pins on 0.33.0 anyway" || bad "unhealthy rollback: files or pins not on 0.33.0"
{ [ "$(grep -c '^compose up -d' "$DLOG")" = 2 ] \
    && [ "$(grep -c '^compose up -d' "$DLOG")" = "$(grep -c '^compose up -d --wait --wait-timeout ' "$DLOG")" ]; } \
  && ok "update and rollback both start with --wait and --wait-timeout" || bad "compose up calls: $(grep '^compose up -d' "$DLOG" | tr '\n' ';')"
INST="$WORK/inst42-redeploy"; make_install 0.34.0 "$SRC_NEW" "$INST"
DLOG="$WORK/inst42-redeploy.docker"; : > "$DLOG"
out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --redeploy --skip-backup 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q '^compose up -d --wait --wait-timeout 600$' "$DLOG" \
    && [ "$(grep -c '^compose up -d' "$DLOG")" = 1 ]; } \
  && ok "--redeploy starts with --wait and --wait-timeout" || bad "--redeploy: rc=$rc, $(grep '^compose up -d' "$DLOG" | tr '\n' ';')"
out=$(AH_TEST_HEALTH=1 run_update "$INST" --redeploy --skip-backup 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'FEHLER: stack start or health check failed.*\./scripts/restore\.sh' <<<"$out"; } \
  && ok "--redeploy with a failing health check exits with the restore hint" || bad "--redeploy health-fail: rc=$rc $out"

# ── 43. a compose without up --wait stops update.sh before anything changes ──
INST="$WORK/inst43"; make_install 0.33.0 "$SRC_OLD" "$INST"
cp -p "$INST/.env" "$WORK/inst43.env"
DLOG="$WORK/inst43.docker"; : > "$DLOG"
out=$(AH_TEST_NO_WAIT=1 AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'FEHLER: .*--wait' <<<"$out"; } \
  && ok "a compose without --wait stops update.sh with a message" || bad "compose without --wait: rc=$rc $out"
{ cmp -s "$INST/.env" "$WORK/inst43.env" && ! grep -qE '^compose (pull|up -d)' "$DLOG" \
    && [ -z "$(find "$INST/backups" -mindepth 1 2>/dev/null)" ] && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml"; } \
  && ok "a compose without --wait: no backup, no snapshot, no pull or up, .env unchanged" \
  || bad "compose without --wait changed something: $(tr '\n' ';' < "$DLOG") backups: $(find "$INST/backups" -mindepth 1 -printf '%f ' 2>&1)"

# ── 44. the pins reach .env after the pull; a signal rolls back ─────────────
# A pin before the pull left .env on the target when the pull was cut short (a
# dropped SSH session): the next run called the install current with the old
# containers. The pull now gets the target images from the environment.
INST="$WORK/inst44a"; make_install 0.33.0 "$SRC_OLD" "$INST"
PLOG="$WORK/inst44a.pull"; : > "$PLOG"
out=$(AH_TEST_PULL_LOG="$PLOG" run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(cat "$PLOG")" = "env=ghcr.io/admincave/adminhelper/server:0.34.0 dotenv=SERVER_IMAGE=ghcr.io/admincave/adminhelper/server:0.33.0" ] \
    && pinned_on "$INST" 0.34.0; } \
  && ok "the pull takes the target images from the environment, .env is pinned after it" \
  || bad "pull env/pins: rc=$rc $(cat "$PLOG")"
# Run update.sh in its own process group, as a login shell runs the foreground
# job; $1 install dir, $2 marker, $3 the env var that blocks, $4 the signal, the
# rest goes to update.sh. Sets rc and leaves stdout/stderr in $1.out.
interrupt_update() {
  local inst="$1" marker="$2" var="$3" sig="$4" pid pgid
  ( cd "$inst" && exec env "$var=$marker" AH_TEST_DOCKER_LOG="$inst.docker" AH_TEST_HEALTH="${AH_TEST_HEALTH:-0}" \
      setsid bash ./scripts/update.sh "${@:5}" ) > "$inst.out" 2>&1 &
  pid=$!
  for _ in $(seq 300); do [ -e "$marker.started" ] && break; sleep 0.1; done
  pgid=$(ps -o pgid= -p "$pid" | tr -d ' ')
  if [ -e "$marker.started" ] && [ -n "$pgid" ]; then kill -"$sig" -- "-$pgid"; fi
  : > "$marker"
  rc=0; wait "$pid" || rc=$?
}
snapshot_install() { ( cd "$1" && sha256sum .env docker-compose.yml .env.example scripts/* ); }
INST="$WORK/inst44b"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
interrupt_update "$INST" "$WORK/inst44b.block" AH_TEST_PULL_BLOCK HUP
sed 's/^/    │ /' "$INST.out"
hup_log=$(find "$INST/backups" -maxdepth 1 -name 'update-*.log' -perm 600 -print -quit)
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -q '^compose up -d' "$INST.docker"; } \
  && ok "SIGHUP during the pull: .env, compose and scripts as before, no container started" \
  || bad "SIGHUP during the pull: rc=$rc, docker $(tr '\n' ';' < "$INST.docker")"
{ [ -n "$hup_log" ] && grep -q 'FEHLER: interrupted by SIGHUP.*zurueckgerollt auf 0\.33\.0' "$hup_log"; } \
  && ok "SIGHUP: the rollback is told in a 0600 backups/update-*.log" || bad "SIGHUP log: ${hup_log:-none} $(find "$INST/backups" -maxdepth 1 -printf '%f %m; ')"
out=$(run_update "$INST" --check 2>&1)
{ grep -q 'Installiert: 0.33.0' <<<"$out" && grep -q 'Update verfuegbar' <<<"$out"; } \
  && ok "after SIGHUP --check reports 0.33.0 and an update" || bad "SIGHUP --check: $out"
INST="$WORK/inst44c"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
interrupt_update "$INST" "$WORK/inst44c.block" AH_TEST_PULL_BLOCK TERM
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -q '^compose up -d' "$INST.docker" \
    && grep -q 'FEHLER: interrupted by SIGTERM.*zurueckgerollt auf 0\.33\.0' "$INST.out" \
    && [ -z "$(find "$INST/backups" -maxdepth 1 -name 'update-*.log')" ]; } \
  && ok "SIGTERM during the pull: rolled back, message on stderr, no log file" \
  || bad "SIGTERM during the pull: rc=$rc $(cat "$INST.out")"
INST="$WORK/inst44d"; make_install 0.33.0 "$SRC_OLD" "$INST"
interrupt_update "$INST" "$WORK/inst44d.block" AH_TEST_UP_BLOCK TERM
{ [ $rc -ne 0 ] && pinned_on "$INST" 0.33.0 && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
    && [ "$(grep -c '^compose up -d --wait --wait-timeout ' "$INST.docker")" = 2 ] \
    && grep -q 'FEHLER: interrupted by SIGTERM.*zurueckgerollt auf 0\.33\.0\.' "$INST.out"; } \
  && ok "SIGTERM during compose up: rolled back after the deploy and started again" \
  || bad "SIGTERM during compose up: rc=$rc $(tr '\n' ';' < "$INST.docker") $(cat "$INST.out")"
# A signal while a failed health check is being rolled back started the rollback
# again from the top; it now runs to its end, and so does the stop it hit.
INST="$WORK/inst44e"; make_install 0.33.0 "$SRC_OLD" "$INST"
AH_TEST_HEALTH=1 interrupt_update "$INST" "$WORK/inst44e.block" AH_TEST_STOP_BLOCK TERM
{ [ $rc -ne 0 ] && pinned_on "$INST" 0.33.0 && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
    && [ "$(grep -c '^compose stop server ' "$INST.docker")" = 1 ] \
    && grep -q 'FEHLER: stack start or health check failed.*zurueckgerollt auf 0\.33\.0\.' "$INST.out" \
    && ! grep -q 'interrupted by SIG' "$INST.out"; } \
  && ok "SIGTERM during a rollback after a failed health check: the rollback runs once to its end" \
  || bad "SIGTERM during the rollback: rc=$rc $(tr '\n' ';' < "$INST.docker") $(cat "$INST.out")"
# cp blocks in the swap (-T) and in the .env restore of rollback_before_deploy
# (-pT), mktemp in pin_images (the first .env working copy after the pull).
BLOCKBIN="$WORK/blockbin"; mkdir -p "$BLOCKBIN"
for _t in "cp:-T:AH_TEST_SWAP_BLOCK" "cp:-pT:AH_TEST_RESTORE_BLOCK" "mktemp:*/.env.ah-XXXXXX:AH_TEST_PIN_BLOCK"; do
  IFS=: read -r _cmd _arg _var <<<"$_t"
  [ -e "$BLOCKBIN/$_cmd" ] || echo '#!/usr/bin/env bash' > "$BLOCKBIN/$_cmd"
  cat >> "$BLOCKBIN/$_cmd" <<EOF
if [[ "\$1" == $_arg ]] && [ -n "\${$_var:-}" ] && [ ! -e "\$$_var" ]; then
  : > "\$$_var.started"
  for _ in \$(seq 300); do [ -e "\$$_var" ] && break; sleep 0.1; done
fi
EOF
done
for _cmd in cp mktemp; do
  echo "exec $(command -v "$_cmd") \"\$@\"" >> "$BLOCKBIN/$_cmd"; chmod +x "$BLOCKBIN/$_cmd"
done
# A signal while a failed pull is being rolled back does not restart that rollback.
INST="$WORK/inst44h"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
AH_TEST_PULL=1 PATH="$BLOCKBIN:$PATH" interrupt_update "$INST" "$WORK/inst44h.block" AH_TEST_RESTORE_BLOCK TERM
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] \
    && grep -q 'FEHLER: Ziehen der Images fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' "$INST.out" \
    && ! grep -q 'interrupted by SIG' "$INST.out"; } \
  && ok "SIGTERM during a rollback after a failed pull: the rollback runs once to its end" \
  || bad "SIGTERM during the pull rollback: rc=$rc $(cat "$INST.out")"
# SIGHUP there ends the running cp too: the rollback starts again, once, and
# tells its end in the log, as the terminal is gone.
INST="$WORK/inst44i"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
AH_TEST_PULL=1 PATH="$BLOCKBIN:$PATH" interrupt_update "$INST" "$WORK/inst44i.block" AH_TEST_RESTORE_BLOCK HUP
hup_log=$(find "$INST/backups" -maxdepth 1 -name 'update-*.log' -perm 600 -print -quit)
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] && [ -n "$hup_log" ] \
    && grep -q 'FEHLER: Ziehen der Images fehlgeschlagen.*zurueckgerollt auf 0\.33\.0' "$hup_log" \
    && ! grep -q 'interrupted by SIG' "$hup_log" "$INST.out"; } \
  && ok "SIGHUP during a rollback after a failed pull: rolled back, told in a 0600 log" \
  || bad "SIGHUP during the pull rollback: rc=$rc log=${hup_log:-none} $(cat "$INST.out")"
# --no-rollback names what stays where the signal came.
INST="$WORK/inst44f"; make_install 0.33.0 "$SRC_OLD" "$INST"
PATH="$BLOCKBIN:$PATH" interrupt_update "$INST" "$WORK/inst44f.block" AH_TEST_SWAP_BLOCK TERM --no-rollback
{ [ $rc -ne 0 ] && grep -q 'FEHLER: interrupted by SIGTERM. --no-rollback gesetzt: teils getauschte Laufzeit-Dateien bleiben stehen, \.env unveraendert, Container unveraendert\.' "$INST.out" \
    && ! grep -q '^compose up -d' "$INST.docker"; } \
  && ok "--no-rollback, SIGTERM during the swap: partly swapped files stay, .env unchanged" \
  || bad "--no-rollback swap signal: rc=$rc $(cat "$INST.out")"
INST="$WORK/inst44g"; make_install 0.33.0 "$SRC_OLD" "$INST"
PATH="$BLOCKBIN:$PATH" interrupt_update "$INST" "$WORK/inst44g.block" AH_TEST_PIN_BLOCK TERM --no-rollback
{ [ $rc -ne 0 ] && grep -q 'FEHLER: interrupted by SIGTERM. --no-rollback gesetzt: neue Laufzeit-Dateien + Image-Pins (teils) bleiben stehen, Container unveraendert\.' "$INST.out" \
    && ! grep -q '^compose up -d' "$INST.docker"; } \
  && ok "--no-rollback, SIGTERM in pin_images: new files and partial pins stay" \
  || bad "--no-rollback pin signal: rc=$rc $(cat "$INST.out")"

# ── 45. a rollback after the start follows the Alembic revisions ────────────
# The new images migrate both databases at startup; the old ones do not start on
# a newer revision. Unchanged revisions roll back and restart as before; changed
# or unreadable ones put files and pins back, stop the stack and name restore.sh.
make_release 0.34.0 "$SRC_NEW" "$DL" "$API" v0.34.0
# <inst> [env…] -- [args…]: an update to v0.34.0 whose health check fails; sets $rc, $out
failed_update() {
  local inst="$1" e=(); shift
  while [ "$1" != -- ]; do e+=("$1"); shift; done; shift
  : > "$inst.docker"
  out=$( { [ ${#e[@]} -eq 0 ] || export "${e[@]}"; }
    AH_TEST_HEALTH=1 AH_TEST_DOCKER_LOG="$inst.docker" run_update "$inst" --ref v0.34.0 "$@" 2>&1); rc=$?
  echo "$out" | sed 's/^/    │ /'
}
# <label> <inst>: the migrated path, judged on $rc, $out and <inst>.docker
assert_stopped() {
  local msg; msg=$(grep 'FEHLER: ' <<<"$out")
  { [ $rc -ne 0 ] && [ "$(grep -E '^compose (up -d|stop)' "$2.docker" | tr '\n' ';')" = "compose up -d --wait --wait-timeout 600;compose stop server scheduler monitoring;compose stop;" ] \
      && grep -q 'marker: 0.33.0' "$2/docker-compose.yml" && pinned_on "$2" 0.33.0 \
      && grep -q -- 'update\.sh --ref v0\.34\.0' <<<"$msg" && ! grep -q zurueckgerollt <<<"$msg"; } \
    && ok "$1: files and pins on 0.33.0, stack stopped, not restarted" \
    || bad "$1: rc=$rc docker $(tr '\n' ';' < "$2.docker") $msg"
}
INST="$WORK/inst45a"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" --
{ [ $rc -ne 0 ] && grep -q 'FEHLER: .*zurueckgerollt auf 0\.33\.0\.' <<<"$out" \
    && [ "$(grep -E '^compose (up -d|stop)' "$INST.docker" | tr '\n' ';')" = "compose up -d --wait --wait-timeout 600;compose stop server scheduler monitoring;compose up -d --wait --wait-timeout 600;" ]; } \
  && ok "unchanged revisions: rolled back and restarted" || bad "unchanged revisions: rc=$rc $(tr '\n' ';' < "$INST.docker")"
INST="$WORK/inst45b"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_REV_SERVER_AFTER=r2 --
assert_stopped "server database migrated" "$INST"
grep 'FEHLER: ' <<<"$out" | grep -qF 'Back: ./scripts/restore-0.34.0.sh backups/adminhelper-backup-test.tar.gz' \
  && ok "server database migrated: names this run's backup for restore.sh" || bad "migrated: $out"
# The database is on 0.34.0: the restore.sh of 0.34.0 stays as its own file (R-1846),
# executable, next to the one of 0.33.0 the rollback put back.
{ [ -x "$INST/scripts/restore-0.34.0.sh" ] && cmp -s "$INST/scripts/restore-0.34.0.sh" "$SRC_NEW/scripts/restore.sh" \
    && grep -q '^# fixture restore of 0.33.0$' "$INST/scripts/restore.sh"; } \
  && ok "the restore.sh of the target stays as scripts/restore-0.34.0.sh" \
  || bad "kept restore.sh: $(ls -l "$INST/scripts" | tr '\n' ' ')"
# A migration still running behind a failed `up --wait` shows the old revision until
# it commits: the services that migrate stop before the second revision query.
stop_at=$(grep -nE '^compose stop server scheduler monitoring$' "$INST.docker" | cut -d: -f1)
query_at=$(grep -n '^compose exec -T postgres psql ' "$INST.docker" | sed -n 3p | cut -d: -f1)
{ [ -n "$stop_at" ] && [ -n "$query_at" ] && [ "$stop_at" -lt "$query_at" ]; } \
  && ok "the migrating services stop before the revisions are read again" \
  || bad "stop/query order: $(tr '\n' ';' < "$INST.docker")"
# A --ref outside the release form names no file after it: the kept restore.sh is
# scripts/restore-target.sh (R-1878).
make_release 0.35 "$SRC_NEW" "$DL" "$API"
INST="$WORK/inst45r"; make_install 0.33.0 "$SRC_OLD" "$INST"; : > "$INST.docker"
out=$(AH_TEST_REV_SERVER_AFTER=r2 AH_TEST_HEALTH=1 AH_TEST_DOCKER_LOG="$INST.docker" run_update "$INST" --ref v0.35 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
{ [ $rc -ne 0 ] && [ -x "$INST/scripts/restore-target.sh" ] && [ ! -e "$INST/scripts/restore-0.35.sh" ] \
    && cmp -s "$INST/scripts/restore-target.sh" "$SRC_NEW/scripts/restore.sh" \
    && grep 'FEHLER: ' <<<"$out" | grep -qF 'Back: ./scripts/restore-target.sh backups/adminhelper-backup-test.tar.gz'; } \
  && ok "a --ref outside the release form keeps restore.sh as scripts/restore-target.sh" \
  || bad "kept restore.sh for v0.35: rc=$rc $(ls "$INST/scripts" | tr '\n' ' ') $(grep 'FEHLER: ' <<<"$out")"
INST="$WORK/inst45g"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_STOP_FAIL=1 --
assert_stopped "unchanged revisions, but the migrating services did not stop" "$INST"
# The stop runs on the target's compose file: the installed one may lack scheduler.
INST="$WORK/inst45h"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_NO_SCHEDULER_IN=0.33.0 --
{ [ $rc -ne 0 ] && grep -q 'FEHLER: .*zurueckgerollt auf 0\.33\.0\.' <<<"$out"; } \
  && ok "the stop runs before the installed compose file is back" || bad "stop on the old compose file: rc=$rc $out"
INST="$WORK/inst45c"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_REV_MONITOR_AFTER=r2 --
assert_stopped "monitoring database migrated" "$INST"
INST="$WORK/inst45d"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_REV_FAIL=1 --
assert_stopped "revisions unreadable" "$INST"
INST="$WORK/inst45e"; make_install 0.33.0 "$SRC_OLD" "$INST"
: > "$INST/backups/adminhelper-backup-2026-01-01_00-00-00.tar.gz"
failed_update "$INST" AH_TEST_REV_SERVER_AFTER=r2 -- --skip-backup
assert_stopped "--skip-backup, database migrated" "$INST"
msg=$(grep 'FEHLER: ' <<<"$out")
{ grep -q -- '--skip-backup' <<<"$msg" && ! grep -q 'adminhelper-backup-test' <<<"$msg" \
    && grep -qF './scripts/restore-0.34.0.sh backups/adminhelper-backup-2026-01-01_00-00-00.tar.gz' <<<"$msg"; } \
  && ok "--skip-backup: no archive of this run, names the last backup before it" || bad "--skip-backup migrated: $msg"
# An encrypted archive counts by its age like a plain one, its checksum file does not.
INST="$WORK/inst45e2"; make_install 0.33.0 "$SRC_OLD" "$INST"
: > "$INST/backups/adminhelper-backup-2026-01-01_00-00-00.tar.gz.gpg"
: > "$INST/backups/adminhelper-backup-2026-01-03_00-00-00.tar.gz.age"
: > "$INST/backups/adminhelper-backup-2026-01-03_00-00-00.tar.gz.age.sha256"
: > "$INST/backups/adminhelper-backup-2026-01-02_00-00-00.tar.gz"
failed_update "$INST" AH_TEST_REV_SERVER_AFTER=r2 -- --skip-backup
msg=$(grep 'FEHLER: ' <<<"$out")
grep -qF './scripts/restore-0.34.0.sh backups/adminhelper-backup-2026-01-03_00-00-00.tar.gz.age (' <<<"$msg" \
  && ok "--skip-backup: names a newer encrypted archive before an older plain one" || bad "--skip-backup, encrypted: $msg"
# Migrated, and a part of the rollback fails: the message says incomplete and
# still names both ways, back with restore.sh and forward with --ref.
INST="$WORK/inst45i"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_REV_SERVER_AFTER=r2 AH_TEST_TAR_FAIL=1 --
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'WARN: Snapshot-Restore fehlgeschlagen' <<<"$out" \
    && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && grep -q 'may already be migrated by 0\.34\.0' <<<"$msg" \
    && grep -qF 'Back: ./scripts/restore-0.34.0.sh backups/adminhelper-backup-test.tar.gz' <<<"$msg" \
    && grep -q -- 'forward again: \./scripts/update\.sh --ref v0\.34\.0' <<<"$msg" \
    && grep -q '^compose stop$' "$INST.docker" && ! grep -q zurueckgerollt <<<"$msg"; } \
  && ok "migrated, snapshot restore fails: incomplete, stack stopped, restore and --ref named" \
  || bad "migrated + failed restore: rc=$rc $msg"
INST="$WORK/inst45j"; make_install 0.33.0 "$SRC_OLD" "$INST"
failed_update "$INST" AH_TEST_REV_SERVER_AFTER=r2 AH_TEST_STACK_STOP_FAIL=1 --
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'WARN: Stoppen des Stacks fehlgeschlagen' <<<"$out" \
    && grep -q 'UNVOLLSTAENDIG' <<<"$msg" && grep -qF 'Back: ./scripts/restore-0.34.0.sh backups/adminhelper-backup-test.tar.gz' <<<"$msg" \
    && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" && pinned_on "$INST" 0.33.0 \
    && [ "$(grep -cE '^compose up -d' "$INST.docker")" = 1 ]; } \
  && ok "migrated, the stack does not stop: incomplete, not restarted, files and pins on 0.33.0" \
  || bad "migrated + failed stack stop: rc=$rc docker $(tr '\n' ';' < "$INST.docker") $msg"
# SIGHUP while the rollback after the start stops the migrating services ends that
# stop: the rollback starts again, once, and tells its end in the log.
INST="$WORK/inst45k"; make_install 0.33.0 "$SRC_OLD" "$INST"
AH_TEST_HEALTH=1 interrupt_update "$INST" "$WORK/inst45k.block" AH_TEST_STOP_BLOCK HUP
hup_log=$(find "$INST/backups" -maxdepth 1 -name 'update-*.log' -perm 600 -print -quit)
{ [ $rc -ne 0 ] && [ -n "$hup_log" ] && pinned_on "$INST" 0.33.0 && grep -q 'marker: 0.33.0' "$INST/docker-compose.yml" \
    && [ "$(grep -c '^compose stop server ' "$INST.docker")" = 2 ] \
    && grep -q 'FEHLER: stack start or health check failed.*zurueckgerollt auf 0\.33\.0\.' "$hup_log" \
    && ! grep -q 'interrupted by SIG' "$hup_log" "$INST.out"; } \
  && ok "SIGHUP during the rollback after the start: rolled back again, told in a 0600 log" \
  || bad "SIGHUP during the rollback after the start: rc=$rc log=${hup_log:-none} $(tr '\n' ';' < "$INST.docker") $(cat "$INST.out")"
INST="$WORK/inst45f"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(AH_TEST_REV_FAIL=1 run_update "$INST" --ref v0.34.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && pinned_on "$INST" 0.34.0; } \
  && ok "unreadable revisions do not stop a working update" || bad "unreadable revisions, working update: rc=$rc $out"

# ── 46. without a terminal a reader that ends counts as a dropped session ────
# ssh host ./scripts/update.sh: a dropped connection ends the reader of stdout and
# stderr, and the next write ended the script by SIGPIPE wherever it was, without
# a rollback and without a log (R-1003). $1 install dir, $2 marker, $3 the env var
# that blocks: the reader ends once the run blocks there. Sets rc.
reader_ends_update() {
  local inst="$1" marker="$2" var="$3" rpid pid
  mkfifo "$inst.fifo"
  cat "$inst.fifo" > "$inst.out" & rpid=$!
  ( cd "$inst" && exec env "$var=$marker" AH_TEST_DOCKER_LOG="$inst.docker" AH_TEST_HEALTH=0 \
      bash ./scripts/update.sh ) > "$inst.fifo" 2>&1 &
  pid=$!
  for _ in $(seq 300); do [ -e "$marker.started" ] && break; sleep 0.1; done
  kill "$rpid" 2>/dev/null; wait "$rpid" 2>/dev/null
  : > "$marker"
  # The braces take the shell's job notice for a run ended by SIGHUP off the output.
  rc=0; { wait "$pid"; } 2>/dev/null || rc=$?
}
INST="$WORK/inst46a"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
reader_ends_update "$INST" "$WORK/inst46a.block" AH_TEST_PULL_BLOCK
lost_log=$(find "$INST/backups" -maxdepth 1 -name 'update-*.log' -perm 600 -print -quit)
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -q '^compose up -d' "$INST.docker" \
    && [ -n "$lost_log" ] && grep -q 'FEHLER: interrupted by SIGHUP.*zurueckgerollt auf 0\.33\.0' "$lost_log"; } \
  && ok "no terminal, the reader ends during the pull: rolled back, told in a 0600 log" \
  || bad "reader ends during the pull: rc=$rc log=${lost_log:-none} $(cat "$lost_log" 2>/dev/null) docker $(tr '\n' ';' < "$INST.docker")"
INST="$WORK/inst46b"; make_install 0.33.0 "$SRC_OLD" "$INST"
before=$(snapshot_install "$INST")
reader_ends_update "$INST" "$WORK/inst46b.block" AH_TEST_HELP_BLOCK
lost_log=$(find "$INST/backups" -maxdepth 1 -name 'update-*.log' -perm 600 -print -quit)
{ [ $rc -ne 0 ] && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -qE '^compose (pull|up -d)' "$INST.docker" \
    && [ -z "$(find "$INST/backups" -mindepth 1 ! -name 'update-*.log')" ] \
    && [ -n "$lost_log" ] && grep -q '^\[update\] ' "$lost_log"; } \
  && ok "no terminal, the reader ends before the swap: nothing changed, the output in a 0600 log" \
  || bad "reader ends before the swap: rc=$rc log=${lost_log:-none} $(cat "$lost_log" 2>/dev/null) backups: $(find "$INST/backups" -mindepth 1 -printf '%f ' 2>&1)"

# ── 47. PostgreSQL 17 -> 18: the move by dump, its refusals and its way back ─
# 0.40.0 ships a compose file on postgres18-data (R-1035). The stub keeps one file
# per volume of the project ahproj in $INST.vols; 17 runs as cid17 on the old one.
SRC_PG="$WORK/src-0.40.0"; make_src 0.40.0 "$SRC_PG"
printf '# volumes: postgres18-data\n' >> "$SRC_PG/docker-compose.yml"
make_release 0.40.0 "$SRC_PG" "$DL" "$API"
# $1 suffix, $2 version, $3 source: an install with the old volume; sets INST VOLS DLOG.
pg_inst() {
  INST="$WORK/inst47$1"; make_install "$2" "$3" "$INST"
  VOLS="$INST.vols"; mkdir -p "$VOLS"; : > "$VOLS/ahproj_postgres-data"
  DLOG="$INST.docker"; : > "$DLOG"
}
pg_update() {
  AH_TEST_VOLS="$VOLS" AH_TEST_DOCKER_LOG="$DLOG" AH_TEST_PG_CID="${AH_TEST_PG_CID-cid17}" \
    AH_TEST_PG_MOUNTS="${AH_TEST_PG_MOUNTS-ahproj_postgres-data}" run_update "$INST" "$@"
}
# The steps of the move in the order of the docker calls.
pg_steps() {
  awk '/^compose stop db-init server$/ {print "stop"}
       /^run --rm --network container:cid17 postgres:18-alpine@sha256:0000 pg_dumpall -h 127\.0\.0\.1 -U adminhelper$/ {print "dump"}
       /^compose up -d --wait --wait-timeout [0-9]+ postgres$/ {print "pg18"}
       /^compose exec -T postgres psql .* -c DROP DATABASE adminhelper$/ {print "drop"}
       /^compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U adminhelper -d postgres$/ {print "restore"}
       /^compose rm -f -s postgres$/ {print "undo"}
       /^compose up -d --wait --wait-timeout [0-9]+$/ {print "stack"}' "$DLOG" | tr '\n' ' '
}
pg_no_dump() { [ -z "$(find "$INST/backups" -name 'pg17-dumpall.*')" ]; }

pg_inst a 0.34.0 "$SRC_NEW"
out=$(pg_update --ref v0.40.0 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
{ [ $rc -eq 0 ] && pinned_on "$INST" 0.40.0 && [ "$(pg_steps)" = "stop dump pg18 drop restore stack " ]; } \
  && ok "the move to 18: services stopped, dump by 18, fresh 18, dump in, then the stack" \
  || bad "the move to 18: rc=$rc steps '$(pg_steps)' docker $(tr '\n' ';' < "$DLOG")"
# The fresh cluster has the role already: its CREATE before the first \connect goes,
# the ALTER with the password and everything after \connect stay.
{ [ "$(grep -cx 'CREATE ROLE adminhelper;' "$VOLS/restored.sql")" = 1 ] \
    && [ "$(sed -n '$p' "$VOLS/restored.sql")" = 'CREATE ROLE adminhelper;' ] \
    && grep -qx 'ALTER ROLE adminhelper WITH SUPERUSER LOGIN;' "$VOLS/restored.sql" \
    && grep -qx 'CREATE ROLE ah_server;' "$VOLS/restored.sql"; } \
  && ok "the restore leaves out only the CREATE of the existing role" \
  || bad "restored dump: $(tr '\n' ';' < "$VOLS/restored.sql")"
{ pg_no_dump && [ -e "$VOLS/ahproj_postgres-data" ] && [ -e "$VOLS/ahproj_postgres18-data" ] \
    && grep -qF 'docker volume rm ahproj_postgres-data' <<<"$out" && ! grep -q 'WARN' <<<"$out"; } \
  && ok "after the move: the dump is gone, the old volume stays and the output names its removal" \
  || bad "after the move: dumps $(find "$INST/backups" -name 'pg17-*') vols $(ls "$VOLS")"

# No old volume (a new install of 0.34.0 never had one): nothing to move.
pg_inst b 0.34.0 "$SRC_NEW"; rm "$VOLS/ahproj_postgres-data"
out=$(pg_update --ref v0.40.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && pinned_on "$INST" 0.40.0 && [ "$(pg_steps)" = "stack " ]; } \
  && ok "no old volume: no move" || bad "no old volume: rc=$rc steps '$(pg_steps)' $out"
# Moved already (an update to 0.40.0 ran, the old volume waits for the admin).
pg_inst c 0.34.0 "$SRC_NEW"; : > "$VOLS/ahproj_postgres18-data"
out=$(AH_TEST_PG_MOUNTS=ahproj_postgres18-data pg_update --ref v0.40.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(pg_steps)" = "stack " ] && [ -e "$VOLS/ahproj_postgres18-data" ]; } \
  && ok "moved already: no second move" || bad "moved already: rc=$rc steps '$(pg_steps)' $out"

# The refusals come before the backup: nothing changes, no image is pulled.
pg_refused() {   # $1 what, $2 the reason in the message
  msg=$(grep 'FEHLER: ' <<<"$out")
  { [ $rc -ne 0 ] && grep -qF -- "$2" <<<"$msg" && grep -q 'Update abgebrochen, nichts geaendert' <<<"$msg" \
      && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -qE '^(compose (pull|up -d|stop)|run )' "$DLOG" \
      && [ -z "$(find "$INST/backups" -mindepth 1 ! -name 'update-*.log')" ]; } \
    && ok "$1: refused before the backup, nothing changed" \
    || bad "$1: rc=$rc docker $(tr '\n' ';' < "$DLOG") backups $(ls "$INST/backups") $msg"
}
pg_inst d 0.34.0 "$SRC_NEW"; : > "$VOLS/ahproj_postgres18-data"; before=$(snapshot_install "$INST")
out=$(pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "a new volume left beside a running 17" "docker volume rm ahproj_postgres18-data"
pg_inst e 0.34.0 "$SRC_NEW"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_CID='' pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "17 does not run" "start the installed stack"
pg_inst e2 0.34.0 "$SRC_NEW"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_PS_FAIL=before pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "docker does not name the postgres container" "docker compose ps -q postgres failed"
pg_inst e3 0.34.0 "$SRC_NEW"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_INSPECT_FAIL=before pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "docker does not read its volumes" "docker inspect cid17 failed"
pg_inst f 0.34.0 "$SRC_NEW"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_SIZE=100000000000000000 pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "too little free space" "not enough free space for the move to PostgreSQL 18"
pg_inst o 0.34.0 "$SRC_PG"; before=$(snapshot_install "$INST")
out=$(pg_update --ref v0.40.0 2>&1); rc=$?
pg_refused "a compose file on 18 left by a half update" "already names postgres18-data while the data are still in ahproj_postgres-data"
# Back from 18 to a release on 17 (R-2099): its compose file would start on the old volume.
# A release on 17 brings an update.sh of its own, so 0.33.9 gets one that differs: the
# refusal has to come before the hand-off to it.
SRC_PG17="$WORK/src-0.33.9"; make_src 0.33.9 "$SRC_PG17"
printf '# fixture updater of 0.33.9\n' >> "$SRC_PG17/scripts/update.sh"
make_release 0.33.9 "$SRC_PG17" "$DL" "$API"
pg_inst p 0.40.0 "$SRC_PG"; : > "$VOLS/ahproj_postgres18-data"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_MOUNTS=ahproj_postgres18-data pg_update --ref v0.33.9 2>&1); rc=$?
pg_refused "--ref back to a release on PostgreSQL 17" "Going back over this line is a restore"
{ grep -qF 'v0.33.9 still runs PostgreSQL 17' <<<"$msg" && grep -qF './scripts/restore.sh' <<<"$msg" \
    && ! grep -q 'uebergebe an die neue Version' <<<"$out"; } \
  && ok "the refusal names the target and the restore, before the hand-off" || bad "refusal back to 17: $out"
pg_inst p2 0.40.0 "$SRC_PG"; : > "$VOLS/ahproj_postgres18-data"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_PS_FAIL=before pg_update --ref v0.33.9 2>&1); rc=$?
pg_refused "--ref back to 17, docker does not name the container" "docker compose ps -q postgres failed"
pg_inst p3 0.40.0 "$SRC_PG"; : > "$VOLS/ahproj_postgres18-data"; before=$(snapshot_install "$INST")
out=$(AH_TEST_PG_INSPECT_FAIL=before pg_update --ref v0.33.9 2>&1); rc=$?
pg_refused "--ref back to 17, docker does not read its volumes" "docker inspect cid17 failed"
# After an update that stopped half way 17 still runs on the old volume (as in o, also
# with a new volume left): going back is the way out the refusal of o names.
for left in "" ahproj_postgres18-data; do
  pg_inst q 0.40.0 "$SRC_PG"; [ -z "$left" ] || : > "$VOLS/$left"
  out=$(pg_update --ref v0.33.9 2>&1); rc=$?
  { [ $rc -eq 0 ] && pinned_on "$INST" 0.33.9 && grep -q 'marker: 0.33.9' "$INST/docker-compose.yml" \
      && grep -q 'uebergebe an die neue Version' <<<"$out"; } \
    && ok "17 still on the old volume${left:+, $left left}: --ref back to 17 runs" \
    || bad "back to 17 after a half update${left:+ ($left)}: rc=$rc $(grep 'FEHLER' <<<"$out")"
done
pg_inst g 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG_SIZE=unknown pg_update --ref v0.40.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'WARN: size of the PostgreSQL 17 cluster unreadable' <<<"$out" \
    && [ "$(pg_steps)" = "stop dump pg18 drop restore stack " ]; } \
  && ok "an unreadable size is a warning, the move runs" || bad "unreadable size: rc=$rc steps '$(pg_steps)' $out"

# A failed move rolls back: files and pins on 0.34.0, the new volume and the dump
# gone, the old volume as it was, 17 started again on it.
pg_rolled_back() {   # $1 what, $2 the steps
  msg=$(grep 'FEHLER: ' <<<"$out")
  { [ $rc -ne 0 ] && grep -q 'zurueckgerollt auf 0\.34\.0' <<<"$msg" && pinned_on "$INST" 0.34.0 \
      && grep -q 'marker: 0.34.0' "$INST/docker-compose.yml" && pg_no_dump \
      && [ -e "$VOLS/ahproj_postgres-data" ] && [ ! -e "$VOLS/ahproj_postgres18-data" ] \
      && [ "$(pg_steps)" = "$2" ] && ! grep -q 'Alembic revisions before' <<<"$out"; } \
    && ok "$1: rolled back, the new volume removed, the old one kept" \
    || bad "$1: rc=$rc steps '$(pg_steps)' vols $(ls "$VOLS") $msg"
}
pg_inst h 0.34.0 "$SRC_NEW"
out=$(AH_TEST_DUMP_FAIL=1 pg_update --ref v0.40.0 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
pg_rolled_back "a failed dump" "stop dump undo stack "
grep -q 'the move to PostgreSQL 18 failed' <<<"$msg" && ok "a failed dump names the move" || bad "failed dump: $msg"
pg_inst i 0.34.0 "$SRC_NEW"
out=$(AH_TEST_RESTORE_FAIL=1 pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "a failed restore" "stop dump pg18 drop restore undo stack "
pg_inst i2 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG_UP_FAIL=1 pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "18 that does not start" "stop dump pg18 undo stack "
# 18 started, but not the server the DROP must hit: refused before it, rolled back.
pg_inst i3 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG18_MOUNTS=ahproj_postgres-data pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "a started postgres on the old volume" "stop dump pg18 undo stack "
grep -qF 'ERROR: the started postgres does not run on ahproj_postgres18-data (volumes: ahproj_postgres-data), nothing dropped.' <<<"$out" \
  && ok "a started postgres on the old volume: the message names its volumes" || bad "postgres on the old volume: $out"
pg_inst i4 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG18_VERNUM=170006 pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "a started postgres that is 17" "stop dump pg18 undo stack "
grep -qF 'ERROR: the started postgres is not PostgreSQL 18 (server_version_num 170006), nothing dropped.' <<<"$out" \
  && ok "a started postgres that is 17: the message names its version" || bad "postgres 17 started: $out"
for v in '' 1800010 190000; do
  pg_inst "i5$v" 0.34.0 "$SRC_NEW"
  out=$(AH_TEST_PG18_VERNUM="$v" pg_update --ref v0.40.0 2>&1); rc=$?
  pg_rolled_back "server_version_num '$v'" "stop dump pg18 undo stack "
done
pg_inst i6 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG18_CID='' pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "no started postgres container" "stop dump pg18 undo stack "
pg_inst i7 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG_PS_FAIL=after pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "docker does not name the started container" "stop dump pg18 undo stack "
grep -qF 'ERROR: the postgres container cannot be looked up (docker compose ps -q postgres failed), nothing dropped.' <<<"$out" \
  && ok "a failed lookup after the start is told" || bad "failed lookup after the start: $out"
pg_inst i8 0.34.0 "$SRC_NEW"
out=$(AH_TEST_PG_INSPECT_FAIL=after pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "docker does not read the volumes of the started container" "stop dump pg18 undo stack "
grep -qF 'ERROR: the volumes of the postgres container cannot be read (docker inspect cid18 failed), nothing dropped.' <<<"$out" \
  && ok "a failed inspect after the start is told" || bad "failed inspect after the start: $out"
pg_inst j 0.34.0 "$SRC_NEW"
out=$(AH_TEST_RESTORE_FAIL=1 pg_update --ref v0.40.0 --no-rollback 2>&1); rc=$?
pg_rolled_back "--no-rollback and a failed restore" "stop dump pg18 drop restore undo stack "
grep -q -- '--no-rollback does not keep an unfinished move to PostgreSQL 18' <<<"$out" \
  && ok "--no-rollback says it does not keep the unfinished move" || bad "--no-rollback, unfinished move: $out"
pg_inst k 0.34.0 "$SRC_NEW"
out=$(AH_TEST_RESTORE_FAIL=1 AH_TEST_VOLRM_FAIL=1 pg_update --ref v0.40.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && pinned_on "$INST" 0.34.0 \
    && grep -qF 'WARN: could not remove ahproj_postgres18-data; remove it before the next update: docker volume rm ahproj_postgres18-data' <<<"$out"; } \
  && ok "a new volume that cannot be removed: rolled back with the command to remove it" \
  || bad "volume rm fails: rc=$rc $out"
# The move succeeded, the stack does not get healthy: the data written since only
# lived in 18, the old volume is the state before the update.
pg_inst l 0.34.0 "$SRC_NEW"
out=$(AH_TEST_HEALTH=1 pg_update --ref v0.40.0 2>&1); rc=$?
pg_rolled_back "a failed start after the move" "stop dump pg18 drop restore stack undo stack "

# --redeploy on a compose file on 18 while the data are still in the old volume
# (an update that ended half way) would start an empty database.
pg_inst m 0.40.0 "$SRC_PG"; before=$(snapshot_install "$INST")
out=$(pg_update --redeploy 2>&1); rc=$?
msg=$(grep 'FEHLER: ' <<<"$out")
{ [ $rc -ne 0 ] && grep -q 'would start an empty PostgreSQL 18' <<<"$msg" \
    && grep -qF -- './scripts/update.sh --ref v0.40.0' <<<"$msg" \
    && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
  && ok "--redeploy with the data still in the old volume: refused, the way on named" \
  || bad "--redeploy, data in the old volume: rc=$rc docker $(tr '\n' ';' < "$DLOG") $msg"
pg_inst n 0.40.0 "$SRC_PG"; : > "$VOLS/ahproj_postgres18-data"
out=$(AH_TEST_PG_MOUNTS=ahproj_postgres18-data pg_update --redeploy 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q '^compose pull' "$DLOG"; } \
  && ok "--redeploy after the move runs" || bad "--redeploy after the move: rc=$rc $out"

# An empty BACKUP_ARGS expands to nothing only behind ${a[@]+…}: bash < 4.4 calls a
# bare "${a[@]}" of an empty array unbound under set -u (R-2223). The bash here is
# newer, so the use sites are read: each guarded, or behind a length check.
unguarded=$(grep -n '"\${BACKUP_ARGS\[@\]}"' "$REPO_ROOT/scripts/update.sh" \
  | grep -vF '${BACKUP_ARGS[@]+"${BACKUP_ARGS[@]}"}' | grep -vF '[ ${#BACKUP_ARGS[@]} -gt 0 ] &&')
uses=$(grep -c 'BACKUP_ARGS\[@\]' "$REPO_ROOT/scripts/update.sh")
{ [ -z "$unguarded" ] && [ "$uses" -ge 3 ]; } && ok "every use of an empty BACKUP_ARGS holds under set -u of bash < 4.4" \
  || bad "BACKUP_ARGS unguarded: $unguarded (uses $uses)"

# ── 48. a failing backup-first ends the update before anything changes ──────
INST="$WORK/inst48"; make_install 0.33.0 "$SRC_OLD" "$INST"; DLOG="$WORK/docker48.log"; rm -f "$DLOG"
printf '#!/usr/bin/env bash\necho "[backup] stub failure" >&2\nexit 3\n' > "$INST/scripts/backup.sh"
before=$(snapshot_install "$INST")
out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.34.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Backup-first failed: update aborted, nothing changed\.' <<<"$out" \
    && [ "$(snapshot_install "$INST")" = "$before" ] \
    && [ -z "$(find "$INST/backups" -mindepth 1 2>/dev/null)" ] && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
  && ok "a failing backup-first: exit $rc, told in English, nothing changed, no pull or up" \
  || { echo "$out" | sed 's/^/    │ /'; bad "failing backup-first: rc=$rc changed: $(diff <(echo "$before") <(snapshot_install "$INST") | grep '^>' | tr '\n' ';') docker $(tr '\n' ';' < "$DLOG" 2>/dev/null) backups: $(find "$INST/backups" -mindepth 1 -printf '%f ' 2>&1)"; }

# ── 49. IMAGES in the bundle: tag plus digest, read back, a bad file stops (R-0460)
# images_for <ver> — a valid IMAGES file for <ver>, image n gets digest 000…0n.
images_for() {
  local i=1 k
  for k in SERVER:server GATEWAY:gateway FRPS:frps CA_ISSUER:ca-issuer MONITORING:monitoring; do
    printf '%s_IMAGE=ghcr.io/admincave/adminhelper/%s:%s@sha256:%064d\n' "${k%%:*}" "${k#*:}" "$1" "$i"
    i=$((i + 1))
  done
}
SRC_D="$WORK/src-0.35.0"; make_src 0.35.0 "$SRC_D"
make_release 0.35.0 "$SRC_D" "$DL" "$API" "" "$(images_for 0.35.0)"
INST="$WORK/inst49"; make_install 0.33.0 "$SRC_OLD" "$INST"
out=$(run_update "$INST" --ref v0.35.0 2>&1); rc=$?
n=0
while IFS= read -r want; do
  [ "$(LC_ALL=C grep -a -c -x -F "$want" "$INST/.env")" = 1 ] && n=$((n + 1))
done <<< "$(images_for 0.35.0)"
{ [ $rc -eq 0 ] && [ "$n" = 5 ] && [ "$(grep -c '_IMAGE=' "$INST/.env")" = 5 ] \
    && grep -q 'Images gepinnt auf :0.35.0@sha256 (Digest aus dem signierten Bundle)' <<<"$out"; } \
  && ok "a bundle with IMAGES pins tag and digest of all five images" \
  || { echo "$out" | sed 's/^/    │ /'; bad "IMAGES pins: rc=$rc, $n of 5 lines"; }
# The pins live in .env; the swap leaves no copy of IMAGES in the install directory.
[ ! -e "$INST/IMAGES" ] && ok "update leaves no IMAGES in the install directory" \
  || bad "update left IMAGES in the install directory"
# The version in front of the digest is still the installed version.
out=$(run_update "$INST" --check --ref v0.35.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Installiert: 0.35.0 ' <<<"$out"; } \
  && ok "--check reads the version of a :X.Y.Z@sha256 pin" || bad "--check on a digest pin: rc=$rc $out"
# A present IMAGES that does not fit the target stops before anything changes.
SRC_E="$WORK/src-0.36.0"; make_src 0.36.0 "$SRC_E"
make_release 0.36.0 "$SRC_E" "$DL" "$API" "" "$(images_for 0.35.0)"
DLOG="$WORK/docker49.log"; rm -f "$DLOG"
before=$(snapshot_install "$INST")
out=$(AH_TEST_DOCKER_LOG="$DLOG" run_update "$INST" --ref v0.36.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'the IMAGES file of the bundle is invalid; aborted, nothing changed\.' <<<"$out" \
    && [ "$(snapshot_install "$INST")" = "$before" ] && ! grep -qE '^compose (pull|up -d)' "$DLOG"; } \
  && ok "IMAGES of another version: exit $rc, nothing changed, no pull or up" \
  || { echo "$out" | sed 's/^/    │ /'; bad "bad IMAGES: rc=$rc docker $(tr '\n' ';' < "$DLOG" 2>/dev/null)"; }

# ── 50. the swap removes only scripts the installed release shipped (R-2224) ──
# 0.37.0 no longer ships restore.sh. The admin keeps a script of their own in scripts/.
SRC_37="$WORK/src-0.37.0"; make_src 0.37.0 "$SRC_37"; rm "$SRC_37/scripts/restore.sh"
make_release 0.37.0 "$SRC_37" "$DL" "$API"
shipped_inst() {   # $1 dir: an install of 0.34.0 with an own script, with the list of 0.34.0
  make_install 0.34.0 "$SRC_NEW" "$1"
  ( cd "$1" && find docker-compose.yml .env.example scripts -type f | sort ) > "$1/.shipped-paths"
  printf '#!/bin/sh\necho own\n' > "$1/scripts/own-hook.sh"; chmod +x "$1/scripts/own-hook.sh"
}
INST="$WORK/inst50a"; shipped_inst "$INST"
out=$(run_update "$INST" --ref v0.37.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ -x "$INST/scripts/own-hook.sh" ] && [ ! -e "$INST/scripts/restore.sh" ] \
    && grep -q 'Keeping scripts/own-hook.sh: the installed release did not ship it' <<<"$out" \
    && grep -q 'Entferne nicht mehr ausgelieferte Datei: scripts/restore.sh' <<<"$out"; } \
  && ok "with the list: the own script stays, the dropped restore.sh goes" \
  || bad "swap with the list: rc=$rc $(ls "$INST/scripts" | tr '\n' ' ')"
{ grep -qx 'scripts/update.sh' "$INST/.shipped-paths" && ! grep -qx 'scripts/restore.sh' "$INST/.shipped-paths" \
    && ! grep -qx 'scripts/own-hook.sh' "$INST/.shipped-paths" && ! grep -q '^\./' "$INST/.shipped-paths" \
    && [ ! -e "$INST/.shipped-paths.ah-new" ]; } \
  && ok "after the update .shipped-paths lists what 0.37.0 shipped" \
  || bad ".shipped-paths after the update: $(tr '\n' ' ' < "$INST/.shipped-paths")"
# An install from before the list: the old rule, every script the release lacks goes.
INST="$WORK/inst50b"; shipped_inst "$INST"; rm "$INST/.shipped-paths"
out=$(run_update "$INST" --ref v0.37.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ ! -e "$INST/scripts/own-hook.sh" ] && [ ! -e "$INST/scripts/restore.sh" ] \
    && [ -f "$INST/.shipped-paths" ]; } \
  && ok "without a list: as before, and the list is there afterwards" \
  || bad "swap without a list: rc=$rc $(ls "$INST/scripts" | tr '\n' ' ')"
# The list cannot be written (its temp name is a dangling symlink): the warning names
# what the next update does, with the old list there and without one.
INST="$WORK/inst50d"; shipped_inst "$INST"; ln -s "$WORK/no-such-dir/x" "$INST/.shipped-paths.ah-new"
list_before=$(cat "$INST/.shipped-paths")
out=$(run_update "$INST" --ref v0.37.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(cat "$INST/.shipped-paths")" = "$list_before" ] && [ ! -L "$INST/.shipped-paths.ah-new" ] \
    && grep -qF 'the list of the release before stays; the next update keeps a scripts/*.sh that only this release shipped' <<<"$out"; } \
  && ok "the list cannot be written: the old one stays, and the warning says so" \
  || bad "unwritable list, old one there: rc=$rc $(grep 'shipped-paths' <<<"$out")"
INST="$WORK/inst50e"; shipped_inst "$INST"; rm "$INST/.shipped-paths"
ln -s "$WORK/no-such-dir/x" "$INST/.shipped-paths.ah-new"
out=$(run_update "$INST" --ref v0.37.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ ! -e "$INST/.shipped-paths" ] \
    && grep -qF '.shipped-paths not written; the next update removes every scripts/*.sh its release does not ship.' <<<"$out"; } \
  && ok "the list cannot be written and none is there: the warning names the old rule" \
  || bad "unwritable list, none there: rc=$rc $(grep 'shipped-paths' <<<"$out")"
# A rollback keeps the list of the release it goes back to.
INST="$WORK/inst50c"; shipped_inst "$INST"; list_before=$(cat "$INST/.shipped-paths")
out=$(AH_TEST_HEALTH=1 run_update "$INST" --ref v0.37.0 2>&1); rc=$?
{ [ $rc -ne 0 ] && [ "$(cat "$INST/.shipped-paths")" = "$list_before" ] && [ -e "$INST/scripts/restore.sh" ]; } \
  && ok "a rollback leaves the list of 0.34.0" || bad "list after a rollback: rc=$rc $(grep FEHLER <<<"$out")"

# ── 51. runs that install no release name the Valid-Until of the agent repo (R-1982) ──
repo_release() {   # $1 install dir, $2 date offset for Valid-Until
  mkdir -p "$1/repo/apt/dists/stable"
  { echo "Origin: AdminHelper"
    echo "Valid-Until: $(LC_ALL=C date -u -d "$2" '+%a, %d %b %Y %H:%M:%S UTC')"
    echo "Architectures: amd64"; } > "$1/repo/apt/dists/stable/Release"
}
INST="$WORK/inst51"; make_install 0.34.0 "$SRC_NEW" "$INST"
repo_release "$INST" "+90 days +1 hour"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Agent repo valid until: .* (90 days left)' <<<"$out" && ! grep -q 'WARNING: the agent repo' <<<"$out"; } \
  && ok "--check names the repo's Valid-Until, no warning 90 days ahead" || bad "--check, 90 days: rc=$rc $out"
repo_release "$INST" "+10 days +1 hour"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'WARNING: the agent repo expires in 10 days' <<<"$out"; } \
  && ok "--check warns 10 days ahead" || bad "--check, 10 days: rc=$rc $out"
out=$(run_update "$INST" 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Bereits auf der neuesten' <<<"$out" && grep -q 'WARNING: the agent repo expires in 10 days' <<<"$out"; } \
  && ok "the up-to-date run warns as well" || bad "up to date, 10 days: rc=$rc $out"
out=$(run_update "$INST" --redeploy --skip-backup 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'WARNING: the agent repo expires in 10 days' <<<"$out"; } \
  && ok "--redeploy warns as well" || bad "--redeploy, 10 days: rc=$rc $out"
repo_release "$INST" "+30 days +1 hour"
out=$(run_update "$INST" --check 2>&1)
{ grep -q '(30 days left)' <<<"$out" && ! grep -q 'WARNING: the agent repo' <<<"$out"; } \
  && ok "no warning at 30 days" || bad "--check, 30 days: $out"
repo_release "$INST" "+2 hours"
out=$(run_update "$INST" --check 2>&1)
grep -q 'WARNING: the agent repo expires in less than a day (.*its repo is valid for 180 days from its build' <<<"$out" \
  && ok "--check, hours before the end: less than a day, not 0 days" || bad "--check, 2 hours: $out"
repo_release "$INST" "-1 day"
out=$(run_update "$INST" --check 2>&1)
grep -q 'WARNING: the agent repo expired on ' <<<"$out" && ok "--check names an expired repo" || bad "--check, expired: $out"
rm -rf "$INST/repo"
out=$(run_update "$INST" --check 2>&1); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'Agent repo\|agent repo' <<<"$out"; } \
  && ok "--check without a repo says nothing of it" || bad "--check without a repo: rc=$rc $out"

# ── one of update.sh, backup.sh and restore.sh at a time (R-2098) ─────────────
# Another run holds the lock of the install dir: update.sh stops before it changes
# anything (--check takes no lock). Without another holder the backup.sh it starts
# finds the lock taken by its parent and AH_OPS_LOCK set to the dir.
INST="$WORK/inst-lock"; make_install 0.34.0 "$SRC_NEW" "$INST"
before=$(snapshot_install "$INST")
out=$( exec 8>>"$INST/.adminhelper-ops.lock"; flock -n 8 || exit 99; run_update "$INST" --ref v0.33.0 2>&1 ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'already running in this directory' <<<"$out" \
    && [ "$(snapshot_install "$INST")" = "$before" ] && ! ls "$INST"/backups/runtime-prev-*.tar.gz >/dev/null 2>&1; } \
  && ok "lock: update.sh stops while another run holds it, nothing changed" || bad "update locked: rc=$rc $out"
out=$( exec 8>>"$INST/.adminhelper-ops.lock"; flock -n 8 || exit 99; run_update "$INST" --check 2>&1 ); rc=$?
[ $rc -eq 0 ] && ok "lock: --check runs while another run holds it" || bad "--check locked: rc=$rc $out"
cat > "$INST/scripts/backup.sh" <<'STUB'
#!/usr/bin/env bash
held=no; flock -n .adminhelper-ops.lock true || held=yes
echo "held=$held env=$([ "${AH_OPS_LOCK:-}" = "$PWD" ] && echo dir || echo other)" > backups/lock-seen
mkdir -p backups; : > backups/adminhelper-backup-test.tar.gz
echo "[backup] OK -> backups/adminhelper-backup-test.tar.gz (0)"
STUB
out=$(run_update "$INST" --ref v0.33.0 2>&1); rc=$?
rc2=0; flock -n "$INST/.adminhelper-ops.lock" true || rc2=$?
{ [ $rc -eq 0 ] && [ "$(cat "$INST/backups/lock-seen" 2>/dev/null)" = "held=yes env=dir" ] && [ $rc2 -eq 0 ]; } \
  && ok "lock: the backup.sh of an update runs under its lock, free after" \
  || bad "update lock inherited: rc=$rc seen=[$(cat "$INST/backups/lock-seen" 2>/dev/null)] free=$rc2 $out"

# ── the number of full backups (R-2229) ─────────────────────────────────────
# After its backup, update.sh names how many full backups backups/ holds and, from
# four on, the command that thins them out; it deletes none (Kevin 2026-12-22).
# It counts what --keep would: its own names, files of this user, no link.
INST="$WORK/inst-count"; make_install 0.34.0 "$SRC_NEW" "$INST"
sed -i 's/adminhelper-backup-test/adminhelper-backup-2026-12-04_10-00-00/g' "$INST/scripts/backup.sh"
mkdir -p "$INST/backups/adminhelper-backup-2026-12-01_10-00-00.tar.gz"
: > "$INST/backups/adminhelper-backup-before-upgrade.tar.gz"
ln -s adminhelper-backup-before-upgrade.tar.gz "$INST/backups/adminhelper-backup-2026-12-02_10-00-00.tar.gz"
out=$(run_update "$INST" --ref v0.33.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Full backups in backups/: 1\.' <<<"$out" && ! grep -q -- '--keep N' <<<"$out"; } \
  && ok "backups: update.sh names one full backup, no hint" || bad "one backup: rc=$rc $out"
INST="$WORK/inst-count4"; make_install 0.34.0 "$SRC_NEW" "$INST"
sed -i 's/adminhelper-backup-test/adminhelper-backup-2026-12-04_10-00-00/g' "$INST/scripts/backup.sh"
mkdir -p "$INST/backups"
# One of them encrypted (backup.sh --age, R-0630): it counts, a checksum beside it does not.
for d in 01_10-00-00.tar.gz 02_10-00-00.tar.gz.age 03_10-00-00.tar.gz 03_10-00-00.tar.gz.sha256; do : > "$INST/backups/adminhelper-backup-2026-12-$d"; done
out=$(run_update "$INST" --ref v0.33.0 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Full backups in backups/: 4\.' <<<"$out" \
    && grep -qF './scripts/backup.sh --keep N' <<<"$out" \
    && [ "$(ls "$INST"/backups/adminhelper-backup-*.tar.gz* | wc -l)" -eq 5 ]; } \
  && ok "backups: from four on update.sh names --keep N and deletes none" || bad "four backups: rc=$rc $out"
# The update brought the release's own backup.sh stub back.
sed -i 's/adminhelper-backup-test/adminhelper-backup-2026-12-04_10-00-00/g' "$INST/scripts/backup.sh"
out=$(run_update "$INST" --redeploy 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Full backups in backups/: 4\.' <<<"$out" && grep -qF -- '--keep N' <<<"$out" \
    && [ "$(ls "$INST"/backups/adminhelper-backup-*.tar.gz* | wc -l)" -eq 5 ]; } \
  && ok "backups: --redeploy names them too" || bad "redeploy count: rc=$rc $out"

echo
echo "──────────────────────────────────────────"
echo "  update_test: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ] || exit 1
[ -z "$LOCALE_SKIP" ] || echo "SKIP: $LOCALE_SKIP"
[ -z "$BLANK_SKIP" ] || echo "SKIP: $BLANK_SKIP"
[ -z "$RIGHTS_SKIP" ] || echo "SKIP: $RIGHTS_SKIP"
[ -z "$TTY_SKIP" ] || echo "SKIP: $TTY_SKIP"
[ -z "$LOCALE_SKIP$BLANK_SKIP$RIGHTS_SKIP$TTY_SKIP" ] || exit 75
