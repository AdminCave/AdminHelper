#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# uninstall_test.sh — hermetic test for scripts/uninstall.sh.
#
# A docker stub logs every invocation to $DOCKER_LOG so the destructive default
# matrix can be asserted WITHOUT touching a real stack: --yes must delete volumes /
# host data / .env by default but KEEP backups + images unless --purge-backups /
# --rmi are given (a swapped default would silently destroy data — audit 6.71).
# The secrets step takes the scripts' working copies of .env along, and only on a yes.
# Everything runs in a throwaway install dir, so nuke_path's rm -rf only hits fixtures.
#
# Run: bash scripts/tests/uninstall_test.sh   (needs bash, coreutils and script from
#      util-linux: without it test 7 cannot run, and the test ends with 75)

# shellcheck disable=SC2015
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
UNINSTALL="$REPO_ROOT/scripts/uninstall.sh"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# docker stub: append every call to $DOCKER_LOG, succeed at everything. compose
# config names AH_TEST_PROJECT (else COMPOSE_PROJECT_NAME) and fails with
# AH_TEST_CONFIG_FAIL=1. compose config --images postgres prints AH_TEST_PG_IMAGE (default
# a digest-pinned name), compose config --images that and a second image twice, as for
# services sharing one. docker run stands in for a root container: it makes the last
# argument writable and removes it, as root in the container could.
BIN="$WORK/bin"; mkdir -p "$BIN"
cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$DOCKER_LOG"
if [ "$*" = "compose config" ]; then
  [ "${AH_TEST_CONFIG_FAIL:-}" != 1 ] || exit 1
  echo "name: ${AH_TEST_PROJECT:-${COMPOSE_PROJECT_NAME:-}}"; echo "services: {}"
fi
if [ "$*" = "compose config --images postgres" ]; then
  [ "${AH_TEST_CONFIG_FAIL:-}" != 1 ] || exit 1
  echo "${AH_TEST_PG_IMAGE-postgres:18-alpine@sha256:$(printf 'a%.0s' {1..64})}"
fi
if [ "$*" = "compose config --images" ]; then
  [ "${AH_TEST_CONFIG_FAIL:-}" != 1 ] || exit 1
  echo "ahtest-server:1"; echo "postgres:18-alpine@sha256:$(printf 'a%.0s' {1..64})"; echo "ahtest-server:1"
fi
# ps -aq --filter label=… lists AH_TEST_PS_IDS (one per line, default none) and fails with
# AH_TEST_PS_FAIL=1; inspect prints one line per container from AH_TEST_WORKDIRS
# ("dir=<working_dir label>" each) and fails with AH_TEST_INSPECT_FAIL=1.
if [ "$1 $2 $3" = "ps -aq --filter" ]; then
  [ "${AH_TEST_PS_FAIL:-}" != 1 ] || exit 1
  [ -z "${AH_TEST_PS_IDS:-}" ] || printf '%s\n' "$AH_TEST_PS_IDS"
fi
if [ "$1" = inspect ]; then
  [ "${AH_TEST_INSPECT_FAIL:-}" != 1 ] || exit 1
  printf '%s\n' "${AH_TEST_WORKDIRS:-}"
fi
# Like the daemon: a reference named twice fails the second time ("No such image").
if [ "$1 $2" = "image rm" ]; then
  shift 2; [ -z "$(printf '%s\n' "$@" | sort | uniq -d)" ] || exit 1
fi
if [ "$1" = run ]; then
  target="${!#}"; chmod -R u+w "$target" 2>/dev/null; rm -rf -- "$target"
fi
exit 0
EOF
chmod +x "$BIN/docker"
export PATH="$BIN:$PATH"

# seed a throwaway install dir with the paths uninstall.sh may nuke.
seed() {
  local dir="$1"
  rm -rf "$dir"; mkdir -p "$dir"/data "$dir"/certs "$dir"/repo "$dir"/backups
  printf 'services: {}\n' > "$dir/docker-compose.yml"
  printf 'SECRET_KEY=x\n' > "$dir/.env"
  # Beside .env: a restore's leftover, the working copies the scripts write next
  # to it (mktemp .env.ah-XXXXXX, 0600) and the fixed .env.ah-new older versions
  # left, all with the same secrets; .env.example is a runtime file.
  printf 'SECRET_KEY=x\n' > "$dir/.env.restored"
  ENV_COPY=$(mktemp "$dir/.env.ah-XXXXXX"); printf 'SECRET_KEY=x\n' > "$ENV_COPY"
  printf 'SECRET_KEY=x\n' > "$dir/.env.ah-new"
  printf 'SECRET_KEY=\n' > "$dir/.env.example"
  : > "$dir/backups/adminhelper-backup.tar.gz"
}

run_uninstall() {
  local dir="$1"; shift
  : > "$WORK/docker.log"
  ( cd "$dir" && DOCKER_LOG="$WORK/docker.log" COMPOSE_PROJECT_NAME=testproj bash "$UNINSTALL" "$@" )
}

# ── 1. --yes, no flags: volumes/hostdata/.env deleted; backups+images KEPT ────
seed "$WORK/inst1"
run_uninstall "$WORK/inst1" --yes >/dev/null 2>&1
grep -q -- '--volumes' "$WORK/docker.log" && ok "volumes deleted by default (down --volumes)" || bad "volumes not deleted"
grep -q -- '--rmi' "$WORK/docker.log" && bad "images deleted despite no --rmi" || ok "images KEPT by default (no --rmi)"
[ ! -e "$WORK/inst1/data" ] && ok "host data nuked" || bad "host data survived"
[ ! -e "$WORK/inst1/.env" ] && ok ".env nuked" || bad ".env survived"
[ ! -e "$WORK/inst1/.env.restored" ] && ok ".env.restored nuked" || bad ".env.restored survived"
[ ! -e "$ENV_COPY" ] && ok "copy $(basename "$ENV_COPY") nuked" || bad "copy $(basename "$ENV_COPY") survived"
[ ! -e "$WORK/inst1/.env.ah-new" ] && ok "copy .env.ah-new nuked" || bad "copy .env.ah-new survived"
[ -f "$WORK/inst1/.env.example" ] && ok ".env.example KEPT (runtime file)" || bad ".env.example deleted"
[ -e "$WORK/inst1/backups" ] && ok "backups KEPT by default" || bad "backups deleted despite no --purge-backups"

# ── 2. --purge-backups flips the backups default to delete ───────────────────
seed "$WORK/inst2"
run_uninstall "$WORK/inst2" --yes --purge-backups >/dev/null 2>&1
[ ! -e "$WORK/inst2/backups" ] && ok "--purge-backups deletes backups" || bad "backups survived --purge-backups"

# ── 3. --rmi flips the images default to delete ──────────────────────────────
seed "$WORK/inst3"
run_uninstall "$WORK/inst3" --yes --rmi >/dev/null 2>&1
grep -qx 'image rm ahtest-server:1 postgres:18-alpine@sha256:[a]*' "$WORK/docker.log" \
  && ok "--rmi removes the stack's images, each once" || bad "--rmi: image rm $(grep '^image rm' "$WORK/docker.log")"

# ── 4. the label sweep is scoped to THIS project only ────────────────────────
# Every listing that feeds a removal, not just one of them (R-2371).
for sweep in 'ps -aq' 'network ls -q' 'volume ls -q'; do
  calls=$(grep -cE "^$sweep( |$)" "$WORK/docker.log" || true)
  own=$(grep -c "^$sweep --filter label=com.docker.compose.project=testproj$" "$WORK/docker.log" || true)
  [ "$calls" -gt 0 ] && [ "$calls" = "$own" ] \
    && ok "docker $sweep scoped to the project" || bad "docker $sweep: $own of $calls calls project-scoped"
done

# ── 5. a directory named like a copy goes as well, with its content ──────────
seed "$WORK/inst5"
rm -f "$WORK/inst5/.env.ah-new"; mkdir "$WORK/inst5/.env.ah-new"
printf 'SECRET_KEY=x\n' > "$WORK/inst5/.env.ah-new/.env"
run_uninstall "$WORK/inst5" --yes >/dev/null 2>&1
[ ! -e "$WORK/inst5/.env.ah-new" ] && ok "directory .env.ah-new/ with content nuked" || bad "directory .env.ah-new/ survived"

# ── 6. no copy: the pattern matches nothing, and nothing is reported for it ──
seed "$WORK/inst6"
rm -f "$ENV_COPY" "$WORK/inst6/.env.ah-new"
out=$(run_uninstall "$WORK/inst6" --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ ! -e "$WORK/inst6/.env" ]; } && ok "no copy: exit 0, .env nuked" || bad "no copy: exit $rc"
grep -qE 'WARN|entfernt: \.env\.ah-' <<<"$out" \
  && bad "no copy: reported $(grep -E 'WARN|entfernt: \.env\.ah-' <<<"$out")" || ok "no copy: nothing reported for the pattern"

# ── 7. "no" to the secrets question: .env and its copies stay ────────────────
# The questions read from the terminal, so the run gets a pseudo-terminal from
# script (util-linux). The answers wait in a FIFO this test holds open: script
# never sees an EOF, and no process outlives the test. Exit 0 with the closing
# summary proves the answers arrived; a failed read aborts the run with exit 1.
TTY_SKIP=""
if ! command -v script >/dev/null 2>&1; then
  TTY_SKIP="test 7 (no to the secrets question) needs script from util-linux, this system has none"
  echo "  SKIP $TTY_SKIP"
else
  mkfifo "$WORK/tty-in"; exec {TTY_IN}<>"$WORK/tty-in"
  # uninstall.sh in dir $1 on that terminal; prints the output without the terminal's \r.
  on_tty() {
    : > "$WORK/docker.log"
    ( cd "$1" && DOCKER_LOG="$WORK/docker.log" COMPOSE_PROJECT_NAME=testproj SHELL="$BASH" \
        timeout 60 script -qec "$(printf '%q ' bash "$UNINSTALL")" /dev/null <&"$TTY_IN" ) | tr -d '\r'
    return "${PIPESTATUS[0]}"
  }
  seed "$WORK/inst7"
  # 1) stop the stack: yes; 2) volumes, 3) host data, 4) secrets, 5) backups, 6) images: no
  printf 'j\nn\nn\nn\nn\nn\n' >&"$TTY_IN"
  out=$(on_tty "$WORK/inst7" 2>&1); rc=$?
  if [ $rc -eq 0 ] && grep -q 'Deinstallation abgeschlossen' <<<"$out"; then
    ok "no to secrets: exit 0, run completed"
  else
    echo "$out" | sed 's/^/    │ /'; bad "no to secrets: exit $rc (124: waited for an answer)"
  fi
  [ -d "$WORK/inst7/data" ] && ok "no to secrets: host data kept (answers taken in order)" || bad "no to secrets: host data deleted"
  { [ -f "$WORK/inst7/.env" ] && [ -f "$WORK/inst7/.env.restored" ]; } \
    && ok "no to secrets: .env and .env.restored kept" || bad "no to secrets: .env or .env.restored deleted"
  { [ -f "$ENV_COPY" ] && [ -f "$WORK/inst7/.env.ah-new" ]; } \
    && ok "no to secrets: copies kept" || bad "no to secrets: a copy deleted"
fi

# ── 7b. containers of the project in another directory: abort, nothing removed ──
# A directory of the same name elsewhere shares the project name (R-2103); its containers
# name that directory in their working_dir label, as install.sh --reset checks.
foreign_case() {  # <name> <expected message> <env assignments...>
  local name="$1" want="$2"; shift 2
  seed "$WORK/inst7b"
  : > "$WORK/docker.log"
  out=$(cd "$WORK/inst7b" && env DOCKER_LOG="$WORK/docker.log" COMPOSE_PROJECT_NAME=testproj "$@" \
        bash "$UNINSTALL" --yes </dev/null 2>&1); rc=$?
  if [ $rc -eq 1 ] && grep -qF -- "$want" <<<"$out" && [ -e "$WORK/inst7b/data" ] && [ -f "$WORK/inst7b/.env" ] \
     && ! grep -qE '^(compose down|rm |volume rm|network rm|run )' "$WORK/docker.log"; then
    ok "$name: exit 1, nothing removed"
  else
    echo "$out" | sed 's/^/    │ /'; bad "$name: exit $rc, docker: $(grep -vE '^(compose (config|ps|version)|inspect)' "$WORK/docker.log" | tr '\n' ';')"
  fi
}
foreign_case "other directory" "belongs to another directory: /srv/other/inst7b" \
  AH_TEST_PS_IDS=$'c1\nc2' AH_TEST_WORKDIRS=$'dir=/srv/other/inst7b\ndir=/srv/other/inst7b'
foreign_case "no working_dir label" "(no working_dir label)" AH_TEST_PS_IDS=c1 AH_TEST_WORKDIRS=dir=
foreign_case "inspect fails" "cannot inspect the containers" AH_TEST_PS_IDS=c1 AH_TEST_INSPECT_FAIL=1
foreign_case "listing fails" "cannot list the containers" AH_TEST_PS_FAIL=1
# A broken compose file: the project name falls back to the directory name, the very case
# of a namesake directory; its containers are found by label all the same.
foreign_case "compose config fails" "compose project 'inst7b' belongs to another directory: /srv/other/inst7b" \
  COMPOSE_PROJECT_NAME= AH_TEST_CONFIG_FAIL=1 AH_TEST_PS_IDS=c1 AH_TEST_WORKDIRS=dir=/srv/other/inst7b
# Its own containers (label = this directory, even through a symlinked path) go on as before.
seed "$WORK/inst7c"; ln -sfn "$WORK/inst7c" "$WORK/inst7c-link"
: > "$WORK/docker.log"
out=$(cd "$WORK/inst7c-link" && DOCKER_LOG="$WORK/docker.log" COMPOSE_PROJECT_NAME=testproj \
      AH_TEST_PS_IDS=$'c1\nc2' AH_TEST_WORKDIRS="dir=$(cd "$WORK/inst7c" && pwd -P)"$'\n'"dir=$(cd "$WORK/inst7c" && pwd -P)" \
      bash "$UNINSTALL" --yes </dev/null 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ ! -e "$WORK/inst7c/data" ] && grep -q '2 Container' <<<"$out"; } \
  && ok "own containers: uninstalled, 2 containers counted" || { echo "$out" | sed 's/^/    │ /'; bad "own containers: exit $rc"; }

# ── 8. the project name comes from docker compose config ────────────────────
# (a) COMPOSE_PROJECT_NAME only in the .env (compose names ah-prod): the sweep hits it
seed "$WORK/inst8a"; : > "$WORK/docker.log"
out=$(cd "$WORK/inst8a" && env -u COMPOSE_PROJECT_NAME DOCKER_LOG="$WORK/docker.log" AH_TEST_PROJECT=ah-prod bash "$UNINSTALL" --yes 2>&1)
{ grep -q 'label=com.docker.compose.project=ah-prod' "$WORK/docker.log" && grep -q 'Compose-Projekt: ah-prod' <<<"$out"; } \
  && ok "project name from compose config: the label sweep hits ah-prod" \
  || bad "project from compose config: $(grep -o 'label=[^ ]*' "$WORK/docker.log" | sort -u | tr '\n' ' ')"
# (b) compose config fails: the directory name, as before
seed "$WORK/inst8b"; : > "$WORK/docker.log"
(cd "$WORK/inst8b" && env -u COMPOSE_PROJECT_NAME DOCKER_LOG="$WORK/docker.log" AH_TEST_PROJECT=ah-prod AH_TEST_CONFIG_FAIL=1 bash "$UNINSTALL" --yes >/dev/null 2>&1)
{ grep -q 'label=com.docker.compose.project=inst8b' "$WORK/docker.log" && ! grep -q 'project=ah-prod' "$WORK/docker.log"; } \
  && ok "compose config fails: the label comes from the directory name" \
  || bad "config fails: $(grep -o 'label=[^ ]*' "$WORK/docker.log" | sort -u | tr '\n' ' ')"

# ── 9. paths the host cannot remove go through the pinned postgres image ────
# A read-only directory inside data/ stands in for the files of uid 10001 (R-2102).
seed_locked() {
  seed "$1"; mkdir -p "$1/data/pg"; : > "$1/data/pg/f"; chmod 555 "$1/data/pg"
}
seed_locked "$WORK/inst9"
out=$(run_uninstall "$WORK/inst9" --yes 2>&1)
run_line=$(grep '^run ' "$WORK/docker.log" | grep -- ' data$' || true)
{ [ ! -e "$WORK/inst9/data" ] && grep -q -- '--network none' <<<"$run_line" \
  && grep -q 'postgres:18-alpine@sha256:' <<<"$run_line" && ! grep -q 'alpine rm' "$WORK/docker.log"; } \
  && ok "locked data removed by the pinned postgres image without network" \
  || bad "helper container: data=$([ -e "$WORK/inst9/data" ] && echo kept || echo gone) run=[$run_line]"
# (b) no digest pin: no container at all, the warning names the path
seed_locked "$WORK/inst9b"
out=$(AH_TEST_PG_IMAGE=postgres:18-alpine run_uninstall "$WORK/inst9b" --yes 2>&1)
{ ! grep -q '^run ' "$WORK/docker.log" && [ -e "$WORK/inst9b/data/pg/f" ] \
  && grep -q "konnte 'data' nicht vollständig entfernen" <<<"$out"; } \
  && ok "image without a digest pin: no container, the path is reported" \
  || bad "unpinned image: $(grep '^run ' "$WORK/docker.log" | head -1)"
chmod -R u+w "$WORK/inst9b"
# (c) with --rmi the images go after the host data: removed first, docker run would pull the
# helper image from the registry again.
seed_locked "$WORK/inst9c"
out=$(run_uninstall "$WORK/inst9c" --yes --rmi 2>&1)
run_at=$(grep -n '^run ' "$WORK/docker.log" | head -1 | cut -d: -f1)
rm_at=$(grep -n '^image rm ' "$WORK/docker.log" | head -1 | cut -d: -f1)
{ [ ! -e "$WORK/inst9c/data" ] && [ -n "$run_at" ] && [ -n "$rm_at" ] && [ "$run_at" -lt "$rm_at" ] \
  && ! grep -q -- '--rmi' "$WORK/docker.log" && ! grep -q 'Docker-Images nicht' <<<"$out"; } \
  && ok "--rmi: the images go after the helper container" \
  || bad "--rmi order: run at ${run_at:-none}, image rm at ${rm_at:-none}"

echo
echo "──────────────────────────────────────────"
echo "  uninstall_test: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ] || exit 1
[ -z "$TTY_SKIP" ] || { echo "SKIP: $TTY_SKIP"; exit 75; }
