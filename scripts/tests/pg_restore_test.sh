#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# pg_restore_test.sh - scripts/pg-restore.sh against a real Postgres in a throwaway container
# without network (R-2378): the dump comes back over changed data, the certificate register
# reopens its transition, a broken dump fails, and its two refusals.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
docker info >/dev/null 2>&1 || { echo "SKIP: docker missing"; exit 75; }
IMAGE="$(grep -m1 -o 'postgres:[0-9]*-alpine@sha256:[0-9a-f]*' "$ROOT/docker-compose.yml")"
[ -n "$IMAGE" ] || { echo "no postgres image in docker-compose.yml"; exit 1; }

pass=0 fail=0
ok()  { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }

NAME="ah-pg-restore-test-$$"
trap 'docker rm -fv "$NAME" >/dev/null 2>&1' EXIT
docker run -d --name "$NAME" --network none -e POSTGRES_PASSWORD=throwaway "$IMAGE" >/dev/null || exit 1
# Over TCP: the socket already answers while the image's init server runs.
for _ in $(seq 1 60); do
    docker exec "$NAME" pg_isready -q -h 127.0.0.1 -U postgres && break
    sleep 1
done

pg() { docker exec -e PGPASSWORD=throwaway "$NAME" "$@"; }
sql() { pg psql -h 127.0.0.1 -U postgres -d "$1" -v ON_ERROR_STOP=1 -qtAc "$2"; }
# restore <db> <dump> - the script as the docs run it: in the container, PG* from the environment
restore() {
    docker exec -i -e PGHOST=127.0.0.1 -e PGUSER=postgres -e PGPASSWORD=throwaway "$NAME" \
        sh -s "$1" "$2" < "$ROOT/scripts/pg-restore.sh" 2>&1
}

for db in adminhelper adminhelper_monitor; do
    sql postgres "CREATE DATABASE $db" || { bad "no database $db"; exit 1; }
    sql "$db" "CREATE TABLE probe (v text); INSERT INTO probe VALUES ('before');
        CREATE TABLE certificate_register_state (installed_at timestamp);
        INSERT INTO certificate_register_state VALUES ('2000-01-01')"
    pg pg_dump -h 127.0.0.1 -U postgres -Fc -f "/tmp/$db.dump" "$db" || { bad "no dump of $db"; exit 1; }
    sql "$db" "UPDATE probe SET v = 'after'; INSERT INTO probe VALUES ('extra')"

    rc=0; out="$(restore "$db" "/tmp/$db.dump")" || rc=$?
    [ "$rc" -eq 0 ] && [ "$(sql "$db" 'SELECT v FROM probe')" = before ] && ok "$db: the dump is back" \
        || bad "$db: rc=$rc $out"
done

fresh="SELECT installed_at > timezone('UTC', now()) - interval '5 minutes' FROM certificate_register_state"
[ "$(sql adminhelper "$fresh")" = t ] && ok "adminhelper: the register transition starts again" \
    || bad "adminhelper: register not reopened"
[ "$(sql adminhelper_monitor "$fresh")" = f ] && ok "adminhelper_monitor: its table stays as dumped" \
    || bad "adminhelper_monitor: register touched"

pg sh -c 'head -c 100 /tmp/adminhelper.dump > /tmp/broken.dump'
sql adminhelper "UPDATE probe SET v = 'kept'"
rc=0; out="$(restore adminhelper /tmp/broken.dump)" || rc=$?
[ "$rc" -ne 0 ] && ! grep -qF 'Restore OK' <<<"$out" && [ "$(sql adminhelper 'SELECT v FROM probe')" = kept ] \
    && ok "a dump with a truncated header fails and changes nothing" || bad "broken dump: rc=$rc $out"

rc=0; out="$(restore postgres /tmp/adminhelper.dump)" || rc=$?
[ "$rc" -eq 1 ] && grep -qF 'DB-Name muss' <<<"$out" && ! grep -qF 'Restoring' <<<"$out" \
    && ok "another database name is refused" || bad "foreign db name: rc=$rc $out"
rc=0; out="$(restore adminhelper /tmp/missing.dump)" || rc=$?
[ "$rc" -eq 1 ] && grep -qF 'Dump-Datei nicht gefunden' <<<"$out" \
    && ok "a missing dump file is refused" || bad "missing dump: rc=$rc $out"

echo ""
echo "pg_restore_test: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
