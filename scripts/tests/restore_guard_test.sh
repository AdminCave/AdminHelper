#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# restore_guard_test.sh — hermetic tests for restore.sh, pg-restore.sh and backup.sh.
#
# 1-4: the tar-escape guard. It (reject absolute / ../ paths and sym/hardlink
# members) runs BEFORE any docker call or the confirm prompt, so it's testable
# with just tar + crafted archives — no stack needed. A genuine archive passes the
# guard and stops at the confirm (exit 0); a crafted one is rejected (exit 1). The
# grep patterns are fragile (locale-dependent tar output), so a regression could
# silently disable the guard and let a hostile backup write outside the target
# (audit 6.66).
# 5: the wait for postgres, against a docker stub that plays a fresh host.
# 6-9: after a restore of the server DB, restore.sh and pg-restore.sh move the
# install time of the certificate register to now (R-0224), against stubs; without
# the server DB nothing is moved.
# 10-11: backup.sh, against a docker stub and a tar wrapper that logs the mode of
# the archive right after writing it, under umask 022: the archive is 0600 from the
# first byte and gets its name only once complete, a new output dir is 0700; a
# failed archive write leaves the output dir empty.
# 12-14: backup.sh's env.sanitized, against the same stubs and an awk wrapper: under
# C.UTF-8 it is .env byte for byte without the CA_ROOT_PASSPHRASE lines, a Latin-1
# and a NUL byte included; a failing filter aborts the backup and leaves the output
# dir empty; a .env with nothing but the passphrase gives an empty env.sanitized.
# 15: env.sanitized drops CA_ROOT_PASSPHRASE in every key form compose reads
# (export, whitespace around the separator, ':' as the separator) and keeps a key
# that only starts with it.
# 15b: env.sanitized drops the passphrase behind another statement of the line and
# keeps that statement, and a commented-out value over lines with all its lines.
# 15c: env.sanitized drops the passphrase whose statement begins behind the quote
# of another key's value over lines, and the line its value runs on to; the quote
# that closes that other value stays.
# 15d: a passphrase statement read behind a quote inside the closed value of another
# key goes, but that value's closing quote stays; the bytes behind it go too (15e:
# there the passphrase's own value may begin). 15f: a commented line that holds that
# closing quote stays with it; 15g: a statement compose reads behind it goes whole.
# 15h: in a file compose refuses, the passphrase statement goes whole, no quote kept.
# 15l: a key with a byte from \200 on counts as one compose may refuse (as 15h).
# 15i: a line with an empty key compose takes: the closing quote of another value stays.
# 15j: the quoted value of an empty key runs on to its closing quote, like any other;
# 15k: that closing quote stays.
# 16: backup.sh, against the same stubs and a date stub that fixes the archive
# name: a directory under that name fails the backup and takes no archive, and no
# temp file stays; a symlink under it is replaced by the archive, its target
# stays untouched.
# 17: backup.sh, against the same stubs and a sync wrapper: the archive is synced
# before the rename and the output dir after it; a failing sync fails the backup
# and leaves the output dir empty.
# 11b: backup.sh stages beside the archive, not in TMPDIR; an unreadable part archive
# fails it; the manifest names app version, Alembic revisions and PostgreSQL version.
# 18: backup.sh --help prints the comment header and stops at the usage line.
# 19: under C.UTF-8, env.sanitized also drops CA_ROOT_PASSPHRASE commented out,
# behind a BOM or Unicode whitespace, with NBSP before the separator, and the
# continuation lines of a quoted value over several lines, to the end of the file
# if it never closes; a quote after an even number of backslashes closes the
# value, as compose reads it.
# 20: backup.sh writes the archive only into the temp file it created: a link to a
# file, an own file or a FIFO under the temp name, a temp file another tool made 0644
# (a mount without Unix mode) or one with a second hard link fails the backup with
# the hint to back up locally, leaves the other file as it was and no archive; so
# does a temp name swapped for a link after the open (a stat wrapper does the swap) and
# a temp path that leads out of the output dir through a linked dir; a name swapped
# for a dangling link just before the open creates nothing through it.
# 21: the archive is 0600 in an output dir with a default ACL.
# 22: --output with a trailing slash: the temp file still counts as in the output dir.
# 23-25: restore.sh and the service roles, against a docker stub that logs argv and the
# PGPASSWORD it gets: a missing role password in .env stops the restore before any
# docker call, with the hint to init-secrets.sh, and the environment stands in for
# .env as it does for compose; db-init runs before the first pg_restore, each DB goes
# back as its role, nothing as adminhelper, and no password shows in an argv.
# 26: restore.sh takes the volume prefix and the helper image from docker compose
# config, against a compose stub: COMPOSE_PROJECT_NAME of .env counts, the helpers
# run the pinned postgres image without a network; a failing config or no image
# stops it before anything changes.
# 27: restore.sh on a host without a database volume, against the same stub: without
# .env the .env of the backup (plus CA_ROOT_PASSPHRASE=) is there before postgres
# starts; without either it stops, unless POSTGRES_PASSWORD is in the environment;
# an existing .env stays; a volume without POSTGRES_PASSWORD stops it, with it in
# the environment it restores.
# 30: restore.sh refuses an archive another user owns or can write, or one in a folder
# others can write to without the sticky bit, unless --allow-foreign; its arguments
# come in any order.
# 31: one run at a time (R-2098): backup.sh and restore.sh stop while another holds the
# lock of the install dir and hold it themselves while they dump or restore, a run started
# by the holder goes on, the lock is free after; the lock file is the owner's only.
# 32: backup.sh --keep N (R-2229): after the backup, the oldest archives of the output dir
# go until N are left, the new one always stays, other files stay and names not in
# backup.sh's form neither count nor go; an N below 1, above 999999 or not a number stops
# it before the backup; without --keep nothing goes.
# 33: backup.sh --age/--gpg (R-0630): the archive is encrypted for that key, 0600, no plain
# one beside it, and --keep counts it; a missing tool, a key it cannot use, a short key id
# or both switches stop it before the dumps; a failing tar or encryption leaves nothing;
# restore.sh names the command that decrypts. gpg is the real one, age a stub.
#
# Run: bash scripts/tests/restore_guard_test.sh   (needs bash, tar, coreutils, gpg, the
#      locale C.UTF-8: without it tests 12 and 19 cannot run, and the test ends with 75)

# shellcheck disable=SC2015
set -uo pipefail
# The archives below are made as root makes them (umask 022): restore.sh refuses one that
# others can write (case 30), which a group-writable umask 002 would make every archive.
umask 022

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
RESTORE="$REPO_ROOT/scripts/restore.sh"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# restore.sh reads the role passwords from the environment before .env, as compose
# does: none may leak in from the caller.
unset SERVER_DB_PASSWORD SCHEDULER_DB_PASSWORD MONITOR_DB_PASSWORD CA_DB_PASSWORD BACKUP_DB_PASSWORD POSTGRES_PASSWORD
# restore.sh wants a compose file in the directory it runs in (31); the directories here
# have none, the docker stubs read none.
export COMPOSE_FILE=docker-compose.yml
ROLE_ENV='SERVER_DB_PASSWORD=pw-server
SCHEDULER_DB_PASSWORD=pw-scheduler
MONITOR_DB_PASSWORD=pw-monitor
CA_DB_PASSWORD=pw-ca
BACKUP_DB_PASSWORD=pw-backup'
# The stubs of 5-7 and 23-25 answer every docker volume inspect: the database volume
# exists there, and restore.sh then needs POSTGRES_PASSWORD (case 27d).
PG_ENV='POSTGRES_PASSWORD=pw-pg'
printf '%s\n' "$ROLE_ENV" "$PG_ENV" > "$WORK/.env"

# --- craft archives ---------------------------------------------------------
# clean: a normal backup-shaped archive
mkdir -p "$WORK/good"
printf 'services: {}\n' > "$WORK/good/docker-compose.yml"
printf 'test\n'        > "$WORK/good/MANIFEST.txt"
tar czf "$WORK/good.tar.gz" -C "$WORK/good" .

# absolute path member (-P keeps the leading /, else tar strips it)
printf 'x\n' > "$WORK/evil"
tar -Pczf "$WORK/abs.tar.gz" "$WORK/evil" 2>/dev/null

# ../ escape member (-P keeps the leading ../, else tar strips it)
mkdir -p "$WORK/sub"; printf 'x\n' > "$WORK/sub/evil"
( cd "$WORK/sub" && tar -Pczf "$WORK/dotdot.tar.gz" ../sub/evil 2>/dev/null )

# symlink member
ln -sf /etc/passwd "$WORK/link"
tar czf "$WORK/sym.tar.gz" -C "$WORK" link

# The compose stub: compose config names AH_TEST_PROJECT, else the
# COMPOSE_PROJECT_NAME of an --env-file, else drproj, and the postgres image pinned
# by digest (none with AH_TEST_NO_IMAGE=1); with AH_TEST_CONFIG_FAIL=1 compose config
# fails (with 2: its message holds control characters); compose config --services
# names postgres and server (fails with AH_TEST_SERVICES_FAIL=1). The image of server is
# SERVER_IMAGE of the --env-file (or the default), its backslash escapes expanded as
# compose expands those of a double-quoted value; compose config renders it as compose's
# YAML does (plain, a block for a line break, quoted with escapes for a control
# character), and compose config --images server names the image of postgres too, as
# compose names those of the dependencies (server depends on postgres; v5.6.1). docker
# volume inspect finds a volume only with AH_TEST_PGVOL=1, pg_restore -f /dev/null of a
# dump fails with AH_TEST_DUMP_BAD=1, compose up -d --wait fails with AH_TEST_WAIT_FAIL=1,
# compose up --help knows no --wait with AH_TEST_OLD_COMPOSE=1, and with AH_TEST_PGVOL=17 only
# the postgres-data volume of PostgreSQL 17.
# With STUB_DIR it logs every call, keeps the .env as compose up -d postgres finds it and
# the last --env-file as compose read it (envfile.seen).
mkdir -p "$WORK/cfg/bin"
cat > "$WORK/cfg/bin/docker" <<'STUB'
#!/usr/bin/env bash
[ -z "${STUB_DIR:-}" ] || echo "$*" >> "$STUB_DIR/calls.log"
ef=""
if [ "$1 ${2:-}" = "compose --env-file" ]; then ef="$3"; shift 3; set -- compose "$@"; fi
[ -z "${STUB_DIR:-}" ] || [ -z "$ef" ] || cp "$ef" "$STUB_DIR/envfile.seen"
PG_IMAGE='postgres:17-alpine@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
server_image() {
  local i=""; [ -z "$ef" ] || i=$(sed -n 's/^SERVER_IMAGE=//p' "$ef" | tail -n 1)
  printf '%b\n' "${i:-ghcr.io/admincave/adminhelper/server:latest}"
}
case "$*" in
  "volume inspect "*)
    [ "${AH_TEST_PGVOL:-}" = 1 ] || { [ "${AH_TEST_PGVOL:-}" = 17 ] && [ "${3%_postgres-data}" != "$3" ]; } || exit 1 ;;
  "compose up -d postgres") [ -z "${STUB_DIR:-}" ] || [ ! -f .env ] || cp .env "$STUB_DIR/env.at-pg-start" ;;
  "compose up -d --wait --wait-timeout "*) [ "${AH_TEST_WAIT_FAIL:-}" != 1 ] || exit 1 ;;
  "compose up --help")
    echo '  -d, --detach      Detached mode'
    [ "${AH_TEST_OLD_COMPOSE:-}" = 1 ] || printf '      --wait            Wait for services\n      --wait-timeout int  Maximum duration\n' ;;
  "compose config")
    [ "${AH_TEST_CONFIG_FAIL:-}" != 1 ] || { echo 'service "server" refers to undefined volume zz-missing' >&2; exit 1; }
    [ "${AH_TEST_CONFIG_FAIL:-}" != 2 ] || { printf 'zz-cfg\033[2K\r hidden\n' >&2; exit 1; }
    p="${AH_TEST_PROJECT:-}"
    [ -n "$p" ] || [ -z "$ef" ] || p=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$ef" | tail -n 1)
    echo "name: ${p:-drproj}"; echo 'services:'
    echo '  postgres:'; echo "    image: $PG_IMAGE"
    echo '  server:'; echo '    depends_on:'; echo '      postgres:'
    echo '        condition: service_healthy'
    img=$(server_image)
    if [ "$img" != "${img%%$'\n'*}" ]; then
      echo '    image: |-'; sed 's/^/      /' <<<"$img"
    elif LC_ALL=C grep -q '[[:cntrl:]]' <<<"$img"; then
      printf '    image: "%s"\n' "$(sed 's/\x1b/\\e/g; s/\r/\\r/g' <<<"$img")"
    else
      echo "    image: $img"
    fi
    echo '    networks:'; echo '      default: null' ;;
  "compose config --images postgres") [ "${AH_TEST_NO_IMAGE:-}" = 1 ] || echo "$PG_IMAGE" ;;
  "compose config --services")
    [ "${AH_TEST_SERVICES_FAIL:-}" != 1 ] || { echo 'zz-services-failed' >&2; exit 1; }
    echo postgres; echo server ;;
  "compose config --images server") echo "$PG_IMAGE"; server_image ;;
  "run --rm --network none --entrypoint pg_restore "*) [ "${AH_TEST_DUMP_BAD:-}" != 1 ] || exit 1 ;;
  *pg_restore*|*ON_ERROR_STOP*) cat >/dev/null ;;
esac
exit 0
STUB
chmod +x "$WORK/cfg/bin/docker"

run_restore() { ( cd "$WORK" && PATH="$WORK/cfg/bin:$PATH" bash "$RESTORE" "$1" </dev/null 2>&1 ); }

# --- 1. clean archive passes the guard, stops at the confirm ────────────────
out=$(run_restore "$WORK/good.tar.gz")
# The guard passes (no rejection); restore then reaches the confirm and stops on the
# EOF read — the point is that the guard did NOT reject a legitimate archive.
{ grep -q 'Fortfahren' <<<"$out" && ! grep -qiE 'absolute oder|Sym-/Hardlink' <<<"$out"; } \
  && ok "clean archive passes the guard (reaches the confirm)" || bad "clean archive: [$out]"

# --- 2. absolute path member rejected ──────────────────────────────────────
out=$(run_restore "$WORK/abs.tar.gz"); rc=$?
{ [ $rc -ne 0 ] && grep -q 'absolute' <<<"$out"; } && ok "absolute path rejected" || bad "absolute not rejected: rc=$rc out=[$out]"

# --- 3. ../ escape member rejected ──────────────────────────────────────────
out=$(run_restore "$WORK/dotdot.tar.gz"); rc=$?
{ [ $rc -ne 0 ] && grep -q 'absolute oder' <<<"$out"; } && ok "../ escape rejected" || bad "../ not rejected: rc=$rc out=[$out]"

# --- 4. symlink member rejected ─────────────────────────────────────────────
out=$(run_restore "$WORK/sym.tar.gz"); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Sym-/Hardlink' <<<"$out"; } && ok "symlink member rejected" || bad "symlink not rejected: rc=$rc out=[$out]"

# --- 5. the wait for postgres takes the path restore_db takes ────────────────
# On a fresh volume the image's init server listens on the socket only: a socket
# pg_isready says ready at once, while 127.0.0.1 refuses until the restart. The
# stub plays that — TCP answers from its third probe on, a psql over TCP before
# then fails — and logs every call, so the order is checkable.
mkdir -p "$WORK/bin" "$WORK/dr"
cat > "$WORK/bin/docker" <<'STUB'
#!/usr/bin/env bash
tcp=$(cat "$STUB_DIR/tcp" 2>/dev/null || echo 0)
case "$*" in
  "compose up --help") printf '      --wait\n      --wait-timeout int\n' ;;  # Compose v2.17+
  *"pg_isready -h 127.0.0.1"*) tcp=$((tcp + 1)); echo "$tcp" > "$STUB_DIR/tcp"
                               rc=1; [ "$tcp" -ge 3 ] && rc=0 ;;
  *pg_isready*)                rc=0 ;;
  *psql*)                      rc=0; [ "$tcp" -ge 3 ] || rc=2 ;;
  *pg_restore*)                cat >/dev/null; rc=0
    [ -z "${AH_TEST_LOCK_PROBE:-}" ] || { flock -n "$AH_TEST_LOCK_PROBE" true && echo free || echo held; } >> "$STUB_DIR/lock.log" ;;
  "compose config")                   echo 'name: drproj'; rc=0 ;;
  "compose config --images postgres") echo 'postgres:17-alpine@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'; rc=0 ;;
  *)                           rc=0 ;;
esac
echo "rc=$rc $*" >> "$STUB_DIR/calls.log"
exit "$rc"
STUB
chmod +x "$WORK/bin/docker"
printf 'dump\n' > "$WORK/dr/adminhelper.dump"
tar czf "$WORK/dr.tar.gz" -C "$WORK/dr" .
out=$( cd "$WORK" && STUB_DIR="$WORK" PATH="$WORK/bin:$PATH" bash "$RESTORE" "$WORK/dr.tar.gz" --yes </dev/null 2>&1 ); rc=$?
ready=$(grep -n '^rc=0 .*pg_isready -h 127.0.0.1' "$WORK/calls.log" 2>/dev/null | head -n1 | cut -d: -f1)
first_psql=$(grep -nE 'psql|pg_restore|db-init' "$WORK/calls.log" 2>/dev/null | grep -v -- '--entrypoint pg_restore ' | head -n1 | cut -d: -f1)
[ $rc -eq 0 ] && ok "restore.sh finishes on a fresh host" || bad "fresh host: rc=$rc out=[$out]"
{ [ -n "$ready" ] && [ -n "$first_psql" ] && [ "$ready" -lt "$first_psql" ]; } \
  && ok "TCP is ready before the first database call" \
  || bad "no TCP pg_isready before the first database call: $(cat "$WORK/calls.log" 2>/dev/null)"

# --- 6./7. restore.sh reopens the register transition after the server DB ───
REOPEN="UPDATE certificate_register_state SET installed_at = timezone('UTC', now())"
mkdir -p "$WORK/reg/bin" "$WORK/reg/full" "$WORK/reg/mon" "$WORK/reg/a" "$WORK/reg/b"
cat > "$WORK/reg/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  "compose up --help") printf '      --wait\n      --wait-timeout int\n' ;;  # Compose v2.17+
  *ON_ERROR_STOP*)
    # The register reopen and the emptying before each pg_restore (R-1686) both send
    # their SQL on stdin; the log marks which one a call was.
    sql=$(cat)
    if grep -q certificate_register_state <<<"$sql"; then
      printf '%s\n' "$sql" > "$STUB_DIR/register.sql"; echo "REOPEN $*" >> "$STUB_DIR/calls.log"; exit 0
    fi
    printf '%s\n' "$sql" >> "$STUB_DIR/clear.sql"; echo "CLEAR $*" >> "$STUB_DIR/calls.log"
    # AH_STUB_CLEAR_FAIL=1: emptying the database fails (ON_ERROR_STOP).
    [ "${AH_STUB_CLEAR_FAIL:-0}" = 1 ] && exit 3; exit 0 ;;
  *pg_restore*)    cat >/dev/null ;;
  "compose config")                   echo 'name: drproj' ;;
  "compose config --images postgres") echo 'postgres:17-alpine@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' ;;
esac
echo "$*" >> "$STUB_DIR/calls.log"
exit 0
STUB
chmod +x "$WORK/reg/bin/docker"
printf 'dump\n' > "$WORK/reg/full/adminhelper.dump"
printf 'dump\n' > "$WORK/reg/mon/adminhelper_monitor.dump"
tar czf "$WORK/reg/full.tar.gz" -C "$WORK/reg/full" .
tar czf "$WORK/reg/mon.tar.gz" -C "$WORK/reg/mon" .
reg_restore() { ( cd "$WORK" && STUB_DIR="$1" PATH="$WORK/reg/bin:$PATH" bash "$RESTORE" "$2" --yes </dev/null 2>&1 ); }

out=$(reg_restore "$WORK/reg/a" "$WORK/reg/full.tar.gz"); rc=$?
restored=$(grep -n 'pg_restore' "$WORK/reg/a/calls.log" 2>/dev/null | grep -v -- '--entrypoint pg_restore ' | head -n1 | cut -d: -f1)
reopened=$(grep -n '^REOPEN ' "$WORK/reg/a/calls.log" 2>/dev/null | head -n1 | cut -d: -f1)
cleared=$(grep -n '^CLEAR .*-U ah_server -d adminhelper ' "$WORK/reg/a/calls.log" 2>/dev/null | head -n1 | cut -d: -f1)
{ [ $rc -eq 0 ] && grep -qF "$REOPEN" "$WORK/reg/a/register.sql" 2>/dev/null; } \
  && ok "restore.sh moves the install time of the register to now" \
  || bad "register not reopened: rc=$rc out=[$out] calls=[$(cat "$WORK/reg/a/calls.log" 2>/dev/null)]"
{ [ -n "$restored" ] && [ -n "$reopened" ] && [ "$restored" -lt "$reopened" ]; } \
  && ok "the register is reopened after the server DB is restored" \
  || bad "order: pg_restore at ${restored:-none}, reopen at ${reopened:-none}"
# R-1686: before pg_restore the server DB is emptied as its role, tables, sequences
# and types of public, so a database migrated forward keeps nothing the dump lacks.
{ [ -n "$cleared" ] && [ -n "$restored" ] && [ "$cleared" -lt "$restored" ] \
    && grep -q "DROP %s IF EXISTS public.%I CASCADE" "$WORK/reg/a/clear.sql" \
    && grep -q "DROP SEQUENCE IF EXISTS" "$WORK/reg/a/clear.sql" && grep -q "DROP TYPE IF EXISTS" "$WORK/reg/a/clear.sql" \
    && grep -q "WHEN 'a' THEN 'AGGREGATE' ELSE 'ROUTINE'" "$WORK/reg/a/clear.sql" \
    && grep -q "t.typtype IN ('e', 'd', 'r')" "$WORK/reg/a/clear.sql"; } \
  && ok "the server DB is emptied as ah_server before its pg_restore" \
  || bad "emptying: clear at ${cleared:-none}, pg_restore at ${restored:-none}"

out=$(reg_restore "$WORK/reg/b" "$WORK/reg/mon.tar.gz"); rc=$?
{ [ $rc -eq 0 ] && grep -q 'pg_restore' "$WORK/reg/b/calls.log" 2>/dev/null \
    && ! grep -q '^REOPEN ' "$WORK/reg/b/calls.log" \
    && grep -q '^CLEAR .*-U ah_monitor -d adminhelper_monitor ' "$WORK/reg/b/calls.log" \
    && ! grep -q '^CLEAR .*-d adminhelper ' "$WORK/reg/b/calls.log"; } \
  && ok "without the server DB the register is left alone" \
  || bad "monitor-only restore: rc=$rc calls=[$(cat "$WORK/reg/b/calls.log" 2>/dev/null)]"

# Emptying that fails stops the restore before any pg_restore (R-1765).
mkdir -p "$WORK/reg/c"
out=$(AH_STUB_CLEAR_FAIL=1 reg_restore "$WORK/reg/c" "$WORK/reg/full.tar.gz"); rc=$?
real_calls=$(grep -v -- '--entrypoint pg_restore ' "$WORK/reg/c/calls.log" 2>/dev/null)
{ [ $rc -ne 0 ] && grep -q 'konnte adminhelper nicht leeren' <<<"$out" \
    && grep -q '^CLEAR ' "$WORK/reg/c/calls.log" && ! grep -q 'pg_restore' <<<"$real_calls"; } \
  && ok "a failed emptying stops the restore before pg_restore" \
  || bad "failed emptying: rc=$rc calls=[$(cat "$WORK/reg/c/calls.log" 2>/dev/null)]"

# --- 8./9. pg-restore.sh does the same, for the server DB only ──────────────
mkdir -p "$WORK/pg/bin" "$WORK/pg/a" "$WORK/pg/b"
cat > "$WORK/pg/bin/pg_restore" <<'STUB'
#!/usr/bin/env bash
echo "pg_restore $*" >> "$STUB_DIR/calls.log"
STUB
cat > "$WORK/pg/bin/psql" <<'STUB'
#!/usr/bin/env bash
echo "psql $*" >> "$STUB_DIR/calls.log"
cat >> "$STUB_DIR/psql.in"
STUB
chmod +x "$WORK/pg/bin/pg_restore" "$WORK/pg/bin/psql"
printf 'dump\n' > "$WORK/pg/x.dump"
pg_restore_run() { STUB_DIR="$1" PATH="$WORK/pg/bin:$PATH" sh "$REPO_ROOT/scripts/pg-restore.sh" "$2" "$WORK/pg/x.dump" 2>&1; }

out=$(pg_restore_run "$WORK/pg/a" adminhelper); rc=$?
first=$(head -n1 "$WORK/pg/a/calls.log" 2>/dev/null)
{ [ $rc -eq 0 ] && grep -qF "$REOPEN" "$WORK/pg/a/psql.in" 2>/dev/null && [ "${first%% *}" = pg_restore ]; } \
  && ok "pg-restore.sh reopens the register after restoring the server DB" \
  || bad "pg-restore adminhelper: rc=$rc out=[$out] calls=[$(cat "$WORK/pg/a/calls.log" 2>/dev/null)]"

out=$(pg_restore_run "$WORK/pg/b" adminhelper_monitor); rc=$?
{ [ $rc -eq 0 ] && grep -q '^pg_restore' "$WORK/pg/b/calls.log" 2>/dev/null \
    && ! grep -q '^psql' "$WORK/pg/b/calls.log"; } \
  && ok "pg-restore.sh leaves the register alone for the monitoring DB" \
  || bad "pg-restore adminhelper_monitor: rc=$rc calls=[$(cat "$WORK/pg/b/calls.log" 2>/dev/null)]"

# --- 10./11. backup.sh: archive 0600 from the first byte, named once complete ──
# The docker stub plays a running stack: postgres is up, every service tars its
# data dir (non-empty output), pg_dump writes bytes; any other call fails. The tar
# wrapper runs the real tar for the archive write (czf <file> -C <dir> ., or czf - into
# a regular file on stdout), then logs the mode and the name the file had while tar
# wrote it; AH_TEST_TAR_FAIL=1
# makes that write fail (exit 2) after the bytes are on disk.
BACKUP="$REPO_ROOT/scripts/backup.sh"
mkdir -p "$WORK/bk/bin" "$WORK/bk/run" "$WORK/bk/a" "$WORK/bk/b"
printf 'services: {}\n' > "$WORK/bk/run/docker-compose.yml"
cat > "$WORK/bk/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  "compose exec -T postgres psql "*) [ "${AH_TEST_PSQL_FAIL:-}" != 1 ] || exit 1 ;;
esac
case "$*" in
  "compose ps --status running --quiet postgres") echo 0123456789ab ;;
  "compose exec -T postgres sh -c "*)             printf 'PGDMP-stub\n'; readlink "/proc/$$/fd/1" >> "$STUB_DIR/dump.log"
    [ -z "${AH_TEST_LOCK_PROBE:-}" ] || { flock -n "$AH_TEST_LOCK_PROBE" true && echo free || echo held; } >> "$STUB_DIR/lock.log" ;;
  "compose exec -T postgres psql -X -U adminhelper -d adminhelper -tAc "*)         echo 0042_server ;;
  "compose exec -T postgres psql -X -U adminhelper -d adminhelper_monitor -tAc "*) echo 0007_mon ;;
  "compose exec -T postgres psql -X -U adminhelper -d postgres -tAc "*)            echo 160004 ;;
  # A data dir tars to a real (empty) archive; AH_TEST_BAD_TAR=<service> gives that
  # service a stream that is not one, as a write cut short would.
  "compose exec -T "*" tar czf - -C "*" .")
    # AH_TEST_SWAP_STAGE=1: on the first part, someone who may write to the output dir
    # renames the staging and puts a link to a dir of their own under its name.
    if [ "${AH_TEST_SWAP_STAGE:-}" = 1 ] && [ ! -e "$STUB_DIR/swapped" ]; then
      : > "$STUB_DIR/swapped"
      for d in "$STUB_DIR"/out/.adminhelper-stage-*; do
        mv -- "$d" "$STUB_DIR/out/.moved" && ln -s "$STUB_DIR/evil" "$d"
      done
    fi
    if [ "${AH_TEST_BAD_TAR:-}" = "$4" ]; then printf 'tar-stub\n'
    else "$AH_TEST_REAL_TAR" czf - -T /dev/null; fi ;;
  *) echo "unexpected docker call: $*" >&2; exit 1 ;;
esac
STUB
AH_TEST_REAL_TAR=$(command -v tar); export AH_TEST_REAL_TAR
cat > "$WORK/bk/bin/tar" <<'STUB'
#!/usr/bin/env bash
if [ "$#" -eq 5 ] && [ "$1" = czf ] && [ "$3" = -C ] && [ "$5" = . ] \
    && { [ "$2" != - ] || [ -f "/proc/$$/fd/1" ] || [ -p "/proc/$$/fd/1" ]; }; then
  "$AH_TEST_REAL_TAR" "$@" || exit
  # An archive written to stdout (a file descriptor of backup.sh) is logged by the
  # file behind it, the name included.
  if [ "$2" = - ]; then
    printf '%s %s\n' "$(stat -L -c '%a' "/proc/$$/fd/1")" "$(readlink "/proc/$$/fd/1")" >> "$STUB_DIR/tar.log"
  else
    stat -c '%a %n' "$2" >> "$STUB_DIR/tar.log"
  fi
  [ "${AH_TEST_TAR_FAIL:-}" != 1 ] || exit 2
  exit 0
fi
exec "$AH_TEST_REAL_TAR" "$@"
STUB
chmod +x "$WORK/bk/bin/docker" "$WORK/bk/bin/tar"
# bk_run <stub dir> <output dir> [VAR=value…] — backup.sh from a compose dir, umask 022.
bk_run() {
  local stub="$1" out="$2"; shift 2
  ( cd "$WORK/bk/run" && umask 022 \
      && env "$@" STUB_DIR="$stub" PATH="$WORK/bk/bin:$PATH" bash "$BACKUP" --output "$out" </dev/null 2>&1 )
}

out=$(bk_run "$WORK/bk/a" "$WORK/bk/a/out"); rc=$?
logged=$(cat "$WORK/bk/a/tar.log" 2>/dev/null)
entries=$(ls -A "$WORK/bk/a/out" 2>/dev/null)
archive="$WORK/bk/a/out/$entries"
written_mode=${logged%% *}; written_name=$(basename "${logged#* }" 2>/dev/null)
case "$written_name" in adminhelper-backup-*.tar.gz) written_final=1 ;; *) written_final=0 ;; esac
case "$entries" in adminhelper-backup-*.tar.gz) one_archive=1 ;; *) one_archive=0 ;; esac
members=$(tar tzf "$archive" 2>/dev/null)
{ [ $rc -eq 0 ] && [ "$(wc -l <<<"$logged")" -eq 1 ] && [ "$written_mode" = 600 ] && [ "$written_final" = 0 ]; } \
  && ok "backup.sh writes the archive 0600 under a temp name" \
  || bad "archive while written: rc=$rc logged=[$logged] out=[$out]"
{ [ "$one_archive" = 1 ] && [ "$(stat -c '%a' "$archive")" = 600 ] \
    && [ "$(stat -c '%a' "$WORK/bk/a/out")" = 700 ] \
    && grep -qx './MANIFEST.txt' <<<"$members" && grep -qx './ca-pki.tar.gz' <<<"$members" \
    && grep -qx './adminhelper.dump' <<<"$members"; } \
  && ok "backup.sh leaves one complete 0600 archive in a new 0700 dir" \
  || bad "after the run: entries=[$entries] dir=$(stat -c '%a' "$WORK/bk/a/out" 2>/dev/null) archive=$(stat -c '%a' "$archive" 2>/dev/null) members=[$members]"

out=$(bk_run "$WORK/bk/b" "$WORK/bk/b/out" AH_TEST_TAR_FAIL=1); rc=$?
entries=$(ls -A "$WORK/bk/b/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ -s "$WORK/bk/b/tar.log" ] && [ -d "$WORK/bk/b/out" ] && [ -z "$entries" ]; } \
  && ok "a failed archive write leaves the output dir empty" \
  || bad "failed write: rc=$rc entries=[$entries] logged=[$(cat "$WORK/bk/b/tar.log" 2>/dev/null)] out=[$out]"

# --- 11b. backup.sh: staging beside the archive, parts read back, versions (R-2100/2097/2101)
# The dumps go to the staging (pg_dump's stdout, logged by the stub): under the output
# dir, nothing under TMPDIR, and the staging is gone after the run.
mkdir -p "$WORK/bk/st1/tmp" "$WORK/bk/st2" "$WORK/bk/st3" "$WORK/bk/st4" "$WORK/bk/st5"
out=$(bk_run "$WORK/bk/st1" "$WORK/bk/st1/out" TMPDIR="$WORK/bk/st1/tmp"); rc=$?
dumps=$(cat "$WORK/bk/st1/dump.log" 2>/dev/null)
out_real=$(cd "$WORK/bk/st1/out" 2>/dev/null && pwd -P)
outside=$(grep -cv "^$out_real/\.adminhelper-stage-" <<<"$dumps")
entries=$(ls -A "$WORK/bk/st1/out" 2>/dev/null)
{ [ $rc -eq 0 ] && [ -n "$dumps" ] && [ "$outside" -eq 0 ] && [ -z "$(ls -A "$WORK/bk/st1/tmp")" ] \
    && [ "$entries" = "$(cd "$WORK/bk/st1/out" && echo adminhelper-backup-*.tar.gz)" ]; } \
  && ok "backup.sh stages in the output dir, not in TMPDIR, and leaves only the archive" \
  || bad "staging: rc=$rc dumps=[$dumps] tmp=[$(ls -A "$WORK/bk/st1/tmp")] entries=[$entries] out=[$out]"

# A part archive that is not one (a write cut short) fails the backup, no archive stays.
out=$(bk_run "$WORK/bk/st2" "$WORK/bk/st2/out" AH_TEST_BAD_TAR=monitoring); rc=$?
entries=$(ls -A "$WORK/bk/st2/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ -z "$entries" ] && grep -q 'monitoring:/app/data.*cannot be read back' <<<"$out"; } \
  && ok "an unreadable part archive aborts the backup and leaves the output dir empty" \
  || bad "bad part: rc=$rc entries=[$entries] out=[$out]"

# The staging renamed during the run and its name made a link to another dir: no dump
# lands there, the archive still holds every part, the link is left alone.
mkdir -p "$WORK/bk/st5/evil"
out=$(bk_run "$WORK/bk/st5" "$WORK/bk/st5/out" AH_TEST_SWAP_STAGE=1); rc=$?
parts=$(tar tzf "$WORK/bk/st5/out/"adminhelper-backup-*.tar.gz 2>/dev/null)
{ [ $rc -eq 0 ] && [ -e "$WORK/bk/st5/swapped" ] && [ -z "$(ls -A "$WORK/bk/st5/evil")" ] \
    && grep -qx './adminhelper.dump' <<<"$parts" && grep -qx './MANIFEST.txt' <<<"$parts" \
    && [ -L "$(echo "$WORK/bk/st5/out/".adminhelper-stage-*)" ]; } \
  && ok "a staging swapped for a link takes no dump, the archive keeps every part" \
  || bad "stage swap: rc=$rc evil=[$(ls -A "$WORK/bk/st5/evil")] parts=[$parts] out=[$out]"

# bk_manifest <stub dir> — MANIFEST.txt of the archive in <stub dir>/out.
bk_manifest() { tar xzOf "$1/out/"adminhelper-backup-*.tar.gz ./MANIFEST.txt 2>/dev/null; }
printf 'SERVER_IMAGE=ghcr.io/example/server:0.48.3@sha256:abc\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/st3" "$WORK/bk/st3/out"); rc=$?
manifest=$(bk_manifest "$WORK/bk/st3")
{ [ $rc -eq 0 ] && grep -qx 'app_version: *0\.48\.3' <<<"$manifest" \
    && grep -qx 'alembic_server: *0042_server' <<<"$manifest" \
    && grep -qx 'alembic_monitor: *0007_mon' <<<"$manifest" && grep -qx 'pg_version: *160004' <<<"$manifest"; } \
  && ok "the manifest names the app version, both Alembic revisions and the PostgreSQL version" \
  || bad "manifest: rc=$rc manifest=[$manifest] out=[$out]"

printf 'SERVER_IMAGE=ghcr.io/example/server:main\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/st4" "$WORK/bk/st4/out" AH_TEST_PSQL_FAIL=1); rc=$?
manifest=$(bk_manifest "$WORK/bk/st4")
{ [ $rc -eq 0 ] && [ "$(grep -cE '^(app_version|alembic_server|alembic_monitor|pg_version): *unknown$' <<<"$manifest")" -eq 4 ]; } \
  && ok "a floating tag and an unanswered query give unknown, the backup still runs" \
  || bad "manifest unknown: rc=$rc manifest=[$manifest] out=[$out]"
# compose takes the last of two lines, restore.sh compares with it (R-2594)
printf 'SERVER_IMAGE=ghcr.io/example/server:%s\n' 0.49.0 0.48.3 > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/st4c" "$WORK/bk/st4c/out"); rc=$?
manifest=$(bk_manifest "$WORK/bk/st4c")
{ [ $rc -eq 0 ] && grep -qx 'app_version: *0\.48\.3' <<<"$manifest"; } \
  && ok "the manifest names the last SERVER_IMAGE line of the .env" || bad "manifest two lines: rc=$rc manifest=[$manifest]"
printf 'SERVER_IMAGE=ghcr.io/example/server:0.48.3-rc1\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/st4b" "$WORK/bk/st4b/out"); rc=$?
manifest=$(bk_manifest "$WORK/bk/st4b")
{ [ $rc -eq 0 ] && grep -qx 'app_version: *unknown' <<<"$manifest"; } \
  && ok "a tag that is no plain X.Y.Z gives app_version unknown" || bad "manifest rc tag: rc=$rc manifest=[$manifest]"
rm -f "$WORK/bk/run/.env"

# --- 12.-14. backup.sh: env.sanitized is .env without the passphrase lines ───
# The filter was a grep once, and grep takes a file for binary once it holds a NUL
# byte or a byte the caller's locale cannot decode, and leaves lines out (exit 0,
# "binary file matches" on stderr): env.sanitized lost the Latin-1 line, with a
# NUL byte every line, and `|| true` passed any grep error off as an empty file.
# The awk wrapper runs the real awk, except that AH_TEST_AWK_FAIL=1 makes the
# filter on CA_ROOT_PASSPHRASE fail with exit 2 and logs that it did. The
# expectation is written down apart, never read back from .env. The filter ends
# the last line with a newline, so the expectation has one after Z=last although
# .env has none.
AH_TEST_REAL_AWK=$(command -v awk); export AH_TEST_REAL_AWK
cat > "$WORK/bk/bin/awk" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  *CA_ROOT_PASSPHRASE*)
    if [ "${AH_TEST_AWK_FAIL:-}" = 1 ]; then echo "$*" >> "$STUB_DIR/awk.log"; exit 2; fi ;;
esac
exec "$AH_TEST_REAL_AWK" "$@"
STUB
chmod +x "$WORK/bk/bin/awk"
mkdir -p "$WORK/bk/c" "$WORK/bk/d" "$WORK/bk/e"
# bk_env <stub dir> — extracts env.sanitized from the archive in <stub dir>/out to
# <stub dir>/x and prints its path (a missing archive or member leaves no file).
bk_env() {
  mkdir -p "$1/x"
  tar xzf "$1/out/"adminhelper-backup-*.tar.gz -C "$1/x" ./env.sanitized >/dev/null 2>&1
  echo "$1/x/env.sanitized"
}

LOCALE_SKIP=""
if [ "$(LC_ALL=C.UTF-8 locale charmap 2>/dev/null)" != UTF-8 ]; then
  LOCALE_SKIP="tests 12 and 19 (non-ASCII bytes in .env under a UTF-8 locale) need the locale C.UTF-8, this system has none"
  echo "  SKIP $LOCALE_SKIP"
else
  printf 'SECRET_KEY=abc\nX=caf\xe9-latin1\nCA_ROOT_PASSPHRASE=pp\n  CA_ROOT_PASSPHRASE=pp2\nY=a\0b\nZ=last' > "$WORK/bk/run/.env"
  printf 'SECRET_KEY=abc\nX=caf\xe9-latin1\nY=a\0b\nZ=last\n' > "$WORK/bk/c/expected"
  out=$(bk_run "$WORK/bk/c" "$WORK/bk/c/out" LC_ALL=C.UTF-8); rc=$?
  sanitized=$(bk_env "$WORK/bk/c")
  { [ $rc -eq 0 ] && cmp -s "$WORK/bk/c/expected" "$sanitized"; } \
    && ok "env.sanitized is .env without the passphrase lines, byte for byte (Latin-1 and NUL line too)" \
    || bad "Latin-1/NUL .env: rc=$rc env.sanitized=[$(cat -v "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"
fi

printf 'SECRET_KEY=sk9secret\nCA_ROOT_PASSPHRASE=pp9secret\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/d" "$WORK/bk/d/out" AH_TEST_AWK_FAIL=1); rc=$?
entries=$(ls -A "$WORK/bk/d/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ -s "$WORK/bk/d/awk.log" ] && [ ! -e "$WORK/bk/d/tar.log" ] \
    && [ -d "$WORK/bk/d/out" ] && [ -z "$entries" ]; } \
  && ok "a failing .env filter aborts the backup and leaves the output dir empty" \
  || bad "failing filter: rc=$rc entries=[$entries] awk=[$(cat "$WORK/bk/d/awk.log" 2>/dev/null)] tar=[$(cat "$WORK/bk/d/tar.log" 2>/dev/null)] out=[$out]"
{ grep -q 'ERROR.*\.env' <<<"$out" && ! grep -qE 'sk9secret|pp9secret' <<<"$out"; } \
  && ok "the abort says why and names no value" || bad "abort message: [$out]"

printf 'CA_ROOT_PASSPHRASE=pp\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/e" "$WORK/bk/e/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/e")
{ [ $rc -eq 0 ] && [ -f "$sanitized" ] && [ ! -s "$sanitized" ]; } \
  && ok "a .env with nothing but the passphrase gives an empty env.sanitized" \
  || bad "passphrase-only .env: rc=$rc size=$(stat -c '%s' "$sanitized" 2>/dev/null) out=[$out]"

# --- 15. backup.sh: the passphrase in every key form compose reads ───────────
# Compose also takes `export KEY=…`, whitespace around the separator and ':' as
# the separator (diagnostics.sh reads the .env alike); CA_ROOT_PASSPHRASE_OLD is
# another key and stays.
mkdir -p "$WORK/bk/f"
printf 'A=1\nexport CA_ROOT_PASSPHRASE=pp1\nCA_ROOT_PASSPHRASE = pp2\nCA_ROOT_PASSPHRASE: pp3\n\texport\tCA_ROOT_PASSPHRASE\t:\tpp4\nCA_ROOT_PASSPHRASE_OLD=keep\nB=2\n' > "$WORK/bk/run/.env"
printf 'A=1\nCA_ROOT_PASSPHRASE_OLD=keep\nB=2\n' > "$WORK/bk/f/expected"
out=$(bk_run "$WORK/bk/f" "$WORK/bk/f/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f/expected" "$sanitized"; } \
  && ok "env.sanitized drops the passphrase in every key form compose reads" \
  || bad "passphrase key forms: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 15b. backup.sh: the passphrase behind another statement, commented over lines
# Compose reads the rest of a line behind a closing quote as the next statement, so
# the passphrase may stand there; the other statements of the line stay. A
# commented-out value over lines goes with all its commented lines, and so does
# one that opens on the line where the one before closes.
mkdir -p "$WORK/bk/f2"
printf 'A="x" CA_ROOT_PASSPHRASE=pp1\nA="x"CA_ROOT_PASSPHRASE="pp2" B=3\nB=\x27y\x27 CA_ROOT_PASSPHRASE="pp3a\npp3b" C=4\n#CA_ROOT_PASSPHRASE="pp4a\n#pp4b"\nE=5\nG="z" # CA_ROOT_PASSPHRASE="pp6a\n# pp6b"\nH=7\n#CA_ROOT_PASSPHRASE="pp7a\n#pp7b" CA_ROOT_PASSPHRASE="pp7c\n#pp7d"\nJ=8\n' > "$WORK/bk/run/.env"
printf 'A="x"\nA="x" B=3\nB=\x27y\x27\n C=4\nE=5\nG="z"\nH=7\nJ=8\n' > "$WORK/bk/f2/expected"
out=$(bk_run "$WORK/bk/f2" "$WORK/bk/f2/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f2")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f2/expected" "$sanitized"; } \
  && ok "env.sanitized drops the passphrase behind another statement and commented over lines" \
  || bad "passphrase statements: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 15c. backup.sh: the passphrase behind the quote of another key over lines ─
# Compose reads A's value on to the quote on the next line, then a second statement
# of the passphrase that runs over a line of its own: read line by line, the first
# statement took the rest of its line, and the line the second runs on to stayed.
# The quote that closes A stays (15d), else A would run on over F.
mkdir -p "$WORK/bk/f3"
printf 'A="x\nCA_ROOT_PASSPHRASE=pp8a" CA_ROOT_PASSPHRASE=\x27pp8b\npp8c\x27\nF=6\n' > "$WORK/bk/run/.env"
printf 'A="x\n"\nF=6\n' > "$WORK/bk/f3/expected"
out=$(bk_run "$WORK/bk/f3" "$WORK/bk/f3/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f3")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f3/expected" "$sanitized"; } \
  && ok "env.sanitized drops the passphrase behind the quote of another key over lines" \
  || bad "passphrase behind a quote over lines: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 15d. backup.sh: the closing quote of another key's value stays ─────────────
# Read alone behind the single quote, CA_ROOT_PASSPHRASE= runs to the end of the line
# and took A's closing quote with it: compose then read A on over B. Compose reads
# all of it as A's value; the statement goes up to the end of the line, the quote
# stays.
mkdir -p "$WORK/bk/f4"
printf 'A="x \x27CA_ROOT_PASSPHRASE=pp9" C=3\nB=1\n' > "$WORK/bk/run/.env"
printf 'A="x \x27"\nB=1\n' > "$WORK/bk/f4/expected"
out=$(bk_run "$WORK/bk/f4" "$WORK/bk/f4/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f4")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f4/expected" "$sanitized"; } \
  && ok "env.sanitized keeps the closing quote of another key's value" \
  || bad "closing quote of another value: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] expected=[$(cat -A "$WORK/bk/f4/expected" | tr '\n' ' ')] out=[$out]"

# --- 15e. backup.sh: nothing behind the kept quote ──────────────────────────────
# Read alone, the passphrase's value begins at the quote that closes A for compose:
# the quote stays, the bytes behind it are that value read alone and go.
mkdir -p "$WORK/bk/f5"
printf 'A="x\nCA_ROOT_PASSPHRASE="pp10\nB=1\n' > "$WORK/bk/run/.env"
out=$(bk_run "$WORK/bk/f5" "$WORK/bk/f5/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f5")
{ [ $rc -eq 0 ] && [ -f "$sanitized" ] && ! grep -q pp10 "$sanitized" && grep -qx 'A="x' "$sanitized"; } \
  && ok "env.sanitized keeps nothing behind the kept closing quote" \
  || bad "bytes behind the kept quote: rc=$rc env.sanitized=[$(sed 's/pp10/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"

# --- 15f. backup.sh: a commented line that closes another key's value stays ─────
# Compose reads A's value on to the quote at the end of the commented line; the
# statement read alone from its '#' goes, the quote stays, else A would run on over B.
mkdir -p "$WORK/bk/f6"
printf 'A="l1\n# CA_ROOT_PASSPHRASE=pp11"\nB=1\n' > "$WORK/bk/run/.env"
printf 'A="l1\n"\nB=1\n' > "$WORK/bk/f6/expected"
out=$(bk_run "$WORK/bk/f6" "$WORK/bk/f6/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f6")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f6/expected" "$sanitized"; } \
  && ok "env.sanitized keeps the closing quote on a commented line" \
  || bad "closing quote on a commented line: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 15g. backup.sh: the cut behind the kept quote takes a statement whole ───────
# Behind A's closing quote compose reads C, whose value runs over two lines: a cut
# that ended at the end of the line took C's opening quote and left 'w"' open, so
# compose read on over B. The cut takes C whole.
mkdir -p "$WORK/bk/f7"
printf 'A="x \x27CA_ROOT_PASSPHRASE=pp12" C="z\nw"\nB=1\n' > "$WORK/bk/run/.env"
printf 'A="x \x27"\nB=1\n' > "$WORK/bk/f7/expected"
out=$(bk_run "$WORK/bk/f7" "$WORK/bk/f7/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f7")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f7/expected" "$sanitized"; } \
  && ok "env.sanitized cuts a statement behind the kept quote whole" \
  || bad "statement behind the kept quote: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 15h. backup.sh: in a file compose refuses, the statement goes whole ──────────
# compose refuses the key with a space; read past it, B's value would close on the
# quote inside the passphrase, and the kept quote told a byte of it.
mkdir -p "$WORK/bk/f8"
printf 'bad key="\nB="\nCA_ROOT_PASSPHRASE=ab"cd13secret\n' > "$WORK/bk/run/.env"
printf 'bad key="\nB="\n' > "$WORK/bk/f8/expected"
out=$(bk_run "$WORK/bk/f8" "$WORK/bk/f8/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f8")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f8/expected" "$sanitized"; } \
  && ok "env.sanitized drops the passphrase statement whole in a file compose refuses" \
  || bad "refused file: rc=$rc env.sanitized=[$(sed 's/cd13secret/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"

# --- 15l. backup.sh: a key with a non-ASCII byte counts as one compose may refuse ─
# compose refuses a key that holds no letter or digit, a symbol (\342\202\254) or a
# byte outside UTF-8 (\377); awk under LC_ALL=C cannot tell those from a letter, so
# the passphrase statement goes whole as in 15h, no quote of it kept.
for kb in '\342\202\254' '\377'; do
  mkdir -p "$WORK/bk/f15l"; rm -rf "$WORK/bk/f15l/out" "$WORK/bk/f15l/x"
  printf "$kb"'="\nCA_ROOT_PASSPHRASE=ab"cd13secret\n' > "$WORK/bk/run/.env"
  printf "$kb"'="\n' > "$WORK/bk/f15l/expected"
  out=$(bk_run "$WORK/bk/f15l" "$WORK/bk/f15l/out"); rc=$?
  sanitized=$(bk_env "$WORK/bk/f15l")
  { [ $rc -eq 0 ] && cmp -s "$WORK/bk/f15l/expected" "$sanitized"; } \
    && ok "env.sanitized drops the passphrase statement whole behind a key with byte $kb" \
    || bad "non-ASCII key $kb: rc=$rc env.sanitized=[$(sed 's/cd13secret/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"
done

# --- 15i. backup.sh: an empty key is no refused file ─────────────────────────────
# compose passes over "=abc" and reads on; the quote that closes A stays, or the
# restored .env would hold an open quote compose refuses.
mkdir -p "$WORK/bk/f9"
printf '=abc\nA="x \x27CA_ROOT_PASSPHRASE=geheim"\nB=1\n' > "$WORK/bk/run/.env"
printf '=abc\nA="x \x27"\nB=1\n' > "$WORK/bk/f9/expected"
out=$(bk_run "$WORK/bk/f9" "$WORK/bk/f9/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f9")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f9/expected" "$sanitized"; } \
  && ok "env.sanitized keeps the closing quote behind a line with an empty key" \
  || bad "empty key: rc=$rc env.sanitized=[$(sed 's/geheim/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"

# --- 15j. backup.sh: an empty key's quoted value runs on over lines ────────────
# compose reads the value of the empty key to its closing quote on the next line and
# the passphrase statement behind it; cut at the line, a quote of it would stay.
mkdir -p "$WORK/bk/f10"
printf '="a\nB="\nCA_ROOT_PASSPHRASE=ab"cd13secret\n' > "$WORK/bk/run/.env"
printf '="a\nB="\n' > "$WORK/bk/f10/expected"
out=$(bk_run "$WORK/bk/f10" "$WORK/bk/f10/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f10")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f10/expected" "$sanitized"; } \
  && ok "env.sanitized reads an empty key's quoted value to its closing quote" \
  || bad "empty key, quoted: rc=$rc env.sanitized=[$(sed 's/cd13secret/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"

# --- 15k. backup.sh: the closing quote of an empty key's value stays ───────────
mkdir -p "$WORK/bk/f11"
printf '="x \x27CA_ROOT_PASSPHRASE=geheim"\nB=1\n' > "$WORK/bk/run/.env"
printf '="x \x27"\nB=1\n' > "$WORK/bk/f11/expected"
out=$(bk_run "$WORK/bk/f11" "$WORK/bk/f11/out"); rc=$?
sanitized=$(bk_env "$WORK/bk/f11")
{ [ $rc -eq 0 ] && cmp -s "$WORK/bk/f11/expected" "$sanitized"; } \
  && ok "env.sanitized keeps the closing quote of an empty key's value" \
  || bad "empty key, closing quote: rc=$rc env.sanitized=[$(sed 's/geheim/<VALUE>/g' "$sanitized" 2>/dev/null | cat -A | tr '\n' ' ')] out=[$out]"

# --- 16. backup.sh: the archive lands under its name as a file ───────────────
# Without -T, mv takes a directory under the archive name (or a symlink to one)
# for the target dir and puts the archive inside it, and backup.sh reports OK.
# The date stub gives backup.sh's timestamp a fixed value, so the name is known
# before the run; any other date call goes to the real date.
AH_TEST_REAL_DATE=$(command -v date); export AH_TEST_REAL_DATE
cat > "$WORK/bk/bin/date" <<'STUB'
#!/usr/bin/env bash
if [ "$#" -eq 1 ] && [ "$1" = '+%Y-%m-%d_%H-%M-%S' ]; then echo 2026-10-22_10-00-00; exit 0; fi
exec "$AH_TEST_REAL_DATE" "$@"
STUB
chmod +x "$WORK/bk/bin/date"
FIXED_NAME=adminhelper-backup-2026-10-22_10-00-00.tar.gz

mkdir -p "$WORK/bk/g/out/$FIXED_NAME"
out=$(bk_run "$WORK/bk/g" "$WORK/bk/g/out"); rc=$?
entries=$(ls -A "$WORK/bk/g/out" 2>/dev/null)
inside=$(ls -A "$WORK/bk/g/out/$FIXED_NAME" 2>/dev/null)
{ [ $rc -ne 0 ] && [ -d "$WORK/bk/g/out/$FIXED_NAME" ] && [ -z "$inside" ] && [ "$entries" = "$FIXED_NAME" ] \
    && grep -q "^\[backup\] ERROR: .*$FIXED_NAME" <<<"$out"; } \
  && ok "a directory under the archive name fails the backup, takes no archive and keeps no temp file" \
  || bad "directory in the way: rc=$rc entries=[$entries] inside=[$inside] out=[$out]"

mkdir -p "$WORK/bk/h/out" "$WORK/bk/h/elsewhere"
ln -s "$WORK/bk/h/elsewhere" "$WORK/bk/h/out/$FIXED_NAME"
out=$(bk_run "$WORK/bk/h" "$WORK/bk/h/out"); rc=$?
archive="$WORK/bk/h/out/$FIXED_NAME"
entries=$(ls -A "$WORK/bk/h/out" 2>/dev/null)
elsewhere=$(ls -A "$WORK/bk/h/elsewhere" 2>/dev/null)
members=$(tar tzf "$archive" 2>/dev/null)
{ [ $rc -eq 0 ] && [ -f "$archive" ] && [ ! -L "$archive" ] && [ "$(stat -c '%a' "$archive")" = 600 ] \
    && [ "$entries" = "$FIXED_NAME" ] && grep -qx './MANIFEST.txt' <<<"$members" && [ -z "$elsewhere" ]; } \
  && ok "a symlink under the archive name is replaced by the archive, its target stays empty" \
  || bad "symlink in the way: rc=$rc type=$(stat -c '%F %a' "$archive" 2>/dev/null) entries=[$entries] elsewhere=[$elsewhere] members=[$members] out=[$out]"

# --- 17. backup.sh: the archive's data is on disk before its name ────────────
# The rename can reach the disk before the data: after a power loss the name would
# point at an empty or truncated file. The sync wrapper logs each call as
# "<args>|<type> <size> of the last arg>[|<entries of that dir>]" and runs the
# real sync; AH_TEST_SYNC_FAIL=1 makes it fail instead. The date stub of 16
# still fixes the archive name.
AH_TEST_REAL_SYNC=$(command -v sync); export AH_TEST_REAL_SYNC
cat > "$WORK/bk/bin/sync" <<'STUB'
#!/usr/bin/env bash
last="${!#}"
if [ -n "${AH_TEST_SYNC_SWAP:-}" ] && [ -d "$last" ] && [ ! -L "$last" ]; then
  mv -- "$last" "$last.moved" && ln -s -- "$AH_TEST_SYNC_SWAP" "$last" || exit
fi
line="$*|$(stat -c '%F %s' -- "$last" 2>&1)"
[ ! -d "$last" ] || line="$line|$(ls -A -- "$last" | paste -sd ' ' -)"
printf '%s\n' "$line" >> "$STUB_DIR/sync.log"
[ "${AH_TEST_SYNC_FAIL:-}" != 1 ] || exit 1
exec "$AH_TEST_REAL_SYNC" "$@"
STUB
chmod +x "$WORK/bk/bin/sync"

mkdir -p "$WORK/bk/i"
out=$(bk_run "$WORK/bk/i" "$WORK/bk/i/out"); rc=$?
calls=$(cat "$WORK/bk/i/sync.log" 2>/dev/null)
IFS='|' read -r args1 type1 _ <<<"$(sed -n 1p <<<"$calls")"
IFS='|' read -r args2 type2 seen2 <<<"$(sed -n 2p <<<"$calls")"
entries=$(ls -A "$WORK/bk/i/out" 2>/dev/null)
case "$args1" in "-- ./.adminhelper-backup-"*) temp_synced=1 ;; *) temp_synced=0 ;; esac
{ [ $rc -eq 0 ] && [ -n "$calls" ] && [ "$(wc -l <<<"$calls")" -eq 2 ] \
    && [ "$temp_synced" = 1 ] && [ "${type1% *}" = 'regular file' ] && [ "${type1##* }" -gt 0 ] \
    && [ "$args2" = "-- $WORK/bk/i/out" ] && [ "${type2% *}" = directory ] && [ "$seen2" = "$FIXED_NAME" ] \
    && [ "$entries" = "$FIXED_NAME" ]; } \
  && ok "backup.sh syncs the full temp file before the rename, then the output dir with the archive alone" \
  || bad "sync calls: rc=$rc calls=[$calls] entries=[$entries] out=[$out]"

mkdir -p "$WORK/bk/j"
out=$(bk_run "$WORK/bk/j" "$WORK/bk/j/out" AH_TEST_SYNC_FAIL=1); rc=$?
entries=$(ls -A "$WORK/bk/j/out" 2>/dev/null)
calls=$(cat "$WORK/bk/j/sync.log" 2>/dev/null)
{ [ $rc -ne 0 ] && [ -n "$calls" ] && [ "$(wc -l <<<"$calls")" -eq 1 ] \
    && [ -d "$WORK/bk/j/out" ] && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a failing sync fails the backup and leaves the output dir empty" \
  || bad "failing sync: rc=$rc calls=[$calls] entries=[$entries] out=[$out]"

# --- 18. backup.sh --help: the comment header, no code ──────────────────────
out=$(bash "$BACKUP" --help 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -qF '# backup.sh — full AdminHelper backup' <<<"$out" \
    && [ "$(tail -n1 <<<"$out")" = '#   ./scripts/backup.sh [--with-victoria] [--output DIR] [--keep N] [--age RECIPIENT | --gpg FINGERPRINT]' ] \
    && ! grep -qv '^#' <<<"$out"; } \
  && ok "backup.sh --help prints the comment header up to the usage line" \
  || bad "--help: rc=$rc out=[$out]"

# --- 19. backup.sh: the passphrase commented out, behind BOM or Unicode space, over lines
# Compose reads a key behind a BOM or Unicode whitespace (NBSP, EM SPACE) and with
# NBSP before the separator, and a quoted value runs over lines until its closing
# quote; a commented-out line holds the value too. The expectations are written
# down apart; the .env bytes are escapes, so this file stays ASCII.
if [ -n "$LOCALE_SKIP" ]; then
  echo "  SKIP test 19 (needs the locale C.UTF-8)"
else
  mkdir -p "$WORK/bk/k" "$WORK/bk/l" "$WORK/bk/m"
  printf '\xef\xbb\xbfCA_ROOT_PASSPHRASE=bom1\nA=1\n#CA_ROOT_PASSPHRASE=old1\n  # export CA_ROOT_PASSPHRASE = old2\n\xc2\xa0CA_ROOT_PASSPHRASE=nbsp1\n\xe2\x80\x83CA_ROOT_PASSPHRASE=em1\nCA_ROOT_PASSPHRASE\xc2\xa0=sep1\nCA_ROOT_PASSPHRASE="ml1\nml2\nml3"\nB=2\nCA_ROOT_PASSPHRASE=\x27sq1\nsq2\x27\nCA_ROOT_PASSPHRASE="esc\\"q1\nesc2"\nCA_ROOT_PASSPHRASE_OLD=keep\n#CA_ROOT_PASSPHRASE_OLD=keep2\nY=caf\xc3\xa9\nZ=last' > "$WORK/bk/run/.env"
  printf 'A=1\nB=2\nCA_ROOT_PASSPHRASE_OLD=keep\n#CA_ROOT_PASSPHRASE_OLD=keep2\nY=caf\xc3\xa9\nZ=last\n' > "$WORK/bk/k/expected"
  out=$(bk_run "$WORK/bk/k" "$WORK/bk/k/out" LC_ALL=C.UTF-8); rc=$?
  sanitized=$(bk_env "$WORK/bk/k")
  { [ $rc -eq 0 ] && cmp -s "$WORK/bk/k/expected" "$sanitized"; } \
    && ok "env.sanitized drops the passphrase commented out, behind BOM or Unicode space, and over lines" \
    || bad "passphrase line forms: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

  printf 'A=1\nCA_ROOT_PASSPHRASE="open1\nrest1\nrest2\n' > "$WORK/bk/run/.env"
  printf 'A=1\n' > "$WORK/bk/l/expected"
  out=$(bk_run "$WORK/bk/l" "$WORK/bk/l/out" LC_ALL=C.UTF-8); rc=$?
  sanitized=$(bk_env "$WORK/bk/l")
  { [ $rc -eq 0 ] && cmp -s "$WORK/bk/l/expected" "$sanitized"; } \
    && ok "a passphrase value that never closes is dropped to the end of the file" \
    || bad "unclosed passphrase value: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"

  # Compose pairs backslashes in both quote kinds: after two of them the quote
  # closes the value (probe: A='a\\' gives a\\, the next line is a key again).
  printf 'CA_ROOT_PASSPHRASE=\x27ev1\\\\\x27\nC=3\nCA_ROOT_PASSPHRASE="ev2\\\\"\nD=4\n' > "$WORK/bk/run/.env"
  printf 'C=3\nD=4\n' > "$WORK/bk/m/expected"
  out=$(bk_run "$WORK/bk/m" "$WORK/bk/m/out" LC_ALL=C.UTF-8); rc=$?
  sanitized=$(bk_env "$WORK/bk/m")
  { [ $rc -eq 0 ] && cmp -s "$WORK/bk/m/expected" "$sanitized"; } \
    && ok "a quote after two backslashes closes the passphrase value, the next lines stay" \
    || bad "even backslashes: rc=$rc env.sanitized=[$(cat -A "$sanitized" 2>/dev/null | tr '\n' ' ')] out=[$out]"
fi

# --- 20. backup.sh: tar writes only into the temp file it created ────────────
# The mktemp stub plays a name that is something else once backup.sh opens it: with
# AH_TEST_MKTEMP_LINK set, the archive template gets a fresh name with a symlink to
# that target under it; with AH_TEST_MKTEMP_MODE the real temp file gets that mode (a
# mount without Unix mode shows its fixed one); with AH_TEST_MKTEMP_HARDLINK it gets a
# second hard link at that path. The archive's own dir (mktemp -d): with
# AH_TEST_MKTEMP_DIRSWAP set, the real dir is made, moved to that path, and a symlink to
# it is left under its name. Every other call goes to the real mktemp. Each run under
# timeout 30, so a FIFO that would block the write shows as 124.
AH_TEST_REAL_MKTEMP=$(command -v mktemp); export AH_TEST_REAL_MKTEMP
cat > "$WORK/bk/bin/mktemp" <<'STUB'
#!/usr/bin/env bash
# AH_TEST_MKTEMP_OUTSWAP: the output dir moves away before the first file in it, and a
# link to that path takes its name.
if [ -n "${AH_TEST_MKTEMP_OUTSWAP:-}" ] && [[ "${!#}" == */.adminhelper-stage-*.XXXXXX ]]; then
  out=${!#}; out=${out%/*}
  mv -- "$out" "$out.moved" && ln -s -- "$AH_TEST_MKTEMP_OUTSWAP" "$out" || exit
fi
# The staging (mktemp -d …/.adminhelper-stage-*): AH_TEST_MKTEMP_STAGESWAP moves it
# there and leaves a link under its name; AH_TEST_MKTEMP_STAGEMODE gives it that mode,
# as a mount without Unix mode shows its fixed one.
if [ "$#" -eq 2 ] && [ "$1" = -d ] && [[ "$2" == */.adminhelper-stage-*.XXXXXX ]] \
    && [ -n "${AH_TEST_MKTEMP_STAGESWAP:-}${AH_TEST_MKTEMP_STAGEMODE:-}" ]; then
  name=$("$AH_TEST_REAL_MKTEMP" -d "$2") || exit
  if [ -n "${AH_TEST_MKTEMP_STAGEMODE:-}" ]; then chmod "$AH_TEST_MKTEMP_STAGEMODE" "$name" || exit
  else mv -- "$name" "$AH_TEST_MKTEMP_STAGESWAP" && ln -s -- "$AH_TEST_MKTEMP_STAGESWAP" "$name" || exit; fi
  printf '%s\n' "$name"
  exit 0
fi
if [ "$#" -eq 2 ] && [ "$1" = -d ] && [ -n "${AH_TEST_MKTEMP_DIRSWAP:-}" ] \
    && [[ "$2" == */.adminhelper-backup-*.XXXXXX ]]; then
  name=$("$AH_TEST_REAL_MKTEMP" -d "$2") || exit
  mv -- "$name" "$AH_TEST_MKTEMP_DIRSWAP" && ln -s -- "$AH_TEST_MKTEMP_DIRSWAP" "$name" || exit
  printf '%s\n' "$name"
  exit 0
fi
if [ "$#" -eq 1 ] && [[ "$1" == */.adminhelper-backup-*.XXXXXX ]]; then
  if [ -n "${AH_TEST_MKTEMP_LINK:-}" ]; then
    name=$("$AH_TEST_REAL_MKTEMP" -u "$1") || exit
    ln -s "$AH_TEST_MKTEMP_LINK" "$name" || exit
    printf '%s\n' "$name"
    exit 0
  fi
  if [ -n "${AH_TEST_MKTEMP_DIRLINK:-}" ]; then
    exec "$AH_TEST_REAL_MKTEMP" "$AH_TEST_MKTEMP_DIRLINK/${1##*/}"
  fi
  if [ -n "${AH_TEST_MKTEMP_MODE:-}${AH_TEST_MKTEMP_HARDLINK:-}" ]; then
    name=$("$AH_TEST_REAL_MKTEMP" "$1") || exit
    [ -z "${AH_TEST_MKTEMP_MODE:-}" ] || chmod "$AH_TEST_MKTEMP_MODE" "$name" || exit
    [ -z "${AH_TEST_MKTEMP_HARDLINK:-}" ] || ln "$name" "$AH_TEST_MKTEMP_HARDLINK" || exit
    printf '%s\n' "$name"
    exit 0
  fi
fi
exec "$AH_TEST_REAL_MKTEMP" "$@"
STUB
chmod +x "$WORK/bk/bin/mktemp"
# bk_tmp_run <stub dir> [VAR=value…] — backup.sh as in bk_run, under timeout 30.
bk_tmp_run() {
  local stub="$1"; shift
  ( cd "$WORK/bk/run" && umask 022 \
      && env "$@" STUB_DIR="$stub" PATH="$WORK/bk/bin:$PATH" \
         timeout 30 bash "$BACKUP" --output "$stub/out" </dev/null 2>&1 )
}
# bk_link_run <stub dir> <link target> — the temp name a symlink to <link target>.
bk_link_run() { bk_tmp_run "$1" AH_TEST_MKTEMP_LINK="$2"; }

mkdir -p "$WORK/bk/n" "$WORK/bk/n/elsewhere"
: > "$WORK/bk/n/elsewhere/foreign"
out=$(bk_link_run "$WORK/bk/n" "$WORK/bk/n/elsewhere/foreign"); rc=$?
entries=$(ls -A "$WORK/bk/n/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -f "$WORK/bk/n/elsewhere/foreign" ] && [ ! -s "$WORK/bk/n/elsewhere/foreign" ] \
    && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a link to another file under the temp name fails the backup, the file stays empty" \
  || bad "link to another file: rc=$rc size=$(stat -c %s "$WORK/bk/n/elsewhere/foreign" 2>&1) entries=[$entries] out=[$out]"

mkdir -p "$WORK/bk/o" "$WORK/bk/o/elsewhere"
printf 'own data\n' > "$WORK/bk/o/elsewhere/own"
cp -p "$WORK/bk/o/elsewhere/own" "$WORK/bk/o/own.before"
out=$(bk_link_run "$WORK/bk/o" "$WORK/bk/o/elsewhere/own"); rc=$?
entries=$(ls -A "$WORK/bk/o/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && cmp -s "$WORK/bk/o/own.before" "$WORK/bk/o/elsewhere/own" \
    && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a link to an own file under the temp name fails the backup, the file stays as it was" \
  || bad "link to an own file: rc=$rc entries=[$entries] own=[$(cat "$WORK/bk/o/elsewhere/own" | head -c 64 | od -c | head -2)] out=[$out]"

mkdir -p "$WORK/bk/p" "$WORK/bk/p/elsewhere"
mkfifo "$WORK/bk/p/elsewhere/fifo"
out=$(bk_link_run "$WORK/bk/p" "$WORK/bk/p/elsewhere/fifo"); rc=$?
entries=$(ls -A "$WORK/bk/p/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -p "$WORK/bk/p/elsewhere/fifo" ] \
    && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a link to a FIFO under the temp name fails the backup without blocking" \
  || bad "link to a FIFO: rc=$rc entries=[$entries] out=[$out]"

# The checks on the open descriptor: a temp file that is not 0600 (as on a CIFS or vfat
# mount) or that has a second link passes the checks on the name but not those on the
# descriptor, and the backup stops with the hint to back up locally.
mkdir -p "$WORK/bk/r"
out=$(bk_tmp_run "$WORK/bk/r" AH_TEST_MKTEMP_MODE=644); rc=$?
entries=$(ls -A "$WORK/bk/r/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out" \
    && grep -q 'back up to a local directory' <<<"$out"; } \
  && ok "a temp file without mode 600 fails the backup with the hint to back up locally" \
  || bad "temp file 0644: rc=$rc entries=[$entries] out=[$out]"

mkdir -p "$WORK/bk/s" "$WORK/bk/s/elsewhere"
out=$(bk_tmp_run "$WORK/bk/s" AH_TEST_MKTEMP_HARDLINK="$WORK/bk/s/elsewhere/second"); rc=$?
entries=$(ls -A "$WORK/bk/s/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -z "$entries" ] && [ ! -s "$WORK/bk/s/elsewhere/second" ] \
    && grep -q 'back up to a local directory' <<<"$out"; } \
  && ok "a temp file with a second hard link fails the backup, the other name stays empty" \
  || bad "temp file with two links: rc=$rc entries=[$entries] second=$(stat -c %s "$WORK/bk/s/elsewhere/second" 2>&1) out=[$out]"

# A name swapped after the open: the stat wrapper, on the first check of fd 3, moves
# the temp file out of the output dir and leaves a symlink to it under the temp name.
# The descriptor still passes owner, mode, links and size; only the comparison of its
# inode with the name's own (no link followed) sees the swap.
AH_TEST_REAL_STAT=$(command -v stat); export AH_TEST_REAL_STAT
cat > "$WORK/bk/bin/stat" <<'STUB'
#!/usr/bin/env bash
if [ -n "${AH_TEST_STAT_SWAP:-}" ] && [ "$*" = "-L -c %u %a %h %s /dev/fd/3" ] && [ ! -e "$STUB_DIR/swapped" ]; then
  : > "$STUB_DIR/swapped"
  name=$(readlink "/proc/$PPID/fd/3") || exit
  mv -- "$name" "$AH_TEST_STAT_SWAP" && ln -s "$AH_TEST_STAT_SWAP" "$name" || exit
fi
# AH_TEST_STAT_LOCKSWAP: a link takes the lock file's name after the open.
if [ -n "${AH_TEST_STAT_LOCKSWAP:-}" ] && [ "$*" = "-L -c %d %i /dev/fd/6" ]; then
  rm -f .adminhelper-ops.lock && ln -s "$AH_TEST_STAT_LOCKSWAP" .adminhelper-ops.lock || exit
fi
exec "$AH_TEST_REAL_STAT" "$@"
STUB
chmod +x "$WORK/bk/bin/stat"
mkdir -p "$WORK/bk/t" "$WORK/bk/t/elsewhere"
out=$(bk_tmp_run "$WORK/bk/t" AH_TEST_STAT_SWAP="$WORK/bk/t/elsewhere/moved"); rc=$?
entries=$(ls -A "$WORK/bk/t/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -e "$WORK/bk/t/swapped" ] && [ -z "$entries" ] \
    && [ -f "$WORK/bk/t/elsewhere/moved" ] && [ ! -s "$WORK/bk/t/elsewhere/moved" ] \
    && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a temp name swapped for a link after the open fails the backup, nothing is written" \
  || bad "name swapped after the open: rc=$rc swapped=$([ -e "$WORK/bk/t/swapped" ] && echo y || echo n) entries=[$entries] moved=$(stat -c %s "$WORK/bk/t/elsewhere/moved" 2>&1) out=[$out]"

# A temp path through a linked dir part (the mktemp stub with AH_TEST_MKTEMP_DIRLINK
# prints the template's name under that link): the file there passes every check on
# the descriptor, so only the check that the temp file lies in the output dir stops it.
mkdir -p "$WORK/bk/u/out" "$WORK/bk/u/elsewhere"
ln -s "$WORK/bk/u/elsewhere" "$WORK/bk/u/out/.lnk"
out=$(bk_tmp_run "$WORK/bk/u" AH_TEST_MKTEMP_DIRLINK="$WORK/bk/u/out/.lnk"); rc=$?
entries=$(ls -A "$WORK/bk/u/out" 2>/dev/null)
others=$(find "$WORK/bk/u/elsewhere" -type f -size +0 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ "$entries" = .lnk ] && [ -z "$others" ] \
    && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a temp path through a linked dir fails the backup, nothing is written there" \
  || bad "temp path through a linked dir: rc=$rc entries=[$entries] others=[$others] out=[$out]"

# The name swapped for a link to a path that does not exist, between the check that it
# is no link and its open (a function named [ under BASH_ENV does the swap): the open
# must not create that path; the backup stops and writes nothing.
cat > "$WORK/bk/swap-env.sh" <<'EOF'
#!/usr/bin/env bash
# Sourced through BASH_ENV: right after the script's check that the temp name is no
# link, the name becomes a link to a path that does not exist yet (once).
[() {
  builtin [ "$@"; local rc=$?
  if [[ -n "${AH_TEST_SWAP_TO:-}" && $# -eq 4 && "$1" == '!' && "$2" == -L \
      && "$3" == */.adminhelper-* && ! -e "$AH_TEST_SWAP_MARK" ]]; then
    : > "$AH_TEST_SWAP_MARK"
    rm -f -- "$3" && ln -s -- "$AH_TEST_SWAP_TO" "$3"
  fi
  return $rc
}
EOF
mkdir -p "$WORK/bk/w" "$WORK/bk/w/elsewhere"
out=$(bk_tmp_run "$WORK/bk/w" BASH_ENV="$WORK/bk/swap-env.sh" AH_TEST_SWAP_TO="$WORK/bk/w/elsewhere/created" \
    AH_TEST_SWAP_MARK="$WORK/bk/w/swapped"); rc=$?
entries=$(ls -A "$WORK/bk/w/out" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -e "$WORK/bk/w/swapped" ] && [ ! -e "$WORK/bk/w/elsewhere/created" ] \
    && [ ! -L "$WORK/bk/w/elsewhere/created" ] && [ -z "$entries" ] && grep -q '^\[backup\] ERROR: ' <<<"$out"; } \
  && ok "a temp name swapped for a dangling link before the open creates nothing there" \
  || bad "swap before the open: rc=$rc swapped=$([ -e "$WORK/bk/w/swapped" ] && echo y || echo n) created=$([ -e "$WORK/bk/w/elsewhere/created" ] && echo y || echo n) entries=[$entries] out=[$out]"

# The archive's own dir under a name that is a link to a dir of ours and 0700 (the
# mktemp stub with AH_TEST_MKTEMP_DIRSWAP): owner and mode pass, only the comparison of
# the dir entered with the name's own inode stops it. Nothing is written there.
mkdir -p "$WORK/bk/x" "$WORK/bk/x/elsewhere"
out=$(bk_tmp_run "$WORK/bk/x" AH_TEST_MKTEMP_DIRSWAP="$WORK/bk/x/elsewhere/moved"); rc=$?
entries=$(ls -A "$WORK/bk/x/out" 2>/dev/null)
moved=$(ls -A "$WORK/bk/x/elsewhere/moved" 2>/dev/null)
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -d "$WORK/bk/x/elsewhere/moved" ] && [ -z "$moved" ] \
    && [ "$(stat -c '%a' "$WORK/bk/x/elsewhere/moved")" = 700 ] \
    && [ -L "$WORK/bk/x/out/$entries" ] && [ "$(wc -l <<<"$entries")" -eq 1 ] \
    && grep -q '^\[backup\] ERROR: .*not a directory of its own' <<<"$out"; } \
  && ok "a link under the name of the archive's own dir fails the backup, nothing is written there" \
  || bad "link as the archive's dir: rc=$rc entries=[$entries] moved=[$moved] out=[$out]"

# The staging swapped for a link to a dir of ours, 0700 and empty, before backup.sh
# opens it: only the comparison with the name's own inode stops it, no dump is taken.
# A staging that shows another mode (a mount without Unix mode) stops before any dump
# too, and its empty dir does not stay.
mkdir -p "$WORK/bk/sw/elsewhere" "$WORK/bk/sm"
out=$(bk_tmp_run "$WORK/bk/sw" AH_TEST_MKTEMP_STAGESWAP="$WORK/bk/sw/elsewhere/moved"); rc=$?
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ -z "$(ls -A "$WORK/bk/sw/elsewhere/moved" 2>/dev/null)" ] \
    && [ ! -s "$WORK/bk/sw/dump.log" ] && grep -q '^\[backup\] ERROR: .*not a directory of its own' <<<"$out"; } \
  && ok "a link put under the staging's name before the open fails the backup before any dump" \
  || bad "stage link: rc=$rc moved=[$(ls -A "$WORK/bk/sw/elsewhere/moved" 2>/dev/null)] out=[$out]"
out=$(bk_tmp_run "$WORK/bk/sm" AH_TEST_MKTEMP_STAGEMODE=755); rc=$?
{ [ $rc -ne 0 ] && [ $rc -ne 124 ] && [ ! -s "$WORK/bk/sm/dump.log" ] && [ -z "$(ls -A "$WORK/bk/sm/out" 2>/dev/null)" ] \
    && grep -q 'back up to a local directory' <<<"$out"; } \
  && ok "a staging of another mode fails the backup before any dump and leaves no dir" \
  || bad "stage mode: rc=$rc entries=[$(ls -A "$WORK/bk/sm/out" 2>/dev/null)] out=[$out]"

# The archive's own dir renamed and its name taken by a link to another dir, right after
# backup.sh entered it (a function named cd under BASH_ENV): from then on backup.sh works
# in the dir itself, not through its name, so the archive still lands in the output dir
# and nothing reaches the link's target. The target is 0500: a temp file made through
# the name would fail there instead of passing through it unseen.
cat > "$WORK/bk/cdswap-env.sh" <<'EOF'
#!/usr/bin/env bash
# Sourced through BASH_ENV: right after the script enters its own dir, that dir is
# renamed within the output dir and its name becomes a link to another dir (once).
cd() {
  builtin cd "$@" || return
  local name="${!#}"
  if [[ -n "${AH_TEST_CDSWAP_TO:-}" && "$name" == */.adminhelper-* && ! -e "$AH_TEST_CDSWAP_MARK" ]]; then
    : > "$AH_TEST_CDSWAP_MARK"
    mv -- "$name" "${name%/*}/renamed" && ln -s -- "$AH_TEST_CDSWAP_TO" "$name"
  fi
}
EOF
mkdir -p "$WORK/bk/y" "$WORK/bk/y/elsewhere"
chmod 500 "$WORK/bk/y/elsewhere"
out=$(bk_tmp_run "$WORK/bk/y" BASH_ENV="$WORK/bk/cdswap-env.sh" AH_TEST_CDSWAP_TO="$WORK/bk/y/elsewhere" \
    AH_TEST_CDSWAP_MARK="$WORK/bk/y/swapped"); rc=$?
chmod 700 "$WORK/bk/y/elsewhere"
elsewhere=$(ls -A "$WORK/bk/y/elsewhere" 2>/dev/null)
renamed=$(ls -A "$WORK/bk/y/out/renamed" 2>/dev/null)
members=$(tar tzf "$WORK/bk/y/out/$FIXED_NAME" 2>/dev/null)
{ [ $rc -eq 0 ] && [ -e "$WORK/bk/y/swapped" ] && [ -z "$elsewhere" ] && [ -z "$renamed" ] \
    && [ -f "$WORK/bk/y/out/$FIXED_NAME" ] && [ ! -L "$WORK/bk/y/out/$FIXED_NAME" ] \
    && [ "$(stat -c '%a' "$WORK/bk/y/out/$FIXED_NAME")" = 600 ] && grep -qx './MANIFEST.txt' <<<"$members"; } \
  && ok "the archive's own dir swapped for a link after it was entered: the archive still lands in the output dir" \
  || bad "dir swapped after the cd: rc=$rc swapped=$([ -e "$WORK/bk/y/swapped" ] && echo y || echo n) elsewhere=[$elsewhere] renamed=[$renamed] out_dir=[$(ls -A "$WORK/bk/y/out" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# A shared output dir with the setgid bit: the archive's own dir inherits it (2700),
# the backup still goes through and the archive takes the output dir's group.
mkdir -p "$WORK/bk/z/out" && chmod 2775 "$WORK/bk/z/out"
out=$(bk_tmp_run "$WORK/bk/z"); rc=$?
entries=$(ls -A "$WORK/bk/z/out" 2>/dev/null)
{ [ $rc -eq 0 ] && [ "$entries" = "$FIXED_NAME" ] \
    && [ "$(stat -c '%a %g' "$WORK/bk/z/out/$FIXED_NAME")" = "600 $(stat -c %g "$WORK/bk/z/out")" ]; } \
  && ok "a setgid output dir: the backup goes through, nothing else is left" \
  || bad "setgid output dir: rc=$rc entries=[$entries] out=[$out]"

# --- 21. backup.sh: the archive stays 0600 under a default ACL ──────────────
# A default ACL on the output dir replaces the umask for new files there; the mode
# must still come from mktemp. Without setfacl or ACL support the case says so
# loudly and checks the mode without the ACL.
mkdir -p "$WORK/bk/q/out"
acl_note=""
if ! command -v setfacl >/dev/null 2>&1; then
  acl_note="setfacl not installed"
elif ! acl_err=$(setfacl -d -m g::rwx,o::rwx "$WORK/bk/q/out" 2>&1); then
  acl_note="no ACL on $(df -T "$WORK/bk/q/out" | awk 'NR==2 {print $2}'): $acl_err"
fi
[ -z "$acl_note" ] || echo "  NOTE  21 ran WITHOUT a default ACL ($acl_note); only the mode is checked"
out=$(bk_run "$WORK/bk/q" "$WORK/bk/q/out"); rc=$?
entries=$(ls -A "$WORK/bk/q/out" 2>/dev/null)
archive="$WORK/bk/q/out/$entries"
{ [ $rc -eq 0 ] && [ "$entries" = "$FIXED_NAME" ] && [ "$(stat -c '%a' "$archive")" = 600 ] \
    && { [ -n "$acl_note" ] || getfacl -p "$WORK/bk/q/out" 2>/dev/null | grep -qx 'default:group::rwx'; }; } \
  && ok "the archive is 0600 in an output dir with a default ACL" \
  || bad "default ACL: rc=$rc entries=[$entries] mode=$(stat -c '%a' "$archive" 2>&1) acl_note=[$acl_note] out=[$out]"

# --- 22. backup.sh: --output with a trailing slash ───────────────────────────
mkdir -p "$WORK/bk/v"
out=$( ( cd "$WORK/bk/run" && umask 022 \
    && env STUB_DIR="$WORK/bk/v" PATH="$WORK/bk/bin:$PATH" bash "$BACKUP" --output "$WORK/bk/v/out/" </dev/null 2>&1 ) ); rc=$?
entries=$(ls -A "$WORK/bk/v/out" 2>/dev/null)
{ [ $rc -eq 0 ] && [ "$entries" = "$FIXED_NAME" ]; } \
  && ok "--output with a trailing slash writes the archive" \
  || bad "trailing slash: rc=$rc entries=[$entries] out=[$out]"

# --- 23./24. restore.sh needs the role passwords before it stops anything ────
mkdir -p "$WORK/roles/bin" "$WORK/roles/miss" "$WORK/roles/envonly" "$WORK/roles/run"
cat > "$WORK/roles/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  "compose up --help") printf '      --wait\n      --wait-timeout int\n' ;;  # Compose v2.17+
  *pg_restore*|*ON_ERROR_STOP*) cat >/dev/null ;;
  "compose config")                   echo 'name: drproj' ;;
  "compose config --images postgres") echo 'postgres:17-alpine@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' ;;
esac
echo "pw=[${PGPASSWORD-}] $*" >> "$STUB_DIR/calls.log"
exit 0
STUB
chmod +x "$WORK/roles/bin/docker"
grep -v '^MONITOR_DB_PASSWORD=' <<<"$ROLE_ENV" > "$WORK/roles/miss/.env"
out=$( cd "$WORK/roles/miss" && STUB_DIR="$WORK/roles/miss" PATH="$WORK/roles/bin:$PATH" \
    bash "$RESTORE" "$WORK/reg/full.tar.gz" --yes </dev/null 2>&1 ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'MONITOR_DB_PASSWORD' <<<"$out" && grep -q 'init-secrets.sh' <<<"$out" \
    && [ ! -e "$WORK/roles/miss/calls.log" ]; } \
  && ok "a role password missing in .env stops the restore before any docker call" \
  || bad "missing role password: rc=$rc out=[$out] calls=[$(cat "$WORK/roles/miss/calls.log" 2>/dev/null)]"

out=$( cd "$WORK/roles/envonly" && env $ROLE_ENV $PG_ENV STUB_DIR="$WORK/roles/envonly" PATH="$WORK/roles/bin:$PATH" \
    bash "$RESTORE" "$WORK/reg/full.tar.gz" --yes </dev/null 2>&1 ); rc=$?
[ $rc -eq 0 ] \
  && ok "the role passwords may come from the environment instead of .env" \
  || bad "environment only: rc=$rc out=[$out]"

# --- 25. db-init first, each DB as its role, no password in an argv ─────────
mkdir -p "$WORK/roles/both"
printf 'dump\n' > "$WORK/roles/both/adminhelper.dump"
printf 'dump\n' > "$WORK/roles/both/adminhelper_monitor.dump"
tar czf "$WORK/roles/both.tar.gz" -C "$WORK/roles/both" .
cp "$WORK/.env" "$WORK/roles/run/.env"
out=$( cd "$WORK/roles/run" && STUB_DIR="$WORK/roles/run" PATH="$WORK/roles/bin:$PATH" \
    bash "$RESTORE" "$WORK/roles/both.tar.gz" --yes </dev/null 2>&1 ); rc=$?
calls="$WORK/roles/run/calls.log"
init=$(grep -n 'run --rm -T db-init' "$calls" 2>/dev/null | head -n1 | cut -d: -f1)
first_restore=$(grep -n 'pg_restore' "$calls" 2>/dev/null | grep -v -- '--entrypoint pg_restore ' | head -n1 | cut -d: -f1)
{ [ $rc -eq 0 ] && [ -n "$init" ] && [ -n "$first_restore" ] && [ "$init" -lt "$first_restore" ]; } \
  && ok "db-init runs before the first pg_restore" \
  || bad "order: db-init at ${init:-none}, pg_restore at ${first_restore:-none}, rc=$rc out=[$out]"
{ grep -q '^pw=\[pw-server\] .*-e PGPASSWORD postgres pg_restore .*-U ah_server .*--no-privileges -d adminhelper$' "$calls" \
    && grep -q '^pw=\[pw-monitor\] .*-e PGPASSWORD postgres pg_restore .*-U ah_monitor .*--no-privileges -d adminhelper_monitor$' "$calls" \
    && grep -q '^pw=\[pw-server\] .*psql .*-U ah_server -d adminhelper .*ON_ERROR_STOP' "$calls"; } \
  && ok "each DB goes back as its role, the password through the environment" \
  || bad "roles: calls=[$(cat "$calls" 2>/dev/null)]"
# pg_isready probes without logging in; every call that logs in counts. Read into
# variables first: a negated grep -q at the end of a pipe takes the exit of the pipe.
db_calls=$(grep -E 'pg_restore|psql|createdb' "$calls" 2>/dev/null)
argvs=$(sed 's/^pw=\[[^]]*\] //' "$calls" 2>/dev/null)
{ [ -n "$db_calls" ] && ! grep -qE -- '-U adminhelper( |$)|createdb' <<<"$db_calls" \
    && [ -n "$argvs" ] && ! grep -qE 'pw-(server|scheduler|monitor|ca)' <<<"$argvs"; } \
  && ok "nothing as adminhelper, no role password in an argv" \
  || bad "superuser or password in argv: calls=[$(cat "$calls" 2>/dev/null)]"

# --- 26. restore.sh takes the project name and the helper image from compose ─
# (a) compose names ah-prod (COMPOSE_PROJECT_NAME in .env): every volume carries
# that prefix, every helper container the pinned postgres image without a network
mkdir -p "$WORK/proj/arch/srv" "$WORK/proj/a" "$WORK/proj/b" "$WORK/proj/c"
printf 'k\n' > "$WORK/proj/arch/srv/.secret_key"
tar czf "$WORK/proj/arch/server-data.tar.gz" -C "$WORK/proj/arch/srv" .
rm -r "$WORK/proj/arch/srv"
for v in ca-pki monitoring-data; do printf 'x\n' > "$WORK/proj/$v"; tar czf "$WORK/proj/arch/$v.tar.gz" -C "$WORK/proj" "$v"; done
printf 'dump\n' > "$WORK/proj/arch/adminhelper.dump"
tar czf "$WORK/proj/full.tar.gz" -C "$WORK/proj/arch" .
# proj_run <dir> [VAR=value…] — restore.sh in <dir> with its .env against the compose stub.
proj_run() {
  local dir="$1"; shift
  cp "$WORK/.env" "$dir/.env"
  out=$( cd "$dir" && env "$@" STUB_DIR="$dir" PATH="$WORK/cfg/bin:$PATH" \
      bash "$RESTORE" "$WORK/proj/full.tar.gz" --yes </dev/null 2>&1 ); rc=$?
  calls=$(cat "$dir/calls.log" 2>/dev/null)
}
proj_run "$WORK/proj/a" AH_TEST_PROJECT=ah-prod
# the read-only pg_restore -f /dev/null of the pre-check aside (case 31)
runs=$(grep '^run ' <<<"$calls" | grep -v -- '--entrypoint pg_restore ')
{ [ $rc -eq 0 ] && grep -qF -- '-v ah-prod_ca-pki:/dst ' <<<"$runs" && grep -qF -- '-v ah-prod_monitoring-data:/dst ' <<<"$runs" \
    && grep -qF '[restore] Ziel-Compose-Projekt: ah-prod' <<<"$out"; } \
  && ok "the volumes carry the project name compose names" \
  || bad "project name: rc=$rc out=[$out] calls=[$calls]"
n_runs=$(grep -c . <<<"$runs"); n_pinned=$(grep -cF -- "--network none --entrypoint sh " <<<"$runs")
n_img=$(grep -cF " postgres:17-alpine@sha256:$(printf 'a%.0s' $(seq 64)) -c " <<<"$runs")
{ [ "$n_runs" -eq 3 ] && [ "$n_pinned" -eq 3 ] && [ "$n_img" -eq 3 ] && ! grep -q alpine' ' <<<"$runs" \
    && grep -qF -- "-v $WORK/proj/a/data:/dst " <<<"$runs"; } \
  && ok "every helper container runs the pinned postgres image with sh and no network" \
  || bad "helper containers: runs=$n_runs pinned=$n_pinned img=$n_img [$runs]"
# (b) compose config fails: stop before anything changes, with compose's message
proj_run "$WORK/proj/b" AH_TEST_CONFIG_FAIL=1
{ [ $rc -ne 0 ] && grep -qF 'undefined volume zz-missing' <<<"$out" && grep -q 'nothing was changed' <<<"$out" \
    && ! grep -qE '^compose (down|up)|^run ' <<<"$calls"; } \
  && ok "a failing compose config stops the restore before anything changes" \
  || bad "compose config fails: rc=$rc out=[$out] calls=[$calls]"
# (c) compose names no postgres image: the same
proj_run "$WORK/proj/c" AH_TEST_NO_IMAGE=1
{ [ $rc -ne 0 ] && grep -q 'no postgres image' <<<"$out" && ! grep -qE '^compose (down|up)|^run ' <<<"$calls"; } \
  && ok "no postgres image stops the restore before anything changes" \
  || bad "no image: rc=$rc out=[$out] calls=[$calls]"

# --- 27. restore.sh and the .env of the backup on a host without a database ──
mkdir -p "$WORK/fresh/arch" "$WORK/fresh/noenv"
printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nDOMAIN=dr.example\n%s\n' "$ROLE_ENV" > "$WORK/fresh/arch/env.sanitized"
printf 'x\n' > "$WORK/fresh/ca-pki"; tar czf "$WORK/fresh/arch/ca-pki.tar.gz" -C "$WORK/fresh" ca-pki
printf 'dump\n' > "$WORK/fresh/arch/adminhelper.dump"
tar czf "$WORK/fresh/with.tar.gz" -C "$WORK/fresh/arch" .
cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/noenv/"
tar czf "$WORK/fresh/without.tar.gz" -C "$WORK/fresh/noenv" .
{ cat "$WORK/fresh/arch/env.sanitized"; echo 'CA_ROOT_PASSPHRASE='; } > "$WORK/fresh/expected.env"
# fresh_run <dir> <archive> [VAR=value…] — restore.sh in <dir> (its .env as it is) against the compose stub.
fresh_run() {
  local dir="$1" archive="$2"; shift 2
  out=$( cd "$dir" && env "$@" STUB_DIR="$dir" PATH="$WORK/cfg/bin:$PATH" \
      bash "$RESTORE" "$archive" --yes </dev/null 2>&1 ); rc=$?
  calls=$(cat "$dir/calls.log" 2>/dev/null)
}
untouched() {  # untouched <label>: no compose down/up, no docker run but the read-only pg_restore (case 31) and up --help
  local changed; changed=$(grep -E '^compose (down|up)|^run ' <<<"$calls" | grep -v -e '--entrypoint pg_restore ' -e '^compose up --help$')
  [ -z "$changed" ] && ok "$1: nothing changed" || bad "$1: calls=[$calls]"
}
# (a) no .env, no volume: the .env of the backup is there before postgres starts
mkdir -p "$WORK/fresh/a"
fresh_run "$WORK/fresh/a" "$WORK/fresh/with.tar.gz"
vols=$(grep -oE -- '-v [^ /]+:/dst' <<<"$calls" | cut -d' ' -f2)
{ [ $rc -eq 0 ] && cmp -s "$WORK/fresh/expected.env" "$WORK/fresh/a/env.at-pg-start" \
    && [ "$(stat -c '%a' "$WORK/fresh/a/.env")" = 600 ] && cmp -s "$WORK/fresh/expected.env" "$WORK/fresh/a/.env" \
    && [ ! -e "$WORK/fresh/a/.env.restored" ]; } \
  && ok "fresh host: the .env of the backup (plus CA_ROOT_PASSPHRASE=) is there before postgres starts, 0600" \
  || { echo "$out" | sed 's/^/    │ /'; bad "fresh host: rc=$rc files=[$(ls -A "$WORK/fresh/a" | tr '\n' ' ')]"; }
{ [ -n "$vols" ] && ! grep -qv '^ah-prod_' <<<"$vols"; } \
  && ok "fresh host: the volumes carry COMPOSE_PROJECT_NAME of the backup" || bad "fresh host volumes: [$vols]"
! grep -q zz9 <<<"$out" && ok "fresh host: no password in the output" || bad "fresh host: a password in the output"
# (b) no .env, no volume, no env.sanitized (the role passwords in the environment, so
# the check of the role passwords passes): stop before anything changes
mkdir -p "$WORK/fresh/b"
fresh_run "$WORK/fresh/b" "$WORK/fresh/without.tar.gz" $ROLE_ENV
{ [ $rc -ne 0 ] && grep -q 'no env.sanitized in the backup' <<<"$out" && [ ! -e "$WORK/fresh/b/.env" ]; } \
  && ok "no .env and no env.sanitized: the restore stops" || bad "no env.sanitized: rc=$rc out=[$out]"
untouched "no .env and no env.sanitized"
# (c) a .env, no volume: the .env stays, .env.restored names POSTGRES_PASSWORD
mkdir -p "$WORK/fresh/c"
printf 'POSTGRES_PASSWORD=zz9pg-new\n%s\n' "$ROLE_ENV" > "$WORK/fresh/c/.env"; cp "$WORK/fresh/c/.env" "$WORK/fresh/c.env.orig"
fresh_run "$WORK/fresh/c" "$WORK/fresh/with.tar.gz"
{ [ $rc -eq 0 ] && cmp -s "$WORK/fresh/c.env.orig" "$WORK/fresh/c/.env" \
    && cmp -s "$WORK/fresh/expected.env" "$WORK/fresh/c/.env.restored" && grep -q 'POSTGRES_PASSWORD' <<<"$out" \
    && ! grep -q zz9 <<<"$out"; } \
  && ok "a .env without a volume stays; .env.restored has the line, the output names POSTGRES_PASSWORD" \
  || { echo "$out" | sed 's/^/    │ /'; bad "existing .env: rc=$rc"; }
# (d) the volume exists, no .env, no POSTGRES_PASSWORD: stop before anything changes
mkdir -p "$WORK/fresh/d"
fresh_run "$WORK/fresh/d" "$WORK/fresh/with.tar.gz" AH_TEST_PGVOL=1 $ROLE_ENV
{ [ $rc -ne 0 ] && grep -q 'POSTGRES_PASSWORD is set neither' <<<"$out" && [ ! -e "$WORK/fresh/d/.env" ]; } \
  && ok "a volume without POSTGRES_PASSWORD stops the restore" || bad "volume without POSTGRES_PASSWORD: rc=$rc out=[$out]"
untouched "a volume without POSTGRES_PASSWORD"
# (e) as (d) with POSTGRES_PASSWORD in the environment (the form of backup_restore_test.sh)
mkdir -p "$WORK/fresh/e"
fresh_run "$WORK/fresh/e" "$WORK/fresh/with.tar.gz" AH_TEST_PGVOL=1 $ROLE_ENV POSTGRES_PASSWORD=pw-pg
{ [ $rc -eq 0 ] && grep -q '^compose up -d postgres' <<<"$calls" && [ ! -e "$WORK/fresh/e/.env" ]; } \
  && ok "a volume with POSTGRES_PASSWORD in the environment restores" || bad "volume with POSTGRES_PASSWORD: rc=$rc out=[$out]"
# (e2) only the postgres-data volume of PostgreSQL 17 (update.sh keeps it after the
# migration): an installation all the same, the .env of the backup does not count
mkdir -p "$WORK/fresh/e2"
fresh_run "$WORK/fresh/e2" "$WORK/fresh/with.tar.gz" AH_TEST_PGVOL=17 $ROLE_ENV
{ [ $rc -ne 0 ] && grep -q 'belongs to a project whose database volume exists' <<<"$out" && [ ! -e "$WORK/fresh/e2/.env" ]; } \
  && ok "the volume of PostgreSQL 17 alone keeps the .env of the backup out" || bad "volume of 17: rc=$rc out=[$out]"
untouched "the volume of PostgreSQL 17 alone"
# (f) as (b) with POSTGRES_PASSWORD in the environment (backup_restore_test.sh after
# down -v, its backup without env.sanitized): postgres can initialise, it restores
mkdir -p "$WORK/fresh/f"
fresh_run "$WORK/fresh/f" "$WORK/fresh/without.tar.gz" $ROLE_ENV POSTGRES_PASSWORD=pw-pg
{ [ $rc -eq 0 ] && grep -q '^compose up -d postgres' <<<"$calls" && [ ! -e "$WORK/fresh/f/.env" ]; } \
  && ok "no volume, no .env, POSTGRES_PASSWORD in the environment restores" || bad "no volume with POSTGRES_PASSWORD: rc=$rc out=[$out]"
# (f2) the .env of the backup cannot take its place (mv fails, as on a full disk): the
# restore stops, and its working copy with every secret of the backup is gone (R-2225)
mkdir -p "$WORK/fresh/f2" "$WORK/fresh/f2bin"
printf '#!/bin/sh\nexit 1\n' > "$WORK/fresh/f2bin/mv"; chmod +x "$WORK/fresh/f2bin/mv"
out=$( cd "$WORK/fresh/f2" && STUB_DIR="$WORK/fresh/f2" PATH="$WORK/fresh/f2bin:$WORK/cfg/bin:$PATH" \
    bash "$RESTORE" "$WORK/fresh/with.tar.gz" --yes </dev/null 2>&1 ); rc=$?
calls=$(cat "$WORK/fresh/f2/calls.log" 2>/dev/null)
left=0; for f in "$WORK/fresh/f2"/.env*; do [ -e "$f" ] && left=$((left + 1)); done
{ [ $rc -ne 0 ] && [ "$left" = 0 ]; } \
  && ok "the .env of the backup cannot be moved into place: the restore stops and leaves no .env file" \
  || bad "failed .env move: rc=$rc files=[$(ls -A "$WORK/fresh/f2" | tr '\n' ' ')]"
untouched "a failed .env move"
# (g) the .env of the backup lacks a role password: the message names the backup, not a file
mkdir -p "$WORK/fresh/g/arch"; grep -v '^CA_DB_PASSWORD=' "$WORK/fresh/arch/env.sanitized" > "$WORK/fresh/g/arch/env.sanitized"
cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/g/arch/"
tar czf "$WORK/fresh/g.tar.gz" -C "$WORK/fresh/g/arch" .
fresh_run "$WORK/fresh/g" "$WORK/fresh/g.tar.gz"
{ [ $rc -ne 0 ] && grep -q 'the .env of the backup lacks CA_DB_PASSWORD' <<<"$out" && ! grep -q 'env.new' <<<"$out" \
    && [ ! -e "$WORK/fresh/g/.env" ]; } \
  && ok "a backup .env without a role password: the message names the backup" || bad "backup without a role password: rc=$rc out=[$out]"
untouched "a backup .env without a role password"
# (g2) a backup from before ah_backup (R-1783): its .env gets a generated BACKUP_DB_PASSWORD,
# the rest as the backup has it; a .env here without it stops the restore
mkdir -p "$WORK/fresh/g2/arch"; grep -v '^BACKUP_DB_PASSWORD=' "$WORK/fresh/arch/env.sanitized" > "$WORK/fresh/g2/arch/env.sanitized"
cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/g2/arch/"
tar czf "$WORK/fresh/g2.tar.gz" -C "$WORK/fresh/g2/arch" .
fresh_run "$WORK/fresh/g2" "$WORK/fresh/g2.tar.gz"
{ [ $rc -eq 0 ] && cmp -s <(grep -v '^BACKUP_DB_PASSWORD=' "$WORK/fresh/expected.env") <(head -n -1 "$WORK/fresh/g2/.env") \
    && LC_ALL=C grep -qxE 'BACKUP_DB_PASSWORD=[0-9a-f]{64}' <(tail -n 1 "$WORK/fresh/g2/.env") \
    && cmp -s "$WORK/fresh/g2/.env" "$WORK/fresh/g2/env.at-pg-start" && ! grep -q 'BACKUP_DB_PASSWORD=' <<<"$out"; } \
  && ok "a backup .env without BACKUP_DB_PASSWORD: the fresh .env gets a generated one before postgres starts" \
  || bad "backup without BACKUP_DB_PASSWORD: rc=$rc out=[$out] env=[$(sed 's/=.*//' "$WORK/fresh/g2/.env" 2>/dev/null | tr '\n' ' ')]"
mkdir -p "$WORK/fresh/g3"; grep -v '^BACKUP_DB_PASSWORD=' "$WORK/fresh/c.env.orig" > "$WORK/fresh/g3/.env"
fresh_run "$WORK/fresh/g3" "$WORK/fresh/with.tar.gz"
{ [ $rc -ne 0 ] && grep -q '.env lacks BACKUP_DB_PASSWORD — run ./scripts/init-secrets.sh first' <<<"$out" \
    && ! grep -q '^BACKUP_DB_PASSWORD=' "$WORK/fresh/g3/.env"; } \
  && ok "a .env here without BACKUP_DB_PASSWORD: the restore stops and names init-secrets.sh" \
  || bad "a .env without BACKUP_DB_PASSWORD: rc=$rc out=[$out]"
untouched "a .env here without BACKUP_DB_PASSWORD"
# (h) the .env of the backup keeps the keys of the application only: COMPOSE_* and
# DOCKER_* go in every form compose reads (COMPOSE_PROJECT_NAME stays), and compose
# sees the cleaned file from its first call on; the images it starts stand in the output
mkdir -p "$WORK/fresh/h/arch"
{ printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nCOMPOSE_FILE=qq-other.yml\n'
  printf 'export DOCKER_HOST=tcp://198.51.100.7:2375\nCOMPOSE_PROFILES = qq-prof\ndocker_context: qq-ctx\n'
  printf 'DOCKER_CONFIG="qq-a\nqq-b"\nB="y" COMPOSE_PATH_SEPARATOR=qq-sep\nSERVER_IMAGE=registry.example/srv:9\n%s\n' "$ROLE_ENV"
} > "$WORK/fresh/h/arch/env.sanitized"
printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nB="y"\nSERVER_IMAGE=registry.example/srv:9\n%s\nCA_ROOT_PASSPHRASE=\n' \
  "$ROLE_ENV" > "$WORK/fresh/h/expected.env"
cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/h/arch/"
tar czf "$WORK/fresh/h.tar.gz" -C "$WORK/fresh/h/arch" .
mkdir -p "$WORK/fresh/h/run"
fresh_run "$WORK/fresh/h/run" "$WORK/fresh/h.tar.gz"
{ [ $rc -eq 0 ] && cmp -s "$WORK/fresh/h/expected.env" "$WORK/fresh/h/run/.env" \
    && cmp -s "$WORK/fresh/h/expected.env" "$WORK/fresh/h/run/env.at-pg-start" \
    && cmp -s "$WORK/fresh/h/expected.env" "$WORK/fresh/h/run/envfile.seen" && ! grep -q qq <<<"$out"; } \
  && ok "fresh host: the .env of the backup keeps the keys of the application only, for compose too" \
  || bad "application keys: rc=$rc .env=[$(cat -A "$WORK/fresh/h/run/.env" 2>/dev/null | tr '\n' ' ')] seen=[$(cat -A "$WORK/fresh/h/run/envfile.seen" 2>/dev/null | tr '\n' ' ')] out=[$out]"
img_at=$(grep -nF '[restore]   server: registry.example/srv:9' <<<"$out" | cut -d: -f1)
warn_at=$(grep -n 'DIES ÜBERSCHREIBT' <<<"$out" | cut -d: -f1)
{ [ -n "$img_at" ] && [ -n "$warn_at" ] && [ "$img_at" -lt "$warn_at" ]; } \
  && ok "fresh host: the images of the backup's .env stand before the question" \
  || bad "images before the question: img=$img_at warn=$warn_at out=[$out]"
# (i) without --yes and no answer (read ends at EOF): the images stand before
# "Fortfahren?", nothing changes
mkdir -p "$WORK/fresh/i"
out=$( cd "$WORK/fresh/i" && STUB_DIR="$WORK/fresh/i" PATH="$WORK/cfg/bin:$PATH" \
    bash "$RESTORE" "$WORK/fresh/h.tar.gz" </dev/null 2>&1 ); rc=$?
calls=$(cat "$WORK/fresh/i/calls.log" 2>/dev/null)
{ [ ! -e "$WORK/fresh/i/.env" ] && grep -q 'Fortfahren?' <<<"$out" \
    && grep -qF '[restore]   server: registry.example/srv:9' <<<"$out" \
    && [ "$(grep -nF 'registry.example/srv:9' <<<"$out" | cut -d: -f1)" -lt "$(grep -n 'Fortfahren?' <<<"$out" | cut -d: -f1)" ]; } \
  && ok "fresh host without --yes: the images stand before the question, no .env written" \
  || bad "images without --yes: rc=$rc out=[$out]"
untouched "fresh host without an answer"
# (j) an image of the backup's .env that is no plain image reference (control
# characters, a line break) stops the restore before the question; its bytes stay off
# the terminal
for v in j1 j2; do
  case $v in
    j1) img='ghcr.io/zz-evil:1\e[2K\r[restore]   ghcr.io/admincave/adminhelper/server:latest' ;;
    j2) img='ghcr.io/zz-evil:1\nghcr.io/admincave/adminhelper/server:latest' ;;
  esac
  mkdir -p "$WORK/fresh/$v/arch" "$WORK/fresh/$v/run"
  printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nSERVER_IMAGE=%s\n%s\n' "$img" "$ROLE_ENV" \
    > "$WORK/fresh/$v/arch/env.sanitized"
  cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/$v/arch/"
  tar czf "$WORK/fresh/$v.tar.gz" -C "$WORK/fresh/$v/arch" .
  fresh_run "$WORK/fresh/$v/run" "$WORK/fresh/$v.tar.gz"
  { [ $rc -ne 0 ] && grep -q 'image of service server' <<<"$out" && ! grep -q 'zz-evil' <<<"$out" \
      && ! grep -q 'DIES ÜBERSCHREIBT' <<<"$out" && [ ! -e "$WORK/fresh/$v/run/.env" ]; } \
    && ok "fresh host ($v): an image that is no plain reference stops the restore, unprinted" \
    || bad "image no plain reference ($v): rc=$rc out=[$(cat -v <<<"$out")]"
  untouched "fresh host ($v): image no plain reference"
done
# (k) compose cannot name the services: the restore stops, nothing changes
mkdir -p "$WORK/fresh/k"
fresh_run "$WORK/fresh/k" "$WORK/fresh/h.tar.gz" AH_TEST_SERVICES_FAIL=1
{ [ $rc -ne 0 ] && grep -q 'zz-services-failed' <<<"$out" && [ ! -e "$WORK/fresh/k/.env" ]; } \
  && ok "fresh host: compose config --services fails, the restore stops" \
  || bad "config --services fails: rc=$rc out=[$out]"
untouched "fresh host: config --services fails"
# (l) the MANIFEST of a backup reaches the terminal without control characters
mkdir -p "$WORK/fresh/l/arch" "$WORK/fresh/l/run"
cp "$WORK/fresh/h/arch/env.sanitized" "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/l/arch/"
printf 'zz-manifest\033[8m hidden\r\n' > "$WORK/fresh/l/arch/MANIFEST.txt"
tar czf "$WORK/fresh/l.tar.gz" -C "$WORK/fresh/l/arch" .
fresh_run "$WORK/fresh/l/run" "$WORK/fresh/l.tar.gz"
{ grep -q 'zz-manifest' <<<"$out" && ! LC_ALL=C grep -q $'[\001-\010\013-\037\177]' <<<"$out"; } \
  && ok "the MANIFEST of the backup reaches the terminal without control characters" \
  || bad "MANIFEST control characters: out=[$(cat -v <<<"$out")]"
# (m) a cut behind the kept closing quote of another value that ends inside a statement
# compose reads takes that statement to its end: no half of it stays for compose to refuse
mkdir -p "$WORK/fresh/m/arch" "$WORK/fresh/m/run"
printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nA="x '"'"'COMPOSE_X=1" C="z\nw"\n%s\n' "$ROLE_ENV" \
  > "$WORK/fresh/m/arch/env.sanitized"
printf 'POSTGRES_PASSWORD=zz9pg-old\nCOMPOSE_PROJECT_NAME=ah-prod\nA="x '"'"'"\n%s\nCA_ROOT_PASSPHRASE=\n' "$ROLE_ENV" \
  > "$WORK/fresh/m/expected.env"
cp "$WORK/fresh/arch/ca-pki.tar.gz" "$WORK/fresh/arch/adminhelper.dump" "$WORK/fresh/m/arch/"
tar czf "$WORK/fresh/m.tar.gz" -C "$WORK/fresh/m/arch" .
fresh_run "$WORK/fresh/m/run" "$WORK/fresh/m.tar.gz"
{ [ $rc -eq 0 ] && cmp -s "$WORK/fresh/m/expected.env" "$WORK/fresh/m/run/.env"; } \
  && ok "fresh host: the cut behind a kept quote takes the statement it ends in whole" \
  || bad "cut into a statement: rc=$rc .env=[$(cat -A "$WORK/fresh/m/run/.env" 2>/dev/null | tr '\n' ' ')] out=[$out]"

# --- 28. compose's message reaches the terminal without control characters ──
mkdir -p "$WORK/proj/d"
proj_run "$WORK/proj/d" AH_TEST_CONFIG_FAIL=2
{ [ $rc -ne 0 ] && grep -q 'zz-cfg' <<<"$out" && ! LC_ALL=C grep -q $'[\001-\010\013-\037\177]' <<<"$out"; } \
  && ok "a failing compose config: its message without control characters" \
  || bad "compose message control characters: rc=$rc out=[$(cat -v <<<"$out")]"

# --- 29. restore.sh reads a role password as compose does ───────────────────
# (a) the last statement counts, in every form compose reads: export, whitespace around
# the separator, ":", quotes, an unquoted value up to " #"
mkdir -p "$WORK/roles/forms"
printf '%s\n' 'SERVER_DB_PASSWORD=zz9-old' 'export SERVER_DB_PASSWORD = "pw-server"' \
  "SCHEDULER_DB_PASSWORD: 'pw-scheduler'" 'MONITOR_DB_PASSWORD=zz9-old' 'MONITOR_DB_PASSWORD=pw-monitor #note  ' \
  'CA_DB_PASSWORD=pw-ca' 'BACKUP_DB_PASSWORD=pw-backup' "$PG_ENV" > "$WORK/roles/forms/.env"
out=$( cd "$WORK/roles/forms" && STUB_DIR="$WORK/roles/forms" PATH="$WORK/roles/bin:$PATH" \
    bash "$RESTORE" "$WORK/roles/both.tar.gz" --yes </dev/null 2>&1 ); rc=$?
calls="$WORK/roles/forms/calls.log"
{ [ $rc -eq 0 ] && grep -q '^pw=\[pw-server\] .*pg_restore .*-U ah_server ' "$calls" \
    && grep -q '^pw=\[pw-monitor\] .*pg_restore .*-U ah_monitor ' "$calls" && ! grep -q zz9 "$calls"; } \
  && ok "a role password: the last statement, in every form compose reads" \
  || bad "role password forms: rc=$rc out=[$out] calls=[$(cat "$calls" 2>/dev/null)]"
# (b) a value compose would expand or refuses: the restore stops before any docker
# call, names the key, never the value
for v in dollar odd open break backslash; do
  mkdir -p "$WORK/roles/$v"
  grep -v '^SERVER_DB_PASSWORD=' "$WORK/.env" > "$WORK/roles/$v/.env"
  case $v in
    dollar)    printf '%s\n' 'SERVER_DB_PASSWORD="zz9$HOME"' ;;
    odd)       printf '%s\n' 'SERVER_DB_PASSWORD=zz9$$$HOME' ;;
    open)      printf '%s\n' 'SERVER_DB_PASSWORD="zz9-open' ;;
    break)     printf '%s\n' 'SERVER_DB_PASSWORD="zz9-a' 'zz9-b"' ;;
    backslash) printf '%s\n' 'SERVER_DB_PASSWORD="zz9\\x"' ;;
  esac >> "$WORK/roles/$v/.env"
  out=$( cd "$WORK/roles/$v" && STUB_DIR="$WORK/roles/$v" PATH="$WORK/roles/bin:$PATH" \
      bash "$RESTORE" "$WORK/roles/both.tar.gz" --yes </dev/null 2>&1 ); rc=$?
  { [ $rc -eq 1 ] && grep -q 'SERVER_DB_PASSWORD in .env is no plain value' <<<"$out" && ! grep -q zz9 <<<"$out" \
      && [ ! -e "$WORK/roles/$v/calls.log" ]; } \
    && ok "a role password restore cannot read as compose does ($v): stop before any docker call" \
    || bad "role password ($v): rc=$rc out=[$out] calls=[$(cat "$WORK/roles/$v/calls.log" 2>/dev/null)]"
done
grep -q 'Write a literal \$ as \$\$, or set SERVER_DB_PASSWORD in the environment instead' <<<"$out" \
  && ok "a role password restore cannot read: the message names the way out" || bad "no way out named: $out"
# (c) the scheduler's password is read like the others: a value compose would expand
# stops the restore with its key
mkdir -p "$WORK/roles/sched"
{ grep -v '^SCHEDULER_DB_PASSWORD=' "$WORK/.env"; printf '%s\n' 'SCHEDULER_DB_PASSWORD=zz9$HOME'; } > "$WORK/roles/sched/.env"
out=$( cd "$WORK/roles/sched" && STUB_DIR="$WORK/roles/sched" PATH="$WORK/roles/bin:$PATH" \
    bash "$RESTORE" "$WORK/roles/both.tar.gz" --yes </dev/null 2>&1 ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'SCHEDULER_DB_PASSWORD in .env is no plain value' <<<"$out" && ! grep -q zz9 <<<"$out" \
    && [ ! -e "$WORK/roles/sched/calls.log" ]; } \
  && ok "the scheduler's password is read as compose does: a \$ in it stops the restore" \
  || bad "scheduler password: rc=$rc out=[$out]"
# (d) "$$" outside single quotes is one "$", as compose reads it; inside single quotes
# every "$" stays as it is
for v in dd sq; do
  mkdir -p "$WORK/roles/$v"
  grep -v '^SERVER_DB_PASSWORD=\|^MONITOR_DB_PASSWORD=' "$WORK/.env" > "$WORK/roles/$v/.env"
  case $v in
    dd) printf '%s\n' 'SERVER_DB_PASSWORD=pw$$srv$$' 'MONITOR_DB_PASSWORD="pw$$$$mon"'
        want_s='pw$srv$' want_m='pw$$mon' ;;
    sq) printf '%s\n' "SERVER_DB_PASSWORD='pw\$srv'" "MONITOR_DB_PASSWORD='pw\$\$mon'"
        want_s='pw$srv' want_m='pw$$mon' ;;
  esac >> "$WORK/roles/$v/.env"
  out=$( cd "$WORK/roles/$v" && STUB_DIR="$WORK/roles/$v" PATH="$WORK/roles/bin:$PATH" \
      bash "$RESTORE" "$WORK/roles/both.tar.gz" --yes </dev/null 2>&1 ); rc=$?
  calls="$WORK/roles/$v/calls.log"
  { [ $rc -eq 0 ] && grep -qF "pw=[$want_s] " "$calls" && grep -F "pw=[$want_s] " "$calls" | grep -q 'pg_restore .*-U ah_server ' \
      && grep -F "pw=[$want_m] " "$calls" | grep -q 'pg_restore .*-U ah_monitor '; } \
    && ok "a role password with \$ ($v): read as compose reads it" \
    || bad "role password \$ ($v): rc=$rc out=[$out] calls=[$(cat "$calls" 2>/dev/null)]"
done

# --- 30. restore.sh checks where the archive comes from (R-1786) ─────────────
# The archive must belong to the caller, SUDO_UID or root, be writable by nobody else
# and sit in a folder others cannot write to (sticky bit aside); --allow-foreign skips
# that. A stat wrapper plays a foreign owner: for the path in AH_TEST_STAT_PATH it
# reports AH_TEST_STAT_UID as the owner, the mode stays the real one.
mkdir -p "$WORK/prov/bin" "$WORK/prov/own" "$WORK/prov/open" "$WORK/prov/sticky" "$WORK/prov/yes"
REAL_STAT=$(command -v stat)
cat > "$WORK/prov/bin/stat" <<STATEOF
#!/usr/bin/env bash
out=\$("$REAL_STAT" "\$@") || exit
if [ -n "\${AH_TEST_STAT_PATH:-}" ] && [ "\${!#}" = "\$AH_TEST_STAT_PATH" ]; then
    echo "\$AH_TEST_STAT_UID \${out#* }"
else
    printf '%s\n' "\$out"
fi
STATEOF
chmod +x "$WORK/prov/bin/stat"
for d in own open sticky; do cp "$WORK/good.tar.gz" "$WORK/prov/$d/b.tar.gz"; done
chmod 0777 "$WORK/prov/open"; chmod 1777 "$WORK/prov/sticky"
# prov_run [VAR=value…] -- <restore.sh args…>
prov_run() {
    local envs=()
    while [ "$1" != -- ]; do envs+=("$1"); shift; done; shift
    ( cd "$WORK" && env ${envs[@]+"${envs[@]}"} PATH="$WORK/prov/bin:$WORK/cfg/bin:$PATH" \
        bash "$RESTORE" "$@" </dev/null 2>&1 )
}
reached() { grep -q 'Fortfahren' <<<"$1" && ! grep -q 'abgebrochen' <<<"$1"; }
refused() { [ "$1" -ne 0 ] && grep -q "$2" <<<"$3" && grep -q -- '--allow-foreign' <<<"$3" && ! grep -q 'Fortfahren' <<<"$3"; }

out=$(prov_run -- "$WORK/prov/own/b.tar.gz"); rc=$?
reached "$out" && ok "provenance: own archive in an own folder passes" || bad "own archive: rc=$rc out=[$out]"
out=$(prov_run -- "$WORK/prov/open/b.tar.gz"); rc=$?
refused $rc 'Ordner .* fuer andere beschreibbar (Modus 777)' "$out" \
  && ok "provenance: a folder others can write to is refused" || bad "open folder: rc=$rc out=[$out]"
chmod 0775 "$WORK/prov/open"
out=$(prov_run -- "$WORK/prov/open/b.tar.gz"); rc=$?
refused $rc 'Ordner .* fuer andere beschreibbar (Modus 775)' "$out" \
  && ok "provenance: a folder its group can write to is refused" || bad "group folder: rc=$rc out=[$out]"
chmod 0777 "$WORK/prov/open"
ln -s "$WORK/prov/open/b.tar.gz" "$WORK/prov/own/link.tar.gz"
out=$(prov_run -- "$WORK/prov/own/link.tar.gz"); rc=$?
refused $rc 'Ordner .*/prov/open ist fuer andere beschreibbar' "$out" \
  && ok "provenance: a link judges the folder of its target" || bad "link: rc=$rc out=[$out]"
rm -- "$WORK/prov/own/link.tar.gz"
out=$(prov_run -- --allow-foreign "$WORK/prov/open/b.tar.gz"); rc=$?
reached "$out" && ok "provenance: --allow-foreign (first) takes it anyway" || bad "--allow-foreign: rc=$rc out=[$out]"
out=$(prov_run -- "$WORK/prov/sticky/b.tar.gz"); rc=$?
reached "$out" && ok "provenance: a sticky folder like /tmp passes" || bad "sticky folder: rc=$rc out=[$out]"
for m in 664 646; do
    chmod "$m" "$WORK/prov/own/b.tar.gz"
    out=$(prov_run -- "$WORK/prov/own/b.tar.gz"); rc=$?
    refused $rc "Backup ist fuer andere beschreibbar (Modus $m)" "$out" \
      && ok "provenance: an archive in mode $m is refused" || bad "mode $m: rc=$rc out=[$out]"
done
chmod 0644 "$WORK/prov/own/b.tar.gz"
fd=AH_TEST_STAT_PATH=/dev/fd/3
out=$(prov_run "$fd" AH_TEST_STAT_UID=4242 -- "$WORK/prov/own/b.tar.gz"); rc=$?
refused $rc 'Backup gehoert uid 4242' "$out" \
  && ok "provenance: an archive of another user is refused" || bad "foreign owner: rc=$rc out=[$out]"
out=$(prov_run "$fd" AH_TEST_STAT_UID=4242 SUDO_UID=4242 -- "$WORK/prov/own/b.tar.gz"); rc=$?
reached "$out" && ok "provenance: the archive of the sudo caller passes" || bad "SUDO_UID owner: rc=$rc out=[$out]"
out=$(prov_run "$fd" AH_TEST_STAT_UID=0 -- "$WORK/prov/own/b.tar.gz"); rc=$?
reached "$out" && ok "provenance: an archive of root passes" || bad "root owner: rc=$rc out=[$out]"
out=$(prov_run AH_TEST_STAT_PATH="$WORK/prov/own" AH_TEST_STAT_UID=4242 -- "$WORK/prov/own/b.tar.gz"); rc=$?
refused $rc "Ordner $WORK/prov/own gehoert uid 4242" "$out" \
  && ok "provenance: a folder of another user is refused" || bad "foreign folder: rc=$rc out=[$out]"
out=$(prov_run AH_TEST_STAT_PATH="$WORK/prov/own" AH_TEST_STAT_UID=4242 -- "$WORK/prov/own/b.tar.gz" --allow-foreign); rc=$?
reached "$out" && ok "provenance: --allow-foreign (last) takes a foreign folder" || bad "foreign folder allowed: rc=$rc out=[$out]"
# The content check still runs under --allow-foreign.
cp "$WORK/sym.tar.gz" "$WORK/prov/open/s.tar.gz"
out=$(prov_run -- --allow-foreign "$WORK/prov/open/s.tar.gz"); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Sym-/Hardlink' <<<"$out"; } \
  && ok "provenance: --allow-foreign keeps the content check" || bad "content check under --allow-foreign: rc=$rc out=[$out]"
for args in "--force $WORK/prov/own/b.tar.gz" "$WORK/prov/own/b.tar.gz $WORK/good.tar.gz" "--yes"; do
    # shellcheck disable=SC2086 # the words are the arguments
    out=$(prov_run -- $args); rc=$?
    { [ $rc -ne 0 ] && grep -q '^Usage: restore.sh \[--yes\] \[--allow-foreign\]' <<<"$out"; } \
      && ok "provenance: '$args' prints the usage" || bad "usage for '$args': rc=$rc out=[$out]"
done
# --yes in front of the archive answers the question as it does behind it (case 5).
cp "$WORK/dr.tar.gz" "$WORK/prov/yes/dr.tar.gz"
out=$( cd "$WORK" && STUB_DIR="$WORK/prov/yes" PATH="$WORK/bin:$PATH" bash "$RESTORE" --yes "$WORK/prov/yes/dr.tar.gz" </dev/null 2>&1 ); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'Fortfahren' <<<"$out"; } \
  && ok "provenance: --yes in front of the archive" || bad "--yes first: rc=$rc out=[$out]"

# --- 31. restore.sh reads every part before the question, stages beside the install (R-2097/2100/2220)
mkdir -p "$WORK/pre/arch" "$WORK/pre/cut" "$WORK/pre/plant" "$WORK/pre/data"
printf '%s\n' "$ROLE_ENV" > "$WORK/pre/arch/env.sanitized"
printf 'x\n' > "$WORK/pre/ca-pki"; tar czf "$WORK/pre/arch/ca-pki.tar.gz" -C "$WORK/pre" ca-pki
printf 'dump\n' > "$WORK/pre/arch/adminhelper.dump"
tar czf "$WORK/pre/ok.tar.gz" -C "$WORK/pre/arch" .
# a part cut short: gzip finds the end missing
cp "$WORK/pre/arch/env.sanitized" "$WORK/pre/arch/adminhelper.dump" "$WORK/pre/cut/"
head -c 40 "$WORK/pre/arch/ca-pki.tar.gz" > "$WORK/pre/cut/ca-pki.tar.gz"
tar czf "$WORK/pre/cut.tar.gz" -C "$WORK/pre/cut" .
# server-data with a link member: refused before the question now, not after compose down
ln -sf /etc/passwd "$WORK/pre/data/lnk"
cp "$WORK/pre/arch/env.sanitized" "$WORK/pre/arch/adminhelper.dump" "$WORK/pre/plant/"
tar czf "$WORK/pre/plant/server-data.tar.gz" -C "$WORK/pre/data" lnk
tar czf "$WORK/pre/datalink.tar.gz" -C "$WORK/pre/plant" .
rm "$WORK/pre/plant/server-data.tar.gz" "$WORK/pre/plant/env.sanitized"
# a member env.new without env.sanitized: no .env may come of it
printf 'ZZPLANTED=1\n' > "$WORK/pre/plant/env.new"
tar czf "$WORK/pre/plant.tar.gz" -C "$WORK/pre/plant" .
# pre_run <name> <archive> [VAR=value…] — restore.sh --yes in $WORK/pre/<name> with the .env of the host.
pre_run() {
  local d="$WORK/pre/$1"; mkdir -p "$d"; rm -f "$d/calls.log"; cp "$WORK/.env" "$d/.env"
  fresh_run "$d" "$2" AH_TEST_PGVOL=1 "${@:3}"
}
# asked: the run got as far as the question. --yes skips the question itself, the line
# in front of it still comes.
asked() { grep -q 'DIES ÜBERSCHREIBT' <<<"$out"; }
pre_run c0 "$WORK/pre/ok.tar.gz"
{ [ $rc -eq 0 ] && asked; } && ok "pre-check: a whole backup gets to the question" || bad "whole backup: rc=$rc out=[$out]"
pre_run c1 "$WORK/pre/cut.tar.gz"
{ [ $rc -ne 0 ] && grep -q 'ca-pki.tar.gz in the backup is damaged' <<<"$out" && ! asked; } \
  && ok "pre-check: a part cut short stops before the question" || bad "cut part: rc=$rc out=[$out]"
untouched "pre-check: cut part"
pre_run c2 "$WORK/pre/ok.tar.gz" AH_TEST_DUMP_BAD=1
{ [ $rc -ne 0 ] && grep -q 'adminhelper.dump in the backup is damaged' <<<"$out" \
    && grep -q -- '^run --rm --network none --entrypoint pg_restore .*:/src:ro .* -f /dev/null /src/adminhelper.dump' <<<"$calls"; } \
  && ok "pre-check: a dump pg_restore cannot read stops before the question" || bad "bad dump: rc=$rc out=[$out] calls=[$calls]"
changed=$(grep -E '^compose (down|up)|^run ' <<<"$calls" | grep -v -- '--entrypoint pg_restore ')
[ -z "$changed" ] && ok "pre-check: bad dump: nothing changed" || bad "bad dump: calls=[$calls]"
pre_run c3 "$WORK/pre/datalink.tar.gz"
{ [ $rc -ne 0 ] && grep -q 'server-data.tar.gz enthaelt' <<<"$out" && ! asked; } \
  && ok "pre-check: a link in server-data stops before the question" || bad "server-data link: rc=$rc out=[$out]"
untouched "pre-check: server-data link"
# on a host without a .env, where restore.sh would take the .env of the backup
mkdir -p "$WORK/pre/c4"
fresh_run "$WORK/pre/c4" "$WORK/pre/plant.tar.gz" $ROLE_ENV
{ [ $rc -ne 0 ] && grep -q 'no env.sanitized in the backup' <<<"$out" \
    && ! grep -rqs ZZPLANTED "$WORK/pre/c4/.env" "$WORK/pre/c4/.env.restored" "$WORK/pre/c4/envfile.seen"; } \
  && ok "env.new: a member env.new without env.sanitized makes no .env" || bad "planted env.new: rc=$rc out=[$out] files=[$(ls -A "$WORK/pre/c4" | tr '\n' ' ')]"
untouched "env.new: planted member"
# the staging: in the installation dir, not in TMPDIR, gone after the run; AH_STAGE_DIR moves it
mkdir -p "$WORK/pre/c5/tmp" "$WORK/pre/alt"
pre_run c5 "$WORK/pre/ok.tar.gz" TMPDIR="$WORK/pre/c5/tmp"
src=$(grep -oE -- '-v [^ ]+:/src:ro' <<<"$calls" | head -n 1 | sed 's/^-v //; s/:\/src:ro$//')
{ [ $rc -eq 0 ] && [ "${src%/*}" = "$WORK/pre/c5" ] && [ -z "$(ls -A "$WORK/pre/c5/tmp")" ] \
    && [ -z "$(find "$WORK/pre/c5" -maxdepth 1 -name '.adminhelper-restore-*')" ]; } \
  && ok "staging: in the installation dir, not in TMPDIR, removed after the run" || bad "staging: rc=$rc src=[$src] out=[$out]"
pre_run c6 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/alt"
src=$(grep -oE -- '-v [^ ]+:/src:ro' <<<"$calls" | head -n 1 | sed 's/^-v //; s/:\/src:ro$//')
{ [ $rc -eq 0 ] && [ "${src%/*}" = "$WORK/pre/alt" ] && [ -z "$(ls -A "$WORK/pre/alt")" ]; } \
  && ok "staging: AH_STAGE_DIR moves it" || bad "AH_STAGE_DIR: rc=$rc src=[$src] out=[$out]"
chmod 0777 "$WORK/pre/alt"
pre_run c7 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/alt"
{ [ $rc -ne 0 ] && grep -q 'others may write to it (mode 777)' <<<"$out" && [ -z "$(ls -A "$WORK/pre/alt")" ]; } \
  && ok "staging: a dir others may write to is refused" || bad "open AH_STAGE_DIR: rc=$rc out=[$out]"
untouched "staging: open AH_STAGE_DIR"
chmod 1777 "$WORK/pre/alt"
pre_run c8 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/alt"
[ $rc -eq 0 ] && ok "staging: a sticky dir is taken" || bad "sticky AH_STAGE_DIR: rc=$rc out=[$out]"
chmod 0755 "$WORK/pre/alt"
# an installation dir the group may write to (a clone under umask 002): back to TMPDIR, not refused
mkdir -p "$WORK/pre/c9" "$WORK/pre/c9tmp"; chmod 0775 "$WORK/pre/c9"
pre_run c9 "$WORK/pre/ok.tar.gz" TMPDIR="$WORK/pre/c9tmp"
src=$(grep -oE -- '-v [^ ]+:/src:ro' <<<"$calls" | head -n 1 | sed 's/^-v //; s/:\/src:ro$//')
{ [ $rc -eq 0 ] && [ "${src%/*}" = "$WORK/pre/c9tmp" ] && grep -q 'staging in .*c9tmp instead' <<<"$out" \
    && [ -z "$(ls -A "$WORK/pre/c9tmp")" ]; } \
  && ok "staging: a group-writable installation dir falls back to TMPDIR" || bad "0775 install dir: rc=$rc src=[$src] out=[$out]"
# TMPDIR itself is held to the same rule
chmod 0777 "$WORK/pre/c9tmp"
pre_run c9 "$WORK/pre/ok.tar.gz" TMPDIR="$WORK/pre/c9tmp"
{ [ $rc -ne 0 ] && grep -q 'set AH_STAGE_DIR' <<<"$out" && [ -z "$(ls -A "$WORK/pre/c9tmp")" ]; } \
  && ok "staging: a TMPDIR others may write to is refused" || bad "open TMPDIR: rc=$rc out=[$out]"
untouched "staging: open TMPDIR"
# the folders above count too: whoever can rename one of them swaps the staging. $WORK is
# 0700, and so may be a dir above it: nobody else gets below. The stat wrapper shows them
# all as 755, and cannot read $AH_TEST_STAT_GONE.
cat > "$WORK/pre/statbin" <<STATEOF
#!/usr/bin/env bash
[ -z "\${AH_TEST_STAT_GONE:-}" ] || [ "\${!#}" != "\$AH_TEST_STAT_GONE" ] || exit 1
out=\$("$REAL_STAT" "\$@") || exit
case "$WORK/" in "\${!#}"/*) out="\${out% *} 755" ;; esac
printf '%s\n' "\$out"
STATEOF
mkdir -p "$WORK/pre/obin" "$WORK/pre/oabove/in"
mv "$WORK/pre/statbin" "$WORK/pre/obin/stat"; chmod +x "$WORK/pre/obin/stat"
chmod 0777 "$WORK/pre/oabove"
PATH="$WORK/pre/obin:$PATH" pre_run c10 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/oabove/in"
{ [ $rc -ne 0 ] && grep -q 'or a folder above it' <<<"$out" && [ -z "$(ls -A "$WORK/pre/oabove/in")" ]; } \
  && ok "staging: a dir below one others may write to is refused" || bad "open folder above: rc=$rc out=[$out]"
untouched "staging: open folder above"
chmod 0755 "$WORK/pre/oabove"
PATH="$WORK/pre/obin:$PATH" pre_run c10 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/oabove/in"
[ $rc -eq 0 ] && ok "staging: a dir below closed ones is taken" || bad "closed folder above: rc=$rc out=[$out]"
PATH="$WORK/pre/obin:$PATH" pre_run c10 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/oabove/in" AH_TEST_STAT_GONE="$WORK/pre/oabove"
{ [ $rc -ne 0 ] && grep -q 'or a folder above it' <<<"$out"; } \
  && ok "staging: a folder above that stat cannot read is refused" || bad "unreadable folder above: rc=$rc out=[$out]"
# a 0700 dir hides what is below it, but not its own name from who may write above it
mkdir -p "$WORK/pre/oabove/priv/in"; chmod 0700 "$WORK/pre/oabove/priv"; chmod 0777 "$WORK/pre/oabove"
PATH="$WORK/pre/obin:$PATH" pre_run c10 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/oabove/priv/in"
{ [ $rc -ne 0 ] && grep -q 'or a folder above it' <<<"$out" && [ -z "$(ls -A "$WORK/pre/oabove/priv/in")" ]; } \
  && ok "staging: an open folder above a 0700 one is refused" || bad "open above 0700: rc=$rc out=[$out]"
untouched "staging: open folder above a 0700 one"
pre_run c10 "$WORK/pre/ok.tar.gz" AH_STAGE_DIR="$WORK/pre/oabove/in"
[ $rc -eq 0 ] && ok "staging: an open folder nobody else reaches (0700 above) does not count" || bad "open folder below 0700: rc=$rc out=[$out]"
chmod 0755 "$WORK/pre/oabove"

# --- 32. restore.sh compares the versions before the question, waits for a healthy stack (R-2101)
mkdir -p "$WORK/ver/arch"
cp "$WORK/pre/arch/env.sanitized" "$WORK/pre/arch/ca-pki.tar.gz" "$WORK/pre/arch/adminhelper.dump" "$WORK/ver/arch/"
# ver_arch <name> <app_version line or empty> — an archive whose MANIFEST names that version.
ver_arch() {
  if [ -n "$2" ]; then printf 'AdminHelper backup\napp_version:    %s\n' "$2" > "$WORK/ver/arch/MANIFEST.txt"
  else printf 'AdminHelper backup\n' > "$WORK/ver/arch/MANIFEST.txt"; fi
  tar czf "$WORK/ver/$1.tar.gz" -C "$WORK/ver/arch" .
}
# ver_run <name> <archive> <installed tag> [VAR=value…] — pre_run with SERVER_IMAGE pinned in the .env.
ver_run() {
  local d="$WORK/pre/$1"; mkdir -p "$d"; rm -f "$d/calls.log"
  { cat "$WORK/.env"; printf 'SERVER_IMAGE=ghcr.io/example/server:%s@sha256:abc\n' "$3"; } > "$d/.env"
  fresh_run "$d" "$2" AH_TEST_PGVOL=1 "${@:4}"
}
ver_arch newer 0.10.0
ver_run v1 "$WORK/ver/newer.tar.gz" 0.9.4
{ [ $rc -ne 0 ] && grep -q 'the backup comes from 0.10.0, the installation runs 0.9.4' <<<"$out" \
    && grep -qF 'update.sh --ref v0.10.0' <<<"$out"; } \
  && ok "version: a newer backup stops before anything changes, naming update.sh --ref" || bad "newer backup: rc=$rc out=[$out]"
untouched "version: newer backup"
ver_arch older 0.48.2
ver_run v2 "$WORK/ver/older.tar.gz" 0.48.3
{ [ $rc -eq 0 ] && ! grep -q 'version check' <<<"$out"; } \
  && ok "version: an older backup restores without a warning" || bad "older backup: rc=$rc out=[$out]"
ver_run v3 "$WORK/ver/older.tar.gz" 0.48.2
[ $rc -eq 0 ] && ok "version: the same version restores" || bad "same version: rc=$rc out=[$out]"
# set but empty in the environment is what compose takes, not the .env
ver_run v3b "$WORK/ver/older.tar.gz" 0.9.4 SERVER_IMAGE=
{ [ $rc -eq 0 ] && grep -q 'version check skipped (backup: 0.48.2, installation: unknown)' <<<"$out"; } \
  && ok "version: an empty SERVER_IMAGE in the environment counts before the .env" || bad "empty SERVER_IMAGE: rc=$rc out=[$out]"
# compose takes the last of two lines (R-2594)
printf 'SERVER_IMAGE=ghcr.io/example/server:0.9.4\n' > "$WORK/ver/first"
cp "$WORK/.env" "$WORK/ver/env.keep"; cat "$WORK/ver/first" >> "$WORK/.env"
ver_run v3c "$WORK/ver/older.tar.gz" 0.48.3
cp "$WORK/ver/env.keep" "$WORK/.env"
{ [ $rc -eq 0 ] && ! grep -q 'version check' <<<"$out"; } \
  && ok "version: the last SERVER_IMAGE line of the .env counts" || bad "two SERVER_IMAGE lines: rc=$rc out=[$out]"
ver_arch nofield ""
ver_run v4 "$WORK/ver/nofield.tar.gz" 0.48.3
{ [ $rc -eq 0 ] && grep -q 'WARNING: version check skipped (backup: unknown, installation: 0.48.3)' <<<"$out"; } \
  && ok "version: a manifest without the field warns and restores" || bad "no field: rc=$rc out=[$out]"
ver_arch unknown unknown
ver_run v5 "$WORK/ver/unknown.tar.gz" latest
{ [ $rc -eq 0 ] && grep -q 'WARNING: version check skipped (backup: unknown, installation: unknown)' <<<"$out"; } \
  && ok "version: unknown on both sides warns and restores" || bad "unknown: rc=$rc out=[$out]"
# no .env here, but a database volume: compose reads the environment, not the .env of the
# backup, whose own SERVER_IMAGE would always match (R-2538)
ver_arch newer 0.10.0
mkdir -p "$WORK/ver/own" "$WORK/pre/v6" "$WORK/pre/v7"
cp "$WORK/ver/arch/"* "$WORK/ver/own/"
printf 'SERVER_IMAGE=ghcr.io/example/server:0.10.0\n' >> "$WORK/ver/own/env.sanitized"
tar czf "$WORK/ver/own.tar.gz" -C "$WORK/ver/own" .
fresh_run "$WORK/pre/v6" "$WORK/ver/own.tar.gz" AH_TEST_PGVOL=1 $ROLE_ENV POSTGRES_PASSWORD=pw-pg SERVER_IMAGE=ghcr.io/example/server:0.9.4
{ [ $rc -ne 0 ] && grep -q 'the backup comes from 0.10.0, the installation runs 0.9.4' <<<"$out"; } \
  && ok "version: without a .env the image of the environment counts, not the backup's" || bad "version from the environment: rc=$rc out=[$out]"
untouched "version: image of the environment"
fresh_run "$WORK/pre/v7" "$WORK/ver/own.tar.gz" AH_TEST_PGVOL=1 $ROLE_ENV POSTGRES_PASSWORD=pw-pg
{ [ $rc -eq 0 ] && grep -q 'WARNING: version check skipped (backup: 0.10.0, installation: unknown)' <<<"$out"; } \
  && ok "version: without a .env and an image in the environment it warns" || bad "version without a source: rc=$rc out=[$out]"
# semver takes the whole value, not one line of it
eval "$(sed -n '/^semver() {/,/^}/p' "$RESTORE")"
[ "$(semver 1.2.3)|$(semver $'x\n1.2.3')|$(semver $'1.2.3\nx')|$(semver 1.2)" = '1.2.3|unknown|unknown|unknown' ] \
  && ok "version: a value of several lines is no version" || bad "semver: [$(semver $'x\n1.2.3')] [$(semver $'1.2.3\nx')]"
# the stack starts with --wait; its failure is exit 1 after the data went back
ver_run w1 "$WORK/ver/older.tar.gz" 0.48.3 AH_WAIT_TIMEOUT=42
{ [ $rc -eq 0 ] && grep -qx 'compose up -d --wait --wait-timeout 42' <<<"$calls"; } \
  && ok "start: up -d --wait with AH_WAIT_TIMEOUT" || bad "wait: rc=$rc calls=[$calls]"
ver_run w2 "$WORK/ver/older.tar.gz" 0.48.3
grep -qx 'compose up -d --wait --wait-timeout 600' <<<"$calls" \
  && ok "start: --wait-timeout 600 by default" || bad "wait default: calls=[$calls]"
ver_run w3 "$WORK/ver/older.tar.gz" 0.48.3 AH_TEST_WAIT_FAIL=1
{ [ $rc -eq 1 ] && grep -q 'data restored, but the stack is not healthy' <<<"$out" \
    && ! grep -q '^\[restore\] Fertig' <<<"$out" && [ -f "$WORK/pre/w3/.env.restored" ]; } \
  && ok "start: a stack that does not get healthy is exit 1, .env.restored is still written" || bad "wait fail: rc=$rc out=[$out]"
ver_run w4 "$WORK/ver/older.tar.gz" 0.48.3 AH_TEST_OLD_COMPOSE=1
{ [ $rc -eq 1 ] && grep -q "lacks 'up --wait' and '--wait-timeout' (Compose v2.17 or newer); nothing was changed" <<<"$out" \
    && ! asked; } \
  && ok "start: a compose without up --wait stops before the question" || bad "old compose: rc=$rc out=[$out]"
untouched "start: old compose"

# --- 31. one of update.sh, backup.sh and restore.sh at a time (R-2098) ──────
# Another run holds the lock of the install dir (a descriptor of this test, opened
# on its own): backup.sh and restore.sh stop before they write anything; a run
# started by the holder (AH_OPS_LOCK set to the dir) goes on; the lock is free after.
mkdir -p "$WORK/bk/lk1" "$WORK/bk/lk2" "$WORK/bk/lk3" "$WORK/lk4"
BK_LOCK="$WORK/bk/run/.adminhelper-ops.lock"
out=$( exec 8>>"$BK_LOCK"; flock -n 8 || exit 99; bk_run "$WORK/bk/lk1" "$WORK/bk/lk1/out" ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'already running in this directory' <<<"$out" && [ ! -e "$WORK/bk/lk1/out" ]; } \
  && ok "lock: backup.sh stops while another run holds it, nothing written" || bad "backup locked: rc=$rc out=[$out]"
out=$( exec 8>>"$BK_LOCK"; flock -n 8 || exit 99; bk_run "$WORK/bk/lk2" "$WORK/bk/lk2/out" AH_OPS_LOCK="$WORK/bk/run" ); rc=$?
{ [ $rc -eq 0 ] && compgen -G "$WORK/bk/lk2/out/adminhelper-backup-*.tar.gz" >/dev/null; } \
  && ok "lock: a backup.sh started by the holder runs" || bad "backup inherited: rc=$rc out=[$out]"
rc=0; flock -n "$BK_LOCK" true || rc=$?
[ $rc -eq 0 ] && ok "lock: free again after backup.sh" || bad "backup lock left held: rc=$rc"
RS_LOCK="$WORK/.adminhelper-ops.lock"
out=$( exec 8>>"$RS_LOCK"; flock -n 8 || exit 99; run_restore "$WORK/good.tar.gz" ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'already running in this directory' <<<"$out" && ! grep -q 'Fortfahren' <<<"$out"; } \
  && ok "lock: restore.sh stops before the question while another run holds it" || bad "restore locked: rc=$rc out=[$out]"
out=$(run_restore "$WORK/good.tar.gz")
rc=0; flock -n "$RS_LOCK" true || rc=$?
{ grep -q 'Fortfahren' <<<"$out" && [ $rc -eq 0 ]; } \
  && ok "lock: restore.sh runs and frees it without another holder" || bad "restore unlocked: rc=$rc out=[$out]"
# On its own, each holds the lock while it works: the dump (backup.sh) and pg_restore
# (restore.sh) find it taken. The lock file is created for the owner only.
rm -f "$BK_LOCK"
out=$(bk_run "$WORK/bk/lk3" "$WORK/bk/lk3/out" AH_TEST_LOCK_PROBE="$BK_LOCK"); rc=$?
{ [ $rc -eq 0 ] && [ "$(sort -u "$WORK/bk/lk3/lock.log" 2>/dev/null)" = held ]; } \
  && ok "lock: backup.sh holds it during the dump" || bad "backup dump unlocked: rc=$rc log=[$(cat "$WORK/bk/lk3/lock.log" 2>/dev/null)] out=[$out]"
[ "$(stat -c %a "$BK_LOCK")" = 600 ] && ok "lock: the lock file is the owner's only" || bad "lock file mode: $(stat -c %a "$BK_LOCK")"
out=$( exec 8>>"$BK_LOCK"; flock -n 8 || exit 99; bk_run "$WORK/bk/lk3" "$WORK/bk/lk3/out2" AH_OPS_LOCK="$WORK/bk/run" ); rc=$?
[ $rc -eq 0 ] && ok "lock: AH_OPS_LOCK goes on under a lock that is held" || bad "inherit held: rc=$rc out=[$out]"
: > "$WORK/bk/lk3/lock.log"
out=$(bk_run "$WORK/bk/lk3" "$WORK/bk/lk3/out3" AH_OPS_LOCK="$WORK/bk/run" AH_TEST_LOCK_PROBE="$BK_LOCK"); rc=$?
{ [ $rc -eq 0 ] && [ "$(sort -u "$WORK/bk/lk3/lock.log" 2>/dev/null)" = held ]; } \
  && ok "lock: AH_OPS_LOCK with nobody holding it takes the lock" || bad "inherit unheld: rc=$rc log=[$(cat "$WORK/bk/lk3/lock.log" 2>/dev/null)] out=[$out]"
rm -f "$BK_LOCK"; ln -s "$WORK/bk/lk3/elsewhere" "$BK_LOCK"
out=$(bk_run "$WORK/bk/lk3" "$WORK/bk/lk3/out4"); rc=$?
{ [ $rc -eq 1 ] && grep -q 'or it is a symlink' <<<"$out" && [ ! -e "$WORK/bk/lk3/elsewhere" ] && [ ! -e "$WORK/bk/lk3/out4" ]; } \
  && ok "lock: a symlinked lock file stops backup.sh" || bad "symlinked lock: rc=$rc out=[$out]"
rm -f "$BK_LOCK"
: > "$WORK/bk/lk3/other"
out=$(bk_run "$WORK/bk/lk3" "$WORK/bk/lk3/out5" AH_TEST_STAT_LOCKSWAP="$WORK/bk/lk3/other"); rc=$?
{ [ $rc -eq 1 ] && grep -q 'or it is a symlink' <<<"$out" && [ ! -e "$WORK/bk/lk3/out5" ]; } \
  && ok "lock: a lock file swapped after the open stops backup.sh" || bad "swapped lock: rc=$rc out=[$out]"
rm -f "$BK_LOCK"
# The scripts ship as files of their own, so each holds the function; it must not drift (R-2594).
lock_of() { sed -n '/^ops_lock_open() {$/,/^}$/p' "$REPO_ROOT/scripts/$1.sh"; }
lock_b=$(lock_of backup)
{ grep -q 'stat -L' <<<"$lock_b" && [ "$lock_b" = "$(lock_of restore)" ] && [ "$lock_b" = "$(lock_of update)" ]; } \
  && ok "lock: backup.sh, restore.sh and update.sh open the lock file alike" || bad "ops_lock_open differs between backup.sh, restore.sh and update.sh"
# Outside an install dir the lock would hold off nobody: restore.sh stops and leaves none.
mkdir -p "$WORK/lk5"
out=$( cd "$WORK/lk5" && env -u COMPOSE_FILE PATH="$WORK/cfg/bin:$PATH" bash "$RESTORE" "$WORK/good.tar.gz" </dev/null 2>&1 ); rc=$?
{ [ $rc -eq 1 ] && grep -q 'no compose file in' <<<"$out" && [ -z "$(ls -A "$WORK/lk5")" ]; } \
  && ok "lock: restore.sh stops in a directory without a compose file, no lock file left" || bad "no compose file: rc=$rc left=[$(ls -A "$WORK/lk5")] out=[$out]"
for f in docker-compose.yml docker-compose.yaml compose.yaml compose.yml; do
  rm -rf "$WORK/lk5"; mkdir -p "$WORK/lk5"; : > "$WORK/lk5/$f"
  out=$( cd "$WORK/lk5" && env -u COMPOSE_FILE PATH="$WORK/cfg/bin:$PATH" bash "$RESTORE" "$WORK/good.tar.gz" </dev/null 2>&1 )
  grep -q 'no compose file in' <<<"$out" && bad "restore.sh refuses $f: [$out]" || ok "lock: restore.sh takes $f"
done
rm -rf "$WORK/lk5"; mkdir -p "$WORK/lk5"; echo COMPOSE_FILE=prod.yml > "$WORK/lk5/.env"
out=$( cd "$WORK/lk5" && env -u COMPOSE_FILE PATH="$WORK/cfg/bin:$PATH" bash "$RESTORE" "$WORK/good.tar.gz" </dev/null 2>&1 )
grep -q 'no compose file in' <<<"$out" && bad "restore.sh refuses COMPOSE_FILE of .env: [$out]" || ok "lock: restore.sh takes COMPOSE_FILE from .env"
echo 3 > "$WORK/lk4/tcp"
out=$( cd "$WORK" && STUB_DIR="$WORK/lk4" AH_TEST_LOCK_PROBE="$RS_LOCK" PATH="$WORK/bin:$PATH" bash "$RESTORE" "$WORK/dr.tar.gz" --yes </dev/null 2>&1 ); rc=$?
{ [ $rc -eq 0 ] && [ "$(sort -u "$WORK/lk4/lock.log" 2>/dev/null)" = held ]; } \
  && ok "lock: restore.sh holds it during pg_restore" || bad "restore unlocked during pg_restore: rc=$rc log=[$(cat "$WORK/lk4/lock.log" 2>/dev/null)] out=[$out]"

# --- 32. backup.sh --keep N (R-2229) ──────────────────────────────────────────
# The date stub of 16 names the new archive $FIXED_NAME (2026-10-22_10-00-00). The output
# dir holds four older archives, one newer (a clock set back), a file of another name, and
# two later names not in backup.sh's form (a name by hand, one a user of a shared dir put
# there to push the archives out): those two neither count nor go.
# keep_dir <dir> — that output dir, fresh.
keep_dir() {
  rm -rf -- "$1"; mkdir -p "$1"
  local d
  for d in 2026-10-18 2026-10-19 2026-10-20 2026-10-21 2026-10-23; do
    : > "$1/adminhelper-backup-${d}_10-00-00.tar.gz"
  done
  : > "$1/notes.txt"
  : > "$1/adminhelper-backup-before-upgrade.tar.gz"
  : > "$1/adminhelper-backup-9999-12-31_00-00-0x.tar.gz"
}
KEEP_FOREIGN="adminhelper-backup-9999-12-31_00-00-0x.tar.gz adminhelper-backup-before-upgrade.tar.gz"
# bk_keep <out> <keep arg> — backup.sh --keep from the compose dir of bk_run.
bk_keep() {
  ( cd "$WORK/bk/run" && umask 022 \
      && env STUB_DIR="$WORK/bk/kp" PATH="$WORK/bk/bin:$PATH" bash "$BACKUP" --output "$1" --keep "$2" </dev/null 2>&1 )
}
mkdir -p "$WORK/bk/kp"
KO="$WORK/bk/kp/out"
keep_dir "$KO"
out=$(bk_keep "$KO" 3); rc=$?
left=$(LC_ALL=C ls -A "$KO" | paste -sd ' ' -)
{ [ $rc -eq 0 ] && [ "$left" = "adminhelper-backup-2026-10-21_10-00-00.tar.gz $FIXED_NAME adminhelper-backup-2026-10-23_10-00-00.tar.gz $KEEP_FOREIGN notes.txt" ] \
    && [ "$(grep -c '^\[backup\] --keep 3: deleted ' <<<"$out")" -eq 3 ] && grep -q "^\[backup\] OK -> $KO/$FIXED_NAME " <<<"$out"; } \
  && ok "--keep 3 leaves the new archive and the two newest others, other files stay" \
  || bad "--keep 3: rc=$rc left=[$left] out=[$out]"
keep_dir "$KO"
out=$(bk_keep "$KO" 1); rc=$?
left=$(LC_ALL=C ls -A "$KO" | paste -sd ' ' -)
{ [ $rc -eq 0 ] && [ "$left" = "$FIXED_NAME $KEEP_FOREIGN notes.txt" ]; } \
  && ok "--keep 1 leaves the new archive alone, also against a newer name" \
  || bad "--keep 1: rc=$rc left=[$left] out=[$out]"
keep_dir "$KO"
out=$(bk_keep "$KO" 10); rc=$?
{ [ $rc -eq 0 ] && [ "$(ls -A "$KO" | wc -l)" -eq 9 ] && ! grep -q 'deleted' <<<"$out"; } \
  && ok "--keep above the count deletes nothing" || bad "--keep 10: rc=$rc left=[$(ls -A "$KO")] out=[$out]"
for bad_n in 0 -1 x 2x '' 1000000 18446744073709551617; do
  keep_dir "$KO"; rm -f "$WORK/bk/kp/dump.log"
  out=$(bk_keep "$KO" "$bad_n"); rc=$?
  { [ $rc -ne 0 ] && [ "$(ls -A "$KO" | wc -l)" -eq 8 ] && ! grep -q 'OK ->' <<<"$out" \
      && [ ! -s "$WORK/bk/kp/dump.log" ]; } \
    && ok "--keep '$bad_n' stops before the backup, nothing written or deleted" \
    || bad "--keep '$bad_n': rc=$rc left=[$(ls -A "$KO")] out=[$out]"
done
# The name of the output dir leads elsewhere once the archive is written: --keep still
# clears the dir it opened, the other one keeps its archives.
KX="$WORK/bk/kp/other"
rm -rf "$KO.moved"; keep_dir "$KO"; keep_dir "$KX"; : > "$KX/$FIXED_NAME"
out=$(AH_TEST_SYNC_SWAP="$KX" bk_keep "$KO" 1); rc=$?
left=$(LC_ALL=C ls -A "$KO.moved" 2>/dev/null | paste -sd ' ' -)
{ [ $rc -eq 0 ] && [ -L "$KO" ] && [ "$left" = "$FIXED_NAME $KEEP_FOREIGN notes.txt" ] && [ "$(ls -A "$KX" | wc -l)" -eq 9 ]; } \
  && ok "--keep deletes in the dir it opened, not where its name leads now" \
  || bad "--keep, dir swapped after: rc=$rc left=[$left] other=[$(ls -A "$KX")] out=[$out]"
# Swapped before: this run's archive is not in the dir opened first, so nothing goes.
rm -rf "$KO" "$KO.moved"; keep_dir "$KO"; keep_dir "$KX"
out=$(AH_TEST_MKTEMP_OUTSWAP="$KX" bk_keep "$KO" 1); rc=$?
{ [ $rc -eq 0 ] && [ -L "$KO" ] && grep -q 'nothing deleted' <<<"$out" && [ "$(ls -A "$KO.moved" | wc -l)" -eq 8 ] && [ "$(ls -A "$KX" | wc -l)" -eq 9 ]; } \
  && ok "--keep deletes nothing when the dir was swapped before the archive" \
  || bad "--keep, dir swapped before: rc=$rc moved=[$(ls -A "$KO.moved" 2>/dev/null)] other=[$(ls -A "$KX")] out=[$out]"
rm -rf "$KO" "$KO.moved"
keep_dir "$KO"
out=$(bk_run "$WORK/bk/kp" "$KO"); rc=$?
{ [ $rc -eq 0 ] && [ "$(ls -A "$KO" | wc -l)" -eq 9 ]; } \
  && ok "without --keep nothing is deleted" || bad "no --keep: rc=$rc left=[$(ls -A "$KO")] out=[$out]"

# --- 33. backup.sh --age / --gpg (R-0630) ─────────────────────────────────────
# bk_enc <dir> <arg>… — backup.sh with these arguments into <dir>/out.
bk_enc() {
  local d="$1"; shift; mkdir -p "$d"
  ( cd "$WORK/bk/run" && umask 022 \
      && env STUB_DIR="$d" PATH="$ENC_BIN$WORK/bk/bin:$PATH" bash "$BACKUP" --output "$d/out" "$@" </dev/null 2>&1 )
}
ENC_BIN=""
E="$WORK/bk/enc"; mkdir -p "$E/age"
# The age stub marks its output with the recipient, refuses age1bad and fails on the
# archive (not on the probe) for age1late.
cat > "$E/age/age" <<'STUB'
#!/usr/bin/env bash
[ "$#" -eq 3 ] && [ "$1" = --encrypt ] && [ "$2" = --recipient ] || { echo "unexpected age call: $*" >&2; exit 1; }
[ "$3" != age1bad ] || { echo "age: malformed recipient" >&2; exit 1; }
printf 'AGE-STUB %s\n' "$3"
if [ "$3" = age1late ]; then head -c 6 >/dev/null; [ -z "$(head -c 1 | od -An -tx1)" ]; exit; fi
exec cat
STUB
chmod +x "$E/age/age"
AGE_BIN="$E/age:"

ENC_BIN="$AGE_BIN"
out=$(bk_enc "$E/a" --age age1good); rc=$?
left=$(ls -A "$E/a/out" 2>/dev/null)
{ [ $rc -eq 0 ] && [ "$left" = "$FIXED_NAME.age" ] && [ "$(stat -c '%a' "$E/a/out/$left")" = 600 ] \
    && [ "$(head -n1 "$E/a/out/$left")" = 'AGE-STUB age1good' ] \
    && tail -n +2 "$E/a/out/$left" | tar tzf - 2>/dev/null | grep -x './ca-pki.tar.gz' >/dev/null; } \
  && ok "--age writes one 0600 .age archive for the recipient" || bad "--age: rc=$rc left=[$left] out=[$out]"
out=$(bk_enc "$E/late" --age age1late); rc=$?
{ [ $rc -ne 0 ] && [ -s "$E/late/dump.log" ] && [ -d "$E/late/out" ] && [ -z "$(ls -A "$E/late/out")" ]; } \
  && ok "an encryption that fails on the archive leaves the output dir empty" \
  || bad "--age late: rc=$rc left=[$(ls -A "$E/late/out" 2>/dev/null)] out=[$out]"
out=$(AH_TEST_TAR_FAIL=1 bk_enc "$E/tar" --age age1good); rc=$?
{ [ $rc -ne 0 ] && [ -s "$E/tar/dump.log" ] && [ -d "$E/tar/out" ] && [ -z "$(ls -A "$E/tar/out")" ]; } \
  && ok "a failing tar in front of the encryption leaves the output dir empty" \
  || bad "--age, tar fails: rc=$rc left=[$(ls -A "$E/tar/out" 2>/dev/null)] out=[$out]"
# enc_refused <label> <pattern> <arg>… — stops before the dumps, no output dir.
enc_refused() {
  local label="$1" pat="$2"; shift 2; rm -rf -- "$E/no"
  out=$(bk_enc "$E/no" "$@"); rc=$?
  { [ $rc -ne 0 ] && grep -q -- "$pat" <<<"$out" && [ ! -e "$E/no/out" ] && [ ! -e "$E/no/dump.log" ]; } \
    && ok "$label stops before the backup" || bad "$label: rc=$rc out=[$out]"
}
FPR0=0000000000000000000000000000000000000000
enc_refused "--age with a recipient age refuses" 'cannot encrypt for this recipient' --age age1bad
enc_refused "--age and --gpg together" 'exclude each other' --age age1good --gpg "$FPR0"
enc_refused "--gpg with a short key id" 'full fingerprint' --gpg 0123456789ABCDEF
enc_refused "--gpg with a name" 'full fingerprint' --gpg backup@example.invalid
# Without age in PATH: only what backup.sh needs up to there.
mkdir -p "$E/min"
for t in bash env awk; do ln -sf "$(command -v "$t")" "$E/min/$t"; done
rm -rf -- "$E/no"; mkdir -p "$E/no"
out=$(cd "$WORK/bk/run" && PATH="$E/min" bash "$BACKUP" --output "$E/no/out" --age age1good </dev/null 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'age is not installed' <<<"$out" && [ ! -e "$E/no/out" ]; } \
  && ok "--age without age stops before the backup" || bad "no age: rc=$rc out=[$out]"
# --keep counts encrypted and plain archives alike.
KO="$E/k/out"; keep_dir "$KO"
mv "$KO/adminhelper-backup-2026-10-20_10-00-00.tar.gz" "$KO/adminhelper-backup-2026-10-20_10-00-00.tar.gz.gpg"
mv "$KO/adminhelper-backup-2026-10-21_10-00-00.tar.gz" "$KO/adminhelper-backup-2026-10-21_10-00-00.tar.gz.age"
: > "$KO/adminhelper-backup-2026-10-01_10-00-00.tar.gz.sha256"
out=$(bk_enc "$E/k" --age age1good --keep 3); rc=$?
left=$(LC_ALL=C ls -A "$KO" | paste -sd ' ' -)
{ [ $rc -eq 0 ] && [ "$left" = "adminhelper-backup-2026-10-01_10-00-00.tar.gz.sha256 adminhelper-backup-2026-10-21_10-00-00.tar.gz.age $FIXED_NAME.age adminhelper-backup-2026-10-23_10-00-00.tar.gz $KEEP_FOREIGN notes.txt" ]; } \
  && ok "--keep counts .age, .gpg and plain archives alike" || bad "--keep, encrypted: rc=$rc left=[$left] out=[$out]"
ENC_BIN=""

# gpg: a throwaway key without passphrase, the backup sees the public half only.
if command -v gpg >/dev/null 2>&1; then
  mkdir -m 700 "$E/sec" "$E/pub"
  GNUPGHOME="$E/sec" gpg --batch --quiet --passphrase '' --quick-gen-key backup@example.invalid default default never >"$E/gpg.log" 2>&1
  FPR=$(GNUPGHOME="$E/sec" gpg --batch --with-colons --list-keys 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')
  GNUPGHOME="$E/sec" gpg --batch --export "$FPR" 2>/dev/null | GNUPGHOME="$E/pub" gpg --batch --quiet --import 2>>"$E/gpg.log"
  out=$(GNUPGHOME="$E/pub" bk_enc "$E/g" --gpg "$FPR"); rc=$?
  left=$(ls -A "$E/g/out" 2>/dev/null)
  members=$(GNUPGHOME="$E/sec" gpg --batch --quiet --decrypt "$E/g/out/$left" 2>/dev/null | tar tzf - 2>/dev/null)
  { [ $rc -eq 0 ] && [ -n "$FPR" ] && [ "$left" = "$FIXED_NAME.gpg" ] && [ "$(stat -c '%a' "$E/g/out/$left")" = 600 ] \
      && ! tar tzf "$E/g/out/$left" >/dev/null 2>&1 \
      && ! GNUPGHOME="$E/pub" gpg --batch --quiet --decrypt "$E/g/out/$left" >/dev/null 2>&1 \
      && grep -qx './adminhelper.dump' <<<"$members" && grep -qx './MANIFEST.txt' <<<"$members"; } \
    && ok "--gpg writes an archive only the private key opens" \
    || bad "--gpg: rc=$rc fpr=[$FPR] left=[$left] members=[$members] out=[$out] log=[$(cat "$E/gpg.log")]"
  GNUPGHOME="$E/pub" enc_refused "--gpg with a key not in the keyring" 'cannot encrypt for this recipient' --gpg "$FPR0"
  for d in sec pub; do GNUPGHOME="$E/$d" gpgconf --kill all >/dev/null 2>&1; done
else
  bad "gpg is missing: the encrypted roundtrip cannot run"
fi

# restore.sh names the command instead of failing on the format.
for ext in age gpg; do
  : > "$WORK/enc.tar.gz.$ext"
  out=$(run_restore "$WORK/enc.tar.gz.$ext"); rc=$?
  { [ $rc -eq 1 ] && grep -q "is encrypted; nothing changed.*$ext .*--decrypt.*enc.tar.gz.$ext" <<<"$out"; } \
    && ok "restore.sh names the $ext command for an encrypted backup" || bad "restore .$ext: rc=$rc out=[$out]"
done

echo
echo "──────────────────────────────────────────"
echo "  restore_guard_test: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ] || exit 1
[ -z "$LOCALE_SKIP" ] || { echo "SKIP: $LOCALE_SKIP"; exit 75; }
