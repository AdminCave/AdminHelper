#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# install_test.sh — hermetic sandbox test for scripts/install.sh.
#
# Serves a fake "GitHub release" over file:// (AH_API_BASE / AH_DL_BASE) so
# install.sh's OWN bootstrap + curl/minisign/checksum/extract logic runs unchanged
# — install.sh carries its own copy of that logic (separate from update.sh), so this
# guards against the two silently drifting (audit 6.8). `docker` is stubbed so no
# real stack is touched. Covers: signed-bundle bootstrap + .env pinning, the
# fail-closed abort when a release tag has no bundle (audit 3.29), tamper detection,
# an .env write that hits a full disk (R-0496), an .env with bytes outside UTF-8
# or a NUL byte (R-0530), a read-only .env with a terminal on stdin (R-0538), and
# the admin password from --admin-password-file, the abort over an existing
# installation and --reset only after the project name typed on a terminal (R-0665).
#
# Run: bash scripts/tests/install_test.sh   (needs bash, curl with file://, coreutils, minisign,
#      the locale C.UTF-8: without it test 6 cannot run, and the test ends with 75;
#      script from util-linux and a user that file rights bind: as root or without
#      script test 7 cannot run, without script test 11 neither, and the test ends
#      with 75 as well)

# ok()/bad() never fail, so `cond && ok || bad` is deliberate (not if-then-else).
# shellcheck disable=SC2015,SC2001
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
REAL_INSTALL="$REPO_ROOT/scripts/install.sh"
REPO="AdminCave/AdminHelper"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Throwaway signing key so install.sh's armed verification runs end to end.
# Without minisign this used to neutralize the pinned key and skip the tamper
# test — green without ever exercising the signature path. SKIP (75) instead:
# not verified is not verified (CLAUDE.md, .claude/rules/testing.md).
command -v minisign >/dev/null 2>&1 \
  && minisign -G -W -p "$WORK/test.pub" -s "$WORK/test.key" >/dev/null 2>&1 \
  || { echo "SKIP: minisign missing or unusable — the signature path cannot be verified"; exit 75; }
TEST_PUBKEY=$(sed -n '2p' "$WORK/test.pub")

# docker stub: readiness probe healthy, mint-enroll-token emits a token, all else ok.
# create-admin takes the password on stdin, like the real `docker compose exec -T`:
# a stub that exits without reading kills install.sh's printf with SIGPIPE now and
# then (exit 141 under pipefail). Only that branch reads — in the default branch
# `cat` would hang on an inherited stdin. AH_TEST_DOCKER_LOG records every call,
# one per line; AH_TEST_DOCKER_ENV the ADMIN_PASSWORD each call inherited.
# The compose project is AH_TEST_PROJECT (default ahtest), its volume keys
# AH_TEST_VOLUME_KEYS, its containers AH_TEST_CONTAINERS (default none), the
# volumes that exist AH_TEST_VOLUMES (space-separated, default none).
# `compose down -v` in the call log removes containers and volumes, and
# `volume rm <name>` that volume, unless AH_TEST_DOWN_KEEPS=1. AH_TEST_CONFIG_FAIL=1 / AH_TEST_PS_FAIL=1 make compose
# config / compose ps fail. docker inspect names AH_TEST_WORKDIR (unset: the
# current directory; empty: no label) as the directory of every container.
# compose up --help offers --wait and --wait-timeout unless AH_TEST_NO_WAIT=1;
# compose up fails with AH_TEST_UP_FAIL=1; compose logs names a refused Postgres
# password with AH_TEST_PG_AUTH=1. compose config fails like compose on a .env line
# whose key holds a space, and quotes that line.
BIN="$WORK/bin"; mkdir -p "$BIN"
cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
[ -z "${AH_TEST_DOCKER_LOG:-}" ] || printf '%s\n' "$*" >> "$AH_TEST_DOCKER_LOG"
[ -z "${AH_TEST_DOCKER_ENV:-}" ] || printf '%s\n' "${ADMIN_PASSWORD-<unset>}" >> "$AH_TEST_DOCKER_ENV"
gone() { [ "${AH_TEST_DOWN_KEEPS:-}" != 1 ] && [ -n "${AH_TEST_DOCKER_LOG:-}" ] && grep -qx 'compose down -v' "$AH_TEST_DOCKER_LOG"; }
removed() { [ "${AH_TEST_DOWN_KEEPS:-}" != 1 ] && [ -n "${AH_TEST_DOCKER_LOG:-}" ] && grep -qxF "volume rm $1" "$AH_TEST_DOCKER_LOG"; }
case "$*" in
  *create_connection*) exit 0 ;;
  *mint-enroll-token*) echo "TESTENROLLTOKEN"; exit 0 ;;
  *logs*) [ "${AH_TEST_PG_AUTH:-}" != 1 ] || echo 'FATAL:  password authentication failed for user "adminhelper"'; exit 0 ;;
  "compose up --help")
    echo 'Usage:  docker compose up [OPTIONS] [SERVICE...]'; echo '  -d, --detach   Detached mode'
    [ "${AH_TEST_NO_WAIT:-}" = 1 ] || { echo '      --wait   Wait for services to be running|healthy'; echo '      --wait-timeout int   Maximum duration in seconds'; }
    exit 0 ;;
  "compose up "*) [ "${AH_TEST_UP_FAIL:-}" != 1 ] || { echo 'container adminhelper-server-1 is unhealthy' >&2; exit 1; }; exit 0 ;;
  "compose version --short") echo 2.16.0; exit 0 ;;
  *create-admin*) cat > "$STUB_ADMIN_STDIN"; exit 0 ;;
  "compose config --images postgres") echo "postgres:18-alpine@sha256:0000"; exit 0 ;;
  # backups/pg/ for pg-backup and the move of older dumps (R-1841): the stub runs the same
  # script on the host directory the -v maps to /b, as this user instead of the ids the
  # call names, which it logs with the mode.
  "run --rm --network none -v "*":/b --entrypoint sh "*)
    [ -z "${AH_TEST_PGDIR_LOG:-}" ] || printf '%s %s\n' "${14}" "${15}" >> "$AH_TEST_PGDIR_LOG"
    exec sh -c "${11}" sh "${6%:/b}" "$(id -u):$(id -g)" "${15}" ;;
  "compose config"*)
    [ "${AH_TEST_CONFIG_FAIL:-}" != 1 ] || { printf 'compose config failed in the stub\e]0;title\a\n' >&2; exit 1; }
    # Like compose, a key with a space ends the call with the line quoted.
    bad=$(grep -nE '^[^#=:]* [^#=:]*$' .env 2>/dev/null | head -n 1)
    [ -z "$bad" ] || { echo "failed to read .env: line ${bad%%:*}: key cannot contain a space: ${bad#*:}" >&2; exit 1; }
    echo "name: ${AH_TEST_PROJECT:-ahtest}"; echo "services: {}"; echo "volumes:"
    for k in ${AH_TEST_VOLUME_KEYS:-ca-pki gateway-certs postgres18-data}; do
      echo "  $k:"; echo "    name: ${AH_TEST_PROJECT:-ahtest}_$k"
    done
    exit 0 ;;
  "compose ps --all --quiet")
    [ "${AH_TEST_PS_FAIL:-}" != 1 ] || { printf 'compose ps failed in the stub\e]0;title\a\n' >&2; exit 1; }
    gone || [ -z "${AH_TEST_CONTAINERS:-}" ] || echo "$AH_TEST_CONTAINERS"; exit 0 ;;
  "inspect --format "*)
    shift 3; for _ in "$@"; do echo "dir=${AH_TEST_WORKDIR-$PWD}"; done; exit 0 ;;
  "volume inspect "*)
    gone || removed "$3" || for v in ${AH_TEST_VOLUMES:-}; do [ "$v" != "$3" ] || exit 0; done
    echo "Error: No such volume: $3" >&2; exit 1 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$BIN/docker"
# grep wrapper: real grep for everything, except that AH_TEST_GREP_ENOSPC=1 sends
# upsert_env's filter of the DOMAIN line to /dev/full (a real ENOSPC).
AH_TEST_REAL_GREP=$(command -v grep); export AH_TEST_REAL_GREP
cat > "$BIN/grep" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *"-vE ^#?[[:space:]]*DOMAIN="*)
    [ "${AH_TEST_GREP_ENOSPC:-}" != 1 ] || exec "$AH_TEST_REAL_GREP" "$@" > /dev/full ;;
esac
exec "$AH_TEST_REAL_GREP" "$@"
EOF
chmod +x "$BIN/grep"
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
export PATH="$BIN:$PATH" STUB_ADMIN_STDIN="$WORK/admin.stdin"

# install.sh copy pinned to the test key, used as the runner.
INSTALL="$WORK/install.sh"
cp "$REAL_INSTALL" "$INSTALL"
sed -i "s|^MINISIGN_PUBKEY=.*|MINISIGN_PUBKEY=\"$TEST_PUBKEY\"|" "$INSTALL"

# the runtime files a release ships (compose + .env.example + ops scripts).
SRC="$WORK/src"; mkdir -p "$SRC/scripts"
printf 'services: {}\n' > "$SRC/docker-compose.yml"
# CA_ROOT_PASSPHRASE= as in the real template: init-secrets fills it or leaves it empty (R-2014).
printf 'DOMAIN=localhost\nSECRET_KEY=\nPOSTGRES_PASSWORD=\nCA_ROOT_PASSPHRASE=\n' > "$SRC/.env.example"
for s in pg-backup update backup restore uninstall diagnostics; do
  printf '#!/usr/bin/env bash\nexit 0\n' > "$SRC/scripts/$s.sh"
done
# init-secrets writes the root passphrase as a fresh install does when the test asks for it.
printf '#!/usr/bin/env bash\n[ -z "${STUB_CA_PASS:-}" ] || printf "CA_ROOT_PASSPHRASE=%%s\\n" "$STUB_CA_PASS" >> .env\nexit 0\n' \
  > "$SRC/scripts/init-secrets.sh"
chmod +x "$SRC"/scripts/*.sh

DL="$WORK/dl"; API="$WORK/api"
# publish a release fixture. tamper=1: corrupt SHA256SUMS AFTER signing, so the
# minisign signature no longer matches (signature-verification failure path).
make_release() {
  local ver="$1" tamper="${2:-0}" images="${3:-}"
  local tag="v$ver" assetdir="$DL/$REPO/releases/download/v$ver"
  mkdir -p "$assetdir" "$API/repos/$REPO/releases"
  local stage; stage=$(mktemp -d)
  mkdir -p "$stage/scripts"
  cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$stage/"
  cp "$SRC"/scripts/*.sh "$stage/scripts/"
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
  [ "$tamper" = 1 ] && printf '%064d  adminhelper-runtime-%s.tar.gz\n' 0 "$tag" > "$assetdir/SHA256SUMS"
  printf '{"tag_name": "%s", "prerelease": false, "draft": false}\n' "$tag" \
    > "$API/repos/$REPO/releases/latest"
  rm -rf "$stage"
}

export AH_API_BASE="file://$API" AH_DL_BASE="file://$DL"
run_install() { ( cd "$WORK" && bash "$INSTALL" "$@" ) ; }

# ── 1. signed-bundle bootstrap: extract + verify + .env pinning ──────────────
make_release 0.34.0
INST="$WORK/inst1"
out=$(AH_TEST_PGDIR_LOG="$WORK/pgdir1.log" run_install --ref v0.34.0 --dir "$INST" --domain test.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -eq 0 ] && ok "signed bootstrap exit 0" || bad "bootstrap exit $rc"
[ -f "$INST/docker-compose.yml" ] && ok "runtime files extracted" || bad "no compose extracted"
grep -q '^DOMAIN=test.example' "$INST/.env" && ok "DOMAIN written to .env" || bad "DOMAIN not in .env"
grep -q 'server:0.34.0' "$INST/.env" && ok "images pinned to ref" || bad "images not pinned to ref"
grep -qx 'FRPS_IMAGE=ghcr.io/admincave/adminhelper/frps:0.34.0' "$INST/.env" \
  && ok "frps image pinned to ref" || bad "frps image not pinned to ref"
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = sikrit123 ] \
  && ok "admin password reached create-admin on stdin" || bad "create-admin got no password on stdin"
[ "$(stat -c %a "$INST/backups" 2>/dev/null)" = 700 ] \
  && ok "install creates backups/ owner-only (0700)" || bad "backups/: mode $(stat -c %a "$INST/backups" 2>/dev/null || echo missing)"
# backups/pg/ for pg-backup before the stack starts (R-1841): owner-only, for the
# image's postgres, which the call names.
{ [ "$(stat -c %a "$INST/backups/pg" 2>/dev/null)" = 700 ] && [ "$(cat "$WORK/pgdir1.log" 2>/dev/null)" = "70:70 create" ]; } \
  && ok "install creates backups/pg/ (0700) for the uid of postgres" \
  || bad "backups/pg/: mode $(stat -c %a "$INST/backups/pg" 2>/dev/null || echo missing) log=$(cat "$WORK/pgdir1.log" 2>/dev/null)"
# The summary names the desktop button by its German label, folded to ae/oe/ue like
# the rest of install.sh's output. The label comes from the desktop's dictionary, so
# a rename there turns this red instead of the two drifting apart (R-0242).
label=$(grep -m1 "'login.enroll.switch'" "$REPO_ROOT/apps/desktop/ui/src/lib/i18n/dictionaries.ts" \
  | cut -d"'" -f4 | sed 's/ä/ae/g; s/ö/oe/g; s/ü/ue/g; s/Ä/Ae/g; s/Ö/Oe/g; s/Ü/Ue/g; s/ß/ss/g')
[ -n "$label" ] && ok "desktop button label read: $label" || bad "no login.enroll.switch label in dictionaries.ts"
{ [ -n "$label" ] && grep -qF "\"$label\"" <<<"$out"; } \
  && ok "summary names the desktop button" || bad "summary does not name the desktop button \"$label\""

# The list of the shipped paths for update.sh (R-2224): every file of the manifest, no ./.
{ grep -qx 'docker-compose.yml' "$INST/.shipped-paths" && grep -qx 'scripts/update.sh' "$INST/.shipped-paths" \
    && ! grep -q '^\./' "$INST/.shipped-paths" && [ ! -e "$INST/MANIFEST.sha256" ] \
    && [ "$(grep -c '' "$INST/.shipped-paths")" = "$(cd "$INST" && find docker-compose.yml .env.example scripts -type f | grep -c '')" ]; } \
  && ok "install writes the paths the bundle shipped to .shipped-paths" \
  || bad ".shipped-paths: $(tr '\n' ' ' < "$INST/.shipped-paths" 2>/dev/null || echo missing)"

# Without a root passphrase in .env the summary has nothing to say about it (R-2014).
! grep -q 'PKI-Root:' <<<"$out" \
  && ok "summary without a root passphrase in .env leaves the PKI note out" || bad "PKI note shown without a root passphrase in .env"

# ── 1a. a root passphrase left in .env: the summary says how to take it out (R-2014) ──
INST="$WORK/inst1a"; capass="ca-pass-of-the-install-test-0123456789"
out=$(STUB_CA_PASS="$capass" run_install --ref v0.34.0 --dir "$INST" --domain test.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
[ $rc -eq 0 ] && grep -qx "CA_ROOT_PASSPHRASE=$capass" "$INST/.env" \
  && ok "install with a root passphrase in .env: exit 0" || bad "install with a root passphrase: exit $rc"
{ grep -q 'PKI-Root:       CA_ROOT_PASSPHRASE steht noch in .env' <<<"$out" \
  && grep -q 'docker compose up -d  ausfuehren' <<<"$out"; } \
  && ok "summary names the steps for the root passphrase" || bad "summary has no PKI note: $(grep -c PKI <<<"$out")"
! grep -qF "$capass" <<<"$out" \
  && ok "summary does not print the root passphrase" || bad "root passphrase in the output"
# An empty value in quotes is empty for compose too: no note (the last line counts).
INST="$WORK/inst1b"
out=$(STUB_CA_PASS='""' run_install --ref v0.34.0 --dir "$INST" --domain test.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -qx 'CA_ROOT_PASSPHRASE=""' "$INST/.env" && ! grep -q 'PKI-Root:' <<<"$out"; } \
  && ok "an empty quoted root passphrase leaves the PKI note out" || bad "quoted empty passphrase: exit $rc, note $(grep -c 'PKI-Root:' <<<"$out")"

# ── 1b. the bundle and RUNTIME_FILES carry the same ops scripts (R-1713) ─────
# The ops docs point to scripts/pg-restore.sh; a script missing from the bundle never
# reaches a host, one missing from RUNTIME_FILES not a pre-bundle install.
bundle=$(sed -n '/^ *cp scripts\/install.sh/,/stage\/scripts\//p' "$REPO_ROOT/.github/workflows/release.yml" \
  | grep -oE 'scripts/[a-z0-9-]+\.sh' | grep -vx 'scripts/install.sh' | sort | tr '\n' ' ')
runtime=$(sed -n 's/^RUNTIME_FILES="\(.*\)"$/\1/p' "$INSTALL" | tr ' ' '\n' | grep '^scripts/' | sort | tr '\n' ' ')
{ [ -n "$bundle" ] && [ "$bundle" = "$runtime" ] && grep -q 'scripts/pg-restore.sh' <<<"$bundle"; } \
  && ok "release bundle and RUNTIME_FILES ship the same ops scripts, pg-restore.sh included" \
  || bad "bundle [$bundle] vs RUNTIME_FILES [$runtime]"

# ── 2. fail-closed: a release tag with no bundle asset must abort, not raw-fetch
INST="$WORK/inst2"
out=$(run_install --ref v9.9.9 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Kein verifiziertes Runtime-Bundle' <<<"$out"; } \
  && ok "missing bundle aborts (fail-closed, 3.29)" || bad "missing bundle did not abort: rc=$rc"
[ ! -f "$INST/docker-compose.yml" ] && ok "no runtime files placed on abort" || bad "files placed despite abort"

# ── 3. tamper: SHA256SUMS corrupted after signing → signature check fails ─────
make_release 0.35.0 1
INST="$WORK/inst3"
out=$(run_install --ref v0.35.0 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Release-Signatur ungueltig' <<<"$out"; } \
  && ok "tampered SHA256SUMS aborts on the signature" || bad "tamper not caught by the signature: rc=$rc"
[ ! -f "$INST/docker-compose.yml" ] && ok "no runtime files placed after the signature failure" || bad "files placed despite the signature failure"

# ── 3.2 tarball changed after signing: the signature holds, the checksum aborts ─
make_release 0.35.1 0
printf 'x' >> "$DL/$REPO/releases/download/v0.35.1/adminhelper-runtime-v0.35.1.tar.gz"
INST="$WORK/inst3d"
out=$(run_install --ref v0.35.1 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'Release-Signatur verifiziert' <<<"$out" && grep -q 'Bundle-Checksumme stimmt nicht' <<<"$out"; } \
  && ok "tampered tarball aborts on the checksum after a valid signature" || bad "tarball tamper not caught by the checksum: rc=$rc"
[ ! -f "$INST/docker-compose.yml" ] && ok "no runtime files placed after the checksum failure" || bad "files placed despite the checksum failure"

# ── 3.3 no --ref: the version comes from releases/latest, and the pin follows it ─
make_release 0.37.0 0
INST="$WORK/inst3e"
out=$(run_install --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Ermittle das neueste Release' <<<"$out" && grep -q 'server:0.37.0' "$INST/.env" 2>/dev/null; } \
  && ok "no --ref resolves releases/latest and pins its version" || bad "latest not resolved or not pinned: rc=$rc"

# ── 3.4 a branch ref is fetched file by file, unsigned, by raw_fetch ─────────
# The runtime list comes from install.sh itself, so a file added there is fetched here too.
RAW="$WORK/raw"
for f in $(sed -n 's/^RUNTIME_FILES="\(.*\)"$/\1/p' "$INSTALL"); do
  mkdir -p "$RAW/devbranch/$(dirname "$f")"
  case "$f" in
    docker-compose.yml|.env.example) cp "$SRC/$f" "$RAW/devbranch/$f" ;;
    *) printf '#!/usr/bin/env bash\nexit 0\n' > "$RAW/devbranch/$f" ;;
  esac
done
INST="$WORK/inst3f"
out=$(AH_RAW_BASE="file://$RAW" run_install --ref devbranch --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q 'Lade Laufzeit-Dateien (ref devbranch)' <<<"$out" && ! grep -q 'Release-Signatur' <<<"$out" \
  && [ -f "$INST/docker-compose.yml" ] && [ -f "$INST/scripts/pg-restore.sh" ]; } \
  && ok "branch ref goes through raw_fetch, unsigned" || bad "branch ref not fetched file by file: rc=$rc"

# ── 3.5 a releases/latest tag outside vX.Y.Z aborts, it never reaches raw_fetch (R-1980) ─
# RAW serves devbranch: without the check the install would succeed unsigned.
printf '{"tag_name": "devbranch", "prerelease": false, "draft": false}\n' > "$API/repos/$REPO/releases/latest"
INST="$WORK/inst3g"
out=$(AH_RAW_BASE="file://$RAW" run_install --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'is not a release tag vX.Y.Z' <<<"$out" && ! grep -q 'Lade Laufzeit-Dateien' <<<"$out" \
  && [ ! -f "$INST/docker-compose.yml" ]; } \
  && ok "a latest tag outside vX.Y.Z aborts before any file is fetched" || bad "non-release latest tag not rejected: rc=$rc"

# ── 3.6 the bundle is unpacked with --no-same-owner (R-1979) ─────────────────
# As root, tar keeps the owners recorded in the archive; the flag makes them the installing user.
# A tar wrapper logs every call; as a test user the flag changes nothing visible.
TARLOG="$WORK/tar.log"; TARBIN="$WORK/tarbin"; mkdir -p "$TARBIN"; : > "$TARLOG"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nexec %s "$@"\n' "$TARLOG" "$(command -v tar)" > "$TARBIN/tar"
chmod +x "$TARBIN/tar"
make_release 0.37.0 0
# An agent-repo asset next to the bundle, so fetch_repo_into unpacks too (signed again).
ASSETDIR="$DL/$REPO/releases/download/v0.37.0"
mkdir -p "$WORK/repostage/dists"; printf 'repo-marker-0.37.0\n' > "$WORK/repostage/dists/Release"
tar czf "$ASSETDIR/adminhelper-agent-repo-v0.37.0.tar.gz" -C "$WORK/repostage" .
( cd "$ASSETDIR" && sha256sum "adminhelper-agent-repo-v0.37.0.tar.gz" >> SHA256SUMS )
minisign -S -s "$WORK/test.key" -m "$ASSETDIR/SHA256SUMS" \
  -x "$ASSETDIR/SHA256SUMS.minisig" </dev/null >/dev/null 2>&1 \
  || { echo "FATAL: minisign cannot sign the agent-repo fixture"; exit 1; }
INST="$WORK/inst3h"
out=$(PATH="$TARBIN:$PATH" run_install --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
nb=$(grep -c '^xzf .*adminhelper-runtime-v0.37.0.tar.gz .*--no-same-owner' "$TARLOG")
nr=$(grep -c '^xzf .*adminhelper-agent-repo-v0.37.0.tar.gz .*--no-same-owner' "$TARLOG")
nx=$(grep -c '^xzf ' "$TARLOG")
{ [ $rc -eq 0 ] && [ "$nb" -ge 1 ] && [ "$nr" -ge 1 ] && [ "$nx" = $((nb + nr)) ] \
  && grep -q 'repo-marker-0.37.0' "$INST/repo/dists/Release" 2>/dev/null; } \
  && ok "bundle and agent repo of the install unpacked with --no-same-owner" || bad "unpack without --no-same-owner: rc=$rc bundle=$nb repo=$nr all=$nx"

# ── 3b. IMAGES in the bundle: pins with the digest, a bad file aborts (R-0460) ─
# images_for <ver> — a valid IMAGES file for <ver>, image n gets digest 000…0n.
images_for() {
  local i=1 k
  for k in SERVER:server GATEWAY:gateway FRPS:frps CA_ISSUER:ca-issuer MONITORING:monitoring; do
    printf '%s_IMAGE=ghcr.io/admincave/adminhelper/%s:%s@sha256:%064d\n' "${k%%:*}" "${k#*:}" "$1" "$i"
    i=$((i + 1))
  done
}
make_release 0.36.0 0 "$(images_for 0.36.0)"
INST="$WORK/inst3b"
out=$(run_install --ref v0.36.0 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
n=0
while IFS= read -r want; do
  [ "$(LC_ALL=C grep -a -c -x -F "$want" "$INST/.env" 2>/dev/null)" = 1 ] && n=$((n + 1))
done <<< "$(images_for 0.36.0)"
{ [ $rc -eq 0 ] && [ "$n" = 5 ] && [ "$(grep -c '_IMAGE=' "$INST/.env")" = 5 ]; } \
  && ok "a bundle with IMAGES pins tag and digest of all five images" \
  || { echo "$out" | sed 's/^/    │ /'; bad "IMAGES pins: rc=$rc, $n of 5 lines"; }
[ ! -e "$INST/IMAGES" ] && ok "install leaves no IMAGES in the install directory" \
  || bad "install left IMAGES in the install directory"

# ── 3c. restart after an aborted attempt keeps the release's pins (R-1712) ────
# The first attempt dies at compose up; the restart from the directory has no --ref
# and must still pin the bundle's version and digests, not fall to :latest.
INST="$WORK/inst3c"
out=$(AH_TEST_UP_FAIL=1 run_install --ref v0.36.0 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && [ -f "$INST/VERSION" ] && [ -f "$INST/IMAGES" ]; } \
  && ok "an aborted attempt leaves VERSION and IMAGES for the restart" \
  || { echo "$out" | sed 's/^/    │ /'; bad "aborted attempt: rc=$rc, VERSION/IMAGES missing"; }
sed -i '/_IMAGE=/d' "$INST/.env"
# The release bundle carries install.sh (release.yml); this fixture's sources do not.
cp "$INSTALL" "$INST/scripts/install.sh"
out=$( (cd "$INST" && bash ./scripts/install.sh --domain t --admin-password sikrit123 --yes) 2>&1); rc=$?
n=0
while IFS= read -r want; do
  [ "$(LC_ALL=C grep -a -c -x -F "$want" "$INST/.env" 2>/dev/null)" = 1 ] && n=$((n + 1))
done <<< "$(images_for 0.36.0)"
{ [ $rc -eq 0 ] && [ "$n" = 5 ]; } \
  && ok "the restart from the directory pins tag and digest of the aborted release" \
  || { echo "$out" | sed 's/^/    │ /'; bad "restart pins: rc=$rc, $n of 5 lines"; }
{ [ ! -e "$INST/VERSION" ] && [ ! -e "$INST/IMAGES" ]; } \
  && ok "the successful restart removes VERSION and IMAGES" || bad "VERSION/IMAGES left after success"
# A VERSION that is no release tag, or an IMAGES that fails the bundle's check, stops
# the restart before .env changes; it never falls back to :latest or to the tag alone.
for defect in version images; do
  INST="$WORK/inst3c-$defect"
  out=$(AH_TEST_UP_FAIL=1 run_install --ref v0.36.0 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1)
  cp "$INSTALL" "$INST/scripts/install.sh"
  case $defect in
    version) printf 'latest\n' > "$INST/VERSION"; want='VERSION in .* is not a release tag' ;;
    images)  sed -i '1d' "$INST/IMAGES"; want='IMAGES file in .* is invalid' ;;
  esac
  before=$(sha256sum < "$INST/.env")
  out=$( (cd "$INST" && bash ./scripts/install.sh --domain t --admin-password sikrit123 --yes) 2>&1); rc=$?
  { [ $rc -ne 0 ] && grep -qE "$want" <<<"$out" && [ "$(sha256sum < "$INST/.env")" = "$before" ]; } \
    && ok "restart with a bad $defect file stops before .env changes" \
    || { echo "$out" | sed 's/^/    │ /'; bad "bad $defect on restart: rc=$rc"; }
done
# A present file applies: each defect aborts before .env, never falls back to the tag.
good=$(images_for 0.36.0)
bad_images() {
  case $1 in
    version)   images_for 0.36.1 ;;
    repo)      sed 's|ghcr.io/admincave/|ghcr.io/other/|' <<<"$good" ;;
    swapped)   sed 's|^SERVER_IMAGE=ghcr.io/admincave/adminhelper/server:|SERVER_IMAGE=ghcr.io/admincave/adminhelper/gateway:|' <<<"$good" ;;
    four)      sed '/^MONITORING_IMAGE=/d' <<<"$good" ;;
    six)       printf '%s\nEXTRA=1\n' "$good" ;;
    duplicate) sed 's/^MONITORING_IMAGE=.*/SERVER_IMAGE=ghcr.io\/admincave\/adminhelper\/server:0.36.0@sha256:'"$(printf '%064d' 1)"'/' <<<"$good" ;;
    short)     sed 's/^\(GATEWAY_IMAGE=.*\)2$/\1/' <<<"$good" ;;
    upper)     sed 's/^\(FRPS_IMAGE=.*\)3$/\1A/' <<<"$good" ;;
    tagonly)   sed 's/^\(CA_ISSUER_IMAGE=[^@]*\)@.*/\1/' <<<"$good" ;;
    crlf)      sed 's/$/\r/' <<<"$good" ;;
  esac
}
for defect in version repo swapped four six duplicate short upper tagonly crlf; do
  make_release 0.36.0 0 "$(bad_images "$defect")
"
  INST="$WORK/inst3b-$defect"
  out=$(run_install --ref v0.36.0 --dir "$INST" --domain t --admin-password sikrit123 --yes 2>&1); rc=$?
  { [ $rc -ne 0 ] && grep -q 'IMAGES file of the bundle is invalid' <<<"$out" && [ ! -e "$INST/.env" ]; } \
    && ok "IMAGES $defect -> install aborts before .env" \
    || { echo "$out" | sed 's/^/    │ /'; bad "IMAGES $defect: rc=$rc"; }
done

# ── 4. full disk while writing .env: abort, .env stays whole (R-0496) ────────
# An existing install in checkout mode (compose file present, so no bootstrap)
# whose .env holds secrets. The filter that drops the old DOMAIN line hits ENOSPC:
# the cut-down copy must never take the place of .env, and nothing may start.
INST="$WORK/inst4"; mkdir -p "$INST/scripts"
cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
cp "$SRC"/scripts/*.sh "$INST/scripts/"
printf '%s\n' DOMAIN=old.example SECRET_KEY=already-set MONITOR_API_KEY=already-set \
  POSTGRES_PASSWORD=already-set CA_ROOT_PASSPHRASE=already-set > "$INST/.env"
cp "$INST/.env" "$WORK/env4.orig"
DLOG="$WORK/docker4.log"
out=$(cd "$INST" && AH_TEST_GREP_ENOSPC=1 AH_TEST_DOCKER_LOG="$DLOG" \
  bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes 2>&1); rc=$?
echo "$out" | sed 's/^/    │ /'
[ $rc -ne 0 ] && ok "full disk on .env aborts install" || bad "full disk on .env: exit $rc"
ferr=$(grep '^FEHLER' <<<"$out")
{ [[ $ferr == *DOMAIN* ]] && [[ $ferr != *new.example* ]]; } \
  && ok "error names the key DOMAIN, not its value" || bad "error line: '$ferr'"
cmp -s "$WORK/env4.orig" "$INST/.env" && ok ".env byte-identical after the failed write" \
  || bad ".env changed by the failed write: $(tr '\n' ' ' < "$INST/.env")"
! compgen -G "$INST/.env.ah-*" >/dev/null && ok "no .env.ah-* copy left behind" \
  || bad "copies left: $(compgen -G "$INST/.env.ah-*" | tr '\n' ' ')"
dlog=$(cat "$DLOG" 2>/dev/null)
grep -qx 'compose version' <<<"$dlog" && ok "docker call log written" || bad "no docker call log"
! grep -qE '^compose (pull|up)' <<<"${dlog//compose up --help/}" && ok "no compose pull/up after the failed write" \
  || bad "stack touched: $(grep -E '^compose (pull|up)' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"

# ── 4b. a signal between mktemp and mv: the working copy goes with the exit (R-0592)
# The mv wrapper ends install.sh with SIGTERM where upsert_env would put its copy in
# place of .env, so the copy is still there when the script ends.
INST="$WORK/inst4b"; mkdir -p "$INST/scripts"
cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
cp "$SRC"/scripts/*.sh "$INST/scripts/"
printf 'DOMAIN=old.example\n' > "$INST/.env"
TERMMV="$WORK/termmv"; mkdir -p "$TERMMV"
# shellcheck disable=SC2016 # the wrapper expands its own arguments
printf '#!/usr/bin/env bash\ncase "${*: -2:1}" in *.env.ah-*) kill -TERM "$PPID"; exit 1 ;; esac\nexec %s "$@"\n' \
  "$(command -v mv)" > "$TERMMV/mv"
chmod +x "$TERMMV/mv"
out=$(cd "$INST" && PATH="$TERMMV:$PATH" bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes 2>&1); rc=$?
[ $rc -ne 0 ] && ok "SIGTERM while .env is written ends install" || bad "SIGTERM while .env is written: exit $rc"
! compgen -G "$INST/.env.ah-*" >/dev/null && ok "SIGTERM while .env is written leaves no .env.ah-* copy" \
  || bad "copies left after SIGTERM: $(compgen -G "$INST/.env.ah-*" | tr '\n' ' ')"

# ── 5. .env holding only the key: grep -v filters every line (exit 1), no error ─
INST="$WORK/inst5"; mkdir -p "$INST/scripts"
cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
cp "$SRC"/scripts/*.sh "$INST/scripts/"
printf 'DOMAIN=old.example\n' > "$INST/.env"
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "upsert into a one-key .env exit 0" || { echo "$out" | sed 's/^/    │ /'; bad "one-key .env: exit $rc"; }
[ "$(cat "$INST/.env")" = DOMAIN=new.example ] && ok "one-key .env rewritten to the new DOMAIN" \
  || bad "one-key .env: $(tr '\n' ' ' < "$INST/.env")"

# ── 6. bytes outside UTF-8 and a NUL byte in .env: no line lost (R-0530) ─────
# grep takes a file for binary once it holds a NUL byte or a byte the caller's
# locale cannot decode, and leaves lines out (exit 0, "binary file matches" on
# stderr): upsert_env wrote .env back without them, with a NUL byte as nothing
# but DOMAIN. The run uses C.UTF-8; the test reads .env byte for byte (-a,
# LC_ALL=C) and holds it against lines written down apart, never read back from
# the file. Without C.UTF-8 the case cannot run, and the test then ends with 75.
LOCALE_SKIP=""
if [ "$(LC_ALL=C.UTF-8 locale charmap 2>/dev/null)" != UTF-8 ]; then
  LOCALE_SKIP="test 6 (bytes outside UTF-8 in .env) needs the locale C.UTF-8, this system has none"
  echo "  SKIP $LOCALE_SKIP"
else
  INST="$WORK/inst6"; mkdir -p "$INST/scripts"
  cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
  cp "$SRC"/scripts/*.sh "$INST/scripts/"
  printf 'SECRET_KEY=already-set\nSMTP_FROM=M\374ller\nX=a\0b\nPOSTGRES_PASSWORD=already-set\n' > "$WORK/inst6.keep"
  { printf 'DOMAIN=old.example\n'; cat "$WORK/inst6.keep"; } > "$INST/.env"
  out=$(cd "$INST" && LC_ALL=C.UTF-8 bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes 2>&1); rc=$?
  [ $rc -eq 0 ] && ok "install over a .env with a Latin-1 and a NUL byte exit 0" \
    || { echo "$out" | sed 's/^/    │ /'; bad "Latin-1/NUL .env: exit $rc"; }
  LC_ALL=C grep -a -v '^DOMAIN=' "$INST/.env" | cmp -s - "$WORK/inst6.keep" \
    && ok "every line but DOMAIN byte for byte as it was, the Latin-1 and the NUL line too" \
    || bad "Latin-1/NUL .env now: $(cat -v "$INST/.env" | tr '\n' ' ')"
  [ "$(LC_ALL=C grep -a '^DOMAIN=' "$INST/.env")" = DOMAIN=new.example ] \
    && ok "Latin-1/NUL .env: DOMAIN rewritten, one line" || bad "Latin-1/NUL .env: DOMAIN lines $(LC_ALL=C grep -a '^DOMAIN=' "$INST/.env" | tr '\n' ' ')"
fi

# ── 7. a read-only .env and a terminal on stdin: replaced without a question ─
# GNU mv asks before it replaces a file it may not write when stdin is a terminal
# and -f is missing, and waits for the answer: install.sh hung at upsert_env on a
# .env 0444, the question unseen under a wrapper that collects the output
# (R-0538). The run gets a pseudo-terminal from script (util-linux) whose input
# never comes and never ends: a FIFO this test holds open, so no process outlives
# the test. With /dev/null, script passes on an EOF, mv takes it for "no" and
# leaves the file out instead of waiting. timeout ends a run that waits with 124.
# mv asks only about a file it may not write, so as root the case proves nothing;
# that and a system without script mean it cannot run, and the test then ends
# with 75.
TTY_SKIP=""
probe="$WORK/rights-probe"; : > "$probe"; chmod 000 "$probe"
if ! command -v script >/dev/null 2>&1; then
  TTY_SKIP="test 7 (a read-only .env on a terminal) needs script from util-linux, this system has none"
elif ( : >> "$probe" ) 2>/dev/null || ( : < "$probe" ) 2>/dev/null; then
  TTY_SKIP="test 7 (a read-only .env on a terminal) needs a user that file rights bind, $(id -un) is not one"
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
  INST="$WORK/inst7"; mkdir -p "$INST/scripts"
  cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
  cp "$SRC"/scripts/*.sh "$INST/scripts/"
  printf 'DOMAIN=old.example\n' > "$INST/.env"; chmod 444 "$INST/.env"
  out=$(on_tty "$INST" bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes 2>&1); rc=$?
  [ $rc -eq 0 ] && ok "install over a read-only .env on a terminal exit 0, no question" \
    || { echo "$out" | sed 's/^/    │ /'; bad "read-only .env on a terminal: exit $rc (124: mv waited for an answer)"; }
  [ "$(cat "$INST/.env")" = DOMAIN=new.example ] && ok "read-only .env on a terminal rewritten to the new DOMAIN" \
    || bad "read-only .env on a terminal: $(tr '\n' ' ' < "$INST/.env")"
fi

# ── 8. --admin-password-file: the password from a file, never an argument ───
# A relative path names a file where install.sh was started, in bootstrap mode
# too, which changes into --dir before the password is needed. Every password
# carries the marker zz9, so a leak into the output or the docker call log shows.
# new_inst <name> — an existing install in checkout mode, like test 5.
new_inst() {
  INST="$WORK/$1"; mkdir -p "$INST/scripts"
  cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
  cp "$SRC"/scripts/*.sh "$INST/scripts/"
  printf 'DOMAIN=old.example\n' > "$INST/.env"
}
# (a) relative file in checkout mode
new_inst inst8a; DLOG="$WORK/docker8a.log"; rm -f "$WORK/admin.stdin"
printf 'zz9pw-file1\n' > "$INST/pw"
out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-password-file pw --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "--admin-password-file (relative) exit 0" \
  || { echo "$out" | sed 's/^/    │ /'; bad "--admin-password-file (relative): exit $rc"; }
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = zz9pw-file1 ] \
  && ok "password from the file reached create-admin on stdin" || bad "create-admin got: '$(cat "$WORK/admin.stdin" 2>/dev/null)'"
dlog=$(cat "$DLOG" 2>/dev/null)
{ grep -q 'create-admin' <<<"$dlog" && ! grep -q zz9 <<<"$dlog"; } \
  && ok "password from the file not in the docker call log" || bad "docker call log: $(tr '\n' ' ' <<<"$dlog")"
{ grep -q 'TESTENROLLTOKEN' <<<"$out" && ! grep -q zz9 <<<"$out"; } \
  && ok "password from the file not in the output" || bad "output names the password or has no summary"
[[ $out != *"WARNING: --admin-password"* ]] && ok "no --admin-password warning with the file" \
  || bad "--admin-password-file run warns about --admin-password"
# (b) relative file in bootstrap mode: read before the cd into --dir
INST="$WORK/inst8b"; rm -f "$WORK/admin.stdin"
printf 'zz9pw-boot\n' > "$WORK/pw8b"
out=$(run_install --ref v0.34.0 --dir "$INST" --domain test.example --admin-password-file pw8b --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "--admin-password-file (relative) in bootstrap mode exit 0" \
  || { echo "$out" | sed 's/^/    │ /'; bad "--admin-password-file in bootstrap mode: exit $rc"; }
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = zz9pw-boot ] \
  && ok "bootstrap mode: password from the caller's directory reached create-admin" \
  || bad "bootstrap mode: create-admin got: '$(cat "$WORK/admin.stdin" 2>/dev/null)'"
# (c) CRLF line end, and only the first line counts
new_inst inst8c; rm -f "$WORK/admin.stdin"
printf 'zz9pw-crlf\r\nzz9pw-line2\r\n' > "$INST/pw"
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password-file pw --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "--admin-password-file with CRLF exit 0" \
  || { echo "$out" | sed 's/^/    │ /'; bad "--admin-password-file with CRLF: exit $rc"; }
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = zz9pw-crlf ] \
  && ok "first line without its \\r reached create-admin" \
  || bad "CRLF file: create-admin got: '$(cat -v "$WORK/admin.stdin" 2>/dev/null)'"
# (d) missing file: abort before anything changes, the message names the path
new_inst inst8d; DLOG="$WORK/docker8d.log"
out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-password-file missing-pw8d --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'missing-pw8d' <<<"$out"; } \
  && ok "missing password file aborts and names the path" || { echo "$out" | sed 's/^/    │ /'; bad "missing password file: rc=$rc"; }
dlog=$(cat "$DLOG" 2>/dev/null)
! grep -qE '^compose (pull|up)' <<<"${dlog//compose up --help/}" && ok "no compose pull/up after a missing password file" \
  || bad "stack touched: $(grep -E '^compose (pull|up)' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
[ "$(cat "$INST/.env")" = DOMAIN=old.example ] && ok ".env untouched after a missing password file" \
  || bad ".env after a missing password file: $(tr '\n' ' ' < "$INST/.env")"
# (e) empty file
new_inst inst8e; : > "$INST/empty-pw8e"
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password-file empty-pw8e --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'empty-pw8e' <<<"$out"; } && ok "empty password file aborts and names the path" \
  || { echo "$out" | sed 's/^/    │ /'; bad "empty password file: rc=$rc"; }
# (f) both flags
new_inst inst8f; DLOG="$WORK/docker8f.log"
printf 'zz9pw-file1\n' > "$INST/pw"
out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-password zz9pw-arg \
  --admin-password-file pw --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q -- '--admin-password-file' <<<"$out" && ! grep -q 'Unbekannte Option' <<<"$out" \
    && ! grep -q zz9 <<<"$out"; } \
  && ok "--admin-password with --admin-password-file aborts, no value named" \
  || { echo "$out" | sed 's/^/    │ /'; bad "both password flags: rc=$rc"; }
dlog=$(cat "$DLOG" 2>/dev/null)
! grep -qE '^compose (pull|up)' <<<"${dlog//compose up --help/}" && ok "no compose pull/up with both password flags" \
  || bad "stack touched: $(grep -E '^compose (pull|up)' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
# (g) --admin-password still works and points to the file on stderr
new_inst inst8g; rm -f "$WORK/admin.stdin"
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password zz9pw-arg --yes 2>"$WORK/err8g"); rc=$?
err=$(cat "$WORK/err8g")
[ $rc -eq 0 ] && ok "--admin-password still works, exit 0" \
  || { printf '%s\n%s\n' "$out" "$err" | sed 's/^/    │ /'; bad "--admin-password: exit $rc"; }
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = zz9pw-arg ] \
  && ok "--admin-password reached create-admin on stdin" || bad "--admin-password: create-admin got no password"
{ grep -q 'process list' <<<"$err" && grep -q -- '--admin-password-file' <<<"$err" && ! grep -q zz9 <<<"$err$out"; } \
  && ok "--admin-password warns on stderr and points to --admin-password-file, no value named" \
  || bad "--admin-password warning missing or names the value: $(tr '\n' ' ' <<<"$err")"
# (h) an ADMIN_PASSWORD exported by the caller does not pass the password on to child processes
new_inst inst8h; DENV="$WORK/docker8h.env"; rm -f "$WORK/admin.stdin" "$DENV"
printf 'zz9pw-file8h\n' > "$INST/pw"
out=$(cd "$INST" && ADMIN_PASSWORD=zz9pw-env AH_TEST_DOCKER_ENV="$DENV" bash "$INSTALL" --domain new.example \
  --admin-password-file pw --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "exported ADMIN_PASSWORD: exit 0" \
  || { echo "$out" | sed 's/^/    │ /'; bad "exported ADMIN_PASSWORD: exit $rc"; }
[ "$(cat "$WORK/admin.stdin" 2>/dev/null)" = zz9pw-file8h ] \
  && ok "exported ADMIN_PASSWORD: the file's password reached create-admin" \
  || bad "exported ADMIN_PASSWORD: create-admin got '$(cat "$WORK/admin.stdin" 2>/dev/null)'"
{ [ -s "$DENV" ] && ! grep -q zz9 "$DENV"; } \
  && ok "exported ADMIN_PASSWORD: no docker call inherits the password" \
  || bad "docker calls inherited ADMIN_PASSWORD: $(sort -u "$DENV" 2>/dev/null | tr '\n' ' ')"

# (i) --admin-user follows the rule of create-admin before anything changes (exit 2)
long64=$(printf 'a%.0s' $(seq 64))
for name in abc 'a.b_c-1' "$long64"; do
  new_inst inst8i; DLOG="$WORK/docker8i.log"; rm -f "$DLOG"; printf 'zz9pw-file8i\n' > "$INST/pw"
  out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-user "$name" \
    --admin-password-file pw --yes 2>&1); rc=$?
  { [ $rc -eq 0 ] && grep -q -- "--username $name " "$DLOG" 2>/dev/null; } \
    && ok "--admin-user '${name:0:12}' (${#name} chars) reaches create-admin" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--admin-user '${name:0:12}': rc=$rc"; }
  rm -rf "$INST"
done
for name in ab "${long64}a" 'a@b.example' 'ädmin' 'a b' 'adm/in' $'adm\nin'; do
  new_inst inst8i; DLOG="$WORK/docker8i.log"; rm -f "$DLOG"; printf 'zz9pw-file8i\n' > "$INST/pw"
  out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-user "$name" \
    --admin-password-file pw --yes 2>&1); rc=$?
  shown=$(printf '%q' "${name:0:12}")
  { [ $rc -eq 2 ] && grep -q -- "--admin-user must be 3 to 64" <<<"$out" && [ ! -s "$DLOG" ] \
      && [ "$(cat "$INST/.env")" = DOMAIN=old.example ]; } \
    && ok "--admin-user $shown (${#name} chars) refused with exit 2, nothing changed" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--admin-user $shown: rc=$rc, docker log: $(tr '\n' ' ' < "$DLOG" 2>/dev/null)"; }
  rm -rf "$INST"
done

# ── 9. the install directory is at most 0750, and a host account with a container UID is named ─
INST="$WORK/inst9"; mkdir -p "$INST/scripts"; chmod 0755 "$INST"
cp "$SRC/docker-compose.yml" "$SRC/.env.example" "$INST/"
cp "$SRC"/scripts/*.sh "$INST/scripts/"
printf '%s\n' 'root:x:0:0::/root:/bin/sh' 'app2:x:10001:10001::/home/app2:/bin/sh' > "$WORK/passwd9"
out=$(cd "$INST" && STUB_PASSWD="$WORK/passwd9" bash "$INSTALL" --domain t9.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
[ $rc -eq 0 ] && ok "a host account with a container UID does not stop the install" || bad "install exit $rc"
[ "$(stat -c %a "$INST")" = 750 ] && ok "install directory 0750 afterwards" \
  || bad "install directory mode $(stat -c %a "$INST")"
grep -q "WARNING: host account 'app2' has UID 10001" <<<"$out" \
  && ok "the account with UID 10001 is named" || bad "no warning for UID 10001: $(grep -i warn <<<"$out")"
printf '%s\n' 'root:x:0:0::/root:/bin/sh' > "$WORK/passwd9b"
out=$(cd "$INST" && STUB_PASSWD="$WORK/passwd9b" bash "$INSTALL" --domain t9.example \
  --admin-password sikrit123 --yes 2>&1)
! grep -q 'WARNING: host account' <<<"$out" && ok "no container UID on the host: no warning" \
  || bad "warned without a matching account: $(grep 'WARNING: host account' <<<"$out")"
# without getent the check is skipped: a PATH that carries every command but getent
NOGETENT="$WORK/nogetent"; mkdir -p "$NOGETENT"
IFS=: read -ra path_dirs <<<"$PATH"
for d in "${path_dirs[@]}"; do
  for f in "$d"/*; do
    n=${f##*/}
    [ "$n" = getent ] || [ -e "$NOGETENT/$n" ] || [ ! -x "$f" ] || ln -s "$f" "$NOGETENT/$n"
  done
done
chmod 0755 "$INST"
out=$(cd "$INST" && PATH="$NOGETENT" STUB_PASSWD="$WORK/passwd9" bash "$INSTALL" --domain t9.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && ! grep -q 'WARNING: host account' <<<"$out" && [ "$(stat -c %a "$INST")" = 750 ]; } \
  && ok "without getent: no warning, exit 0, directory still 0750" \
  || bad "without getent: exit $rc, mode $(stat -c %a "$INST"), $(grep -i warn <<<"$out")"
chmod 0700 "$INST"
out=$(cd "$INST" && bash "$INSTALL" --domain t9.example --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(stat -c %a "$INST")" = 700 ]; } && ok "a stricter 0700 stays 0700" \
  || bad "0700 after install: exit $rc, mode $(stat -c %a "$INST")"
# a chmod that refuses to close the directory (the caller is not its owner)
FAILCHMOD="$WORK/failchmod"; mkdir -p "$FAILCHMOD"
# shellcheck disable=SC2016 # the stub expands its own arguments
printf '#!/bin/sh\n[ "$1" = g-w,o-rwx ] && [ "$2" = . ] && exit 1\nexec %s "$@"\n' "$(command -v chmod)" > "$FAILCHMOD/chmod"
chmod +x "$FAILCHMOD/chmod"
chmod 0755 "$INST"
out=$(cd "$INST" && PATH="$FAILCHMOD:$PATH" bash "$INSTALL" --domain t9.example \
  --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -eq 0 ] && grep -q "WARNING: could not close" <<<"$out"; } \
  && ok "a chmod that fails is a warning, the install goes on" \
  || bad "failing chmod: exit $rc, $(grep -i warn <<<"$out")"

# ── 10. an existing installation: abort, nothing changed (R-0665) ────────────
# Every .env carries the marker zz9, so a leak of a value into the output shows.
# (a) bootstrap into a directory with a .env, or with only a docker-compose.yml
entries() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort | tr '\n' ' '; }
INST="$WORK/inst10a"; mkdir -p "$INST"; printf 'SECRET_KEY=zz9secret\n' > "$INST/.env"
cp "$INST/.env" "$WORK/env10a.orig"
out=$(run_install --ref v0.34.0 --dir "$INST" --domain t10.example --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'update.sh' <<<"$out"; } && ok "bootstrap over a .env aborts and names update.sh" \
  || { echo "$out" | sed 's/^/    │ /'; bad "bootstrap over a .env: rc=$rc"; }
[ ! -e "$INST/docker-compose.yml" ] && [ ! -e "$INST/scripts" ] && ok "bootstrap over a .env: nothing extracted" \
  || bad "bootstrap over a .env extracted: $(entries "$INST")"
cmp -s "$WORK/env10a.orig" "$INST/.env" && ok "bootstrap over a .env: .env byte-identical" || bad "bootstrap over a .env: .env changed"
! grep -q zz9 <<<"$out" && ok "bootstrap over a .env: no value of it in the output" || bad "bootstrap output names a .env value"
INST="$WORK/inst10a2"; mkdir -p "$INST"; printf 'services: {zz9: 1}\n' > "$INST/docker-compose.yml"
cp "$INST/docker-compose.yml" "$WORK/compose10a2.orig"
out=$(run_install --ref v0.34.0 --dir "$INST" --domain t10.example --admin-password sikrit123 --yes 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'update.sh' <<<"$out"; } && ok "bootstrap over a docker-compose.yml aborts and names update.sh" \
  || { echo "$out" | sed 's/^/    │ /'; bad "bootstrap over a docker-compose.yml: rc=$rc"; }
{ cmp -s "$WORK/compose10a2.orig" "$INST/docker-compose.yml" && [ "$(entries "$INST")" = "docker-compose.yml " ]; } \
  && ok "bootstrap over a docker-compose.yml: it stays byte-identical, nothing added" \
  || bad "bootstrap over a docker-compose.yml: now $(entries "$INST")"
# (a3) R-2221: a docker-compose.yml of another project is no checkout: abort before
# the mode of the directory, its .env or docker change
INST="$WORK/inst10a3"; mkdir -p "$INST"; chmod 755 "$INST"
printf 'services: {zz9: 1}\n' > "$INST/docker-compose.yml"; printf 'OTHER=zz9other\n' > "$INST/.env"
cp "$INST/.env" "$WORK/env10a3.orig"; DLOG="$WORK/docker10a3.log"; rm -f "$DLOG"
out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" setsid -w bash "$INSTALL" --domain t10.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
{ [ $rc -ne 0 ] && grep -q 'no AdminHelper checkout' <<<"$out" && grep -q 'from a directory without a docker-compose.yml' <<<"$out"; } \
  && ok "a foreign docker-compose.yml is no checkout: abort, start from a directory without one" \
  || { echo "$out" | sed 's/^/    │ /'; bad "foreign docker-compose.yml: rc=$rc"; }
{ [ "$(stat -c %a "$INST")" = 755 ] && cmp -s "$WORK/env10a3.orig" "$INST/.env" && [ ! -s "$DLOG" ] \
  && [ "$(entries "$INST")" = ".env docker-compose.yml " ]; } \
  && ok "a foreign docker-compose.yml: mode, .env and entries unchanged, no docker call" \
  || bad "foreign docker-compose.yml changed: mode $(stat -c %a "$INST"), $(entries "$INST"), docker: $(tr '\n' ' ' < "$DLOG" 2>/dev/null)"
# existing_install <name> <env assignments…> — a checkout-mode run like test 5 over a
# .env with a secret; sets out, rc and dlog, and checks that nothing changed.
existing_install() {
  local name="$1"; shift
  new_inst "$name"; printf 'SECRET_KEY=zz9secret\n' >> "$INST/.env"; cp "$INST/.env" "$WORK/$name.env.orig"
  DLOG="$WORK/docker-$name.log"
  out=$(cd "$INST" && env AH_TEST_DOCKER_LOG="$DLOG" "$@" bash "$INSTALL" --domain new.example \
    --admin-password sikrit123 --yes 2>&1); rc=$?
  dlog=$(cat "$DLOG" 2>/dev/null)
}
# unchanged <label> — .env byte-identical, no compose pull/up/down, no value in the output
unchanged() {
  cmp -s "$WORK/$1.env.orig" "$INST/.env" && ok "$1: .env byte-identical" || bad "$1: .env changed: $(tr '\n' ' ' < "$INST/.env")"
  ! grep -qE '^compose (pull|up|down)' <<<"${dlog//compose up --help/}" && ok "$1: no compose pull/up/down" \
    || bad "$1: stack touched: $(grep -E '^compose (pull|up|down)' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
  ! grep -q zz9 <<<"$out" && ok "$1: no .env value in the output" || bad "$1: output names a .env value"
}
# (b) a data volume of the project
existing_install inst10b AH_TEST_VOLUMES=ahtest_postgres18-data
{ [ $rc -ne 0 ] && grep -q 'update.sh' <<<"$out" && grep -q 'ahtest' <<<"$out"; } \
  && ok "postgres18-data volume: abort names update.sh and the project" \
  || { echo "$out" | sed 's/^/    │ /'; bad "postgres18-data volume: rc=$rc"; }
unchanged inst10b
# (b2) only the volume of PostgreSQL 17, which the compose file no longer names
existing_install inst10b2 AH_TEST_VOLUMES=ahtest_postgres-data
{ [ $rc -ne 0 ] && grep -q 'update.sh' <<<"$out" && grep -q 'volume ahtest_postgres-data' <<<"$out"; } \
  && ok "postgres-data volume of PostgreSQL 17: abort names it and update.sh" \
  || { echo "$out" | sed 's/^/    │ /'; bad "postgres-data volume of 17: rc=$rc"; }
unchanged inst10b2
# (c) containers of the project
existing_install inst10c AH_TEST_CONTAINERS=abc123
{ [ $rc -ne 0 ] && grep -q 'update.sh' <<<"$out" && grep -q 'ahtest' <<<"$out"; } \
  && ok "containers: abort names update.sh and the project" \
  || { echo "$out" | sed 's/^/    │ /'; bad "containers: rc=$rc"; }
unchanged inst10c
# (d) the project name comes from compose: its volume stops the run, another project's does not
existing_install inst10d AH_TEST_PROJECT=ah-prod AH_TEST_VOLUMES=ah-prod_ca-pki
{ [ $rc -ne 0 ] && grep -q 'ah-prod' <<<"$out"; } && ok "ca-pki volume of project ah-prod: abort names it" \
  || { echo "$out" | sed 's/^/    │ /'; bad "ca-pki volume of ah-prod: rc=$rc"; }
unchanged inst10d
existing_install inst10d2 AH_TEST_PROJECT=ah-prod AH_TEST_VOLUMES=adminhelper_ca-pki
[ $rc -eq 0 ] && ok "a volume of another project (adminhelper) does not stop project ah-prod" \
  || { echo "$out" | sed 's/^/    │ /'; bad "volume of another project: rc=$rc"; }
# (e) compose config or compose ps fails: abort, the stack stays as it is
existing_install inst10e AH_TEST_CONFIG_FAIL=1
{ [ $rc -ne 0 ] && grep -q 'compose config failed' <<<"$out"; } && ok "compose config fails: abort with its error" \
  || { echo "$out" | sed 's/^/    │ /'; bad "compose config fails: rc=$rc"; }
unchanged inst10e
# compose's message reaches the terminal through cat -v: an escape sequence in it
# (the stub sets the window title) shows as text instead of acting.
{ grep -qF 'stub^[]0;title^G' <<<"$out" && ! grep -q $'\e' <<<"$out"; } \
  && ok "compose config fails: its message without raw control characters" || bad "compose config fails: $(cat -v <<<"$out")"
existing_install inst10e2 AH_TEST_PS_FAIL=1
{ [ $rc -ne 0 ] && grep -q "cannot list the containers of compose project 'ahtest'" <<<"$out"; } \
  && ok "compose ps fails: abort names the project" || { echo "$out" | sed 's/^/    │ /'; bad "compose ps fails: rc=$rc"; }
{ grep -qF 'stub^[]0;title^G' <<<"$out" && ! grep -q $'\e' <<<"$out"; } \
  && ok "compose ps fails: its message without raw control characters" || bad "compose ps fails: $(cat -v <<<"$out")"
unchanged inst10e2

# ── 11. --reset deletes only after the project name typed on a terminal (R-0665) ─
# --yes does not skip the question; without a terminal (setsid: no controlling
# terminal, as under cron) --reset stops. Each run gets its answer through a FIFO of
# its own that the test holds open, so the terminal of script never sees an EOF.
RESET_SKIP=""
if ! command -v script >/dev/null 2>&1 || ! command -v setsid >/dev/null 2>&1; then
  RESET_SKIP="test 11 (--reset on a terminal) needs script and setsid from util-linux, this system lacks one"
  echo "  SKIP $RESET_SKIP"
else
  # reset_run <name> <answer> <env assignments…> — --reset --yes on a terminal that
  # gets <answer> typed; sets out, rc and dlog like existing_install.
  reset_run() {
    local name="$1" answer="$2" fifo fd; shift 2
    new_inst "$name"; printf 'SECRET_KEY=zz9secret\n' >> "$INST/.env"; cp "$INST/.env" "$WORK/$name.env.orig"
    DLOG="$WORK/docker-$name.log"; fifo="$WORK/tty-$name"; mkfifo "$fifo"; exec {fd}<>"$fifo"
    printf '%s\n' "$answer" >&"$fd"
    out=$( ( cd "$INST" && SHELL="$BASH" timeout 60 script -qec "$(printf '%q ' env AH_TEST_DOCKER_LOG="$DLOG" "$@" \
      bash "$INSTALL" --reset --domain new.example --admin-password sikrit123 --yes)" /dev/null <&"$fd" ) 2>&1 | tr -d '\r'
      exit "${PIPESTATUS[0]}"); rc=$?
    exec {fd}>&-
    dlog=$(cat "$DLOG" 2>/dev/null)
  }
  # (a) containers of this directory and the project name typed: down -v before
  # the pull, both volumes named
  reset_run inst11a ahtest AH_TEST_CONTAINERS=abc123 AH_TEST_VOLUMES="ahtest_postgres18-data ahtest_ca-pki"
  [ $rc -eq 0 ] && ok "--reset with the project name typed exit 0" || { echo "$out" | sed 's/^/    │ /'; bad "--reset typed: rc=$rc"; }
  { grep -q ahtest_postgres18-data <<<"$out" && grep -q ahtest_ca-pki <<<"$out"; } \
    && ok "--reset names both volumes before it asks" || bad "--reset question: $(grep -i volume <<<"$out" | tr '\n' ' ')"
  [ "$(grep -nE '^compose (down -v|pull)' <<<"$dlog" | cut -d: -f2 | tr '\n' ' ')" = "compose down -v compose pull " ] \
    && ok "--reset runs compose down -v before compose pull" || bad "--reset calls: $(grep -E '^compose' <<<"$dlog" | tr '\n' ' ')"
  ! grep -q zz9 <<<"$out" && ok "--reset: no .env value in the output" || bad "--reset output names a .env value"
  # (b) another answer: abort, nothing changed
  reset_run inst11b nein AH_TEST_VOLUMES="ahtest_postgres18-data ahtest_ca-pki"
  { [ $rc -ne 0 ] && grep -q 'not the project name' <<<"$out"; } && ok "--reset with a wrong answer aborts" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--reset wrong answer: rc=$rc"; }
  unchanged inst11b
  # (c) no terminal: abort before any question, --yes or not
  new_inst inst11c; printf 'SECRET_KEY=zz9secret\n' >> "$INST/.env"; cp "$INST/.env" "$WORK/inst11c.env.orig"
  DLOG="$WORK/docker-inst11c.log"
  out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" AH_TEST_VOLUMES=ahtest_postgres18-data setsid -w bash "$INSTALL" \
    --reset --domain new.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
  dlog=$(cat "$DLOG" 2>/dev/null)
  { [ $rc -ne 0 ] && grep -q 'needs a typed confirmation on a terminal' <<<"$out"; } \
    && ok "--reset --yes without a terminal aborts" || { echo "$out" | sed 's/^/    │ /'; bad "--reset without a terminal: rc=$rc"; }
  unchanged inst11c
  # (d) nothing there: no question (the answer would be wrong), the run goes on
  reset_run inst11d nein
  { [ $rc -eq 0 ] && ! grep -q 'Type the project name' <<<"$out"; } && ok "--reset over nothing asks nothing, exit 0" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--reset over nothing: rc=$rc"; }
  # (e) the volumes outlive down -v: abort before the pull
  reset_run inst11e ahtest AH_TEST_VOLUMES=ahtest_postgres18-data AH_TEST_DOWN_KEEPS=1
  { [ $rc -ne 0 ] && grep -q 'still has' <<<"$out" && grep -q ahtest_postgres18-data <<<"$out"; } \
    && ok "volumes left after down -v: abort names them" || { echo "$out" | sed 's/^/    │ /'; bad "volumes left after down -v: rc=$rc"; }
  ! grep -qE '^compose (pull|up)' <<<"${dlog//compose up --help/}" && ok "volumes left after down -v: no compose pull/up" \
    || bad "volumes left after down -v: $(grep -E '^compose' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
  # (f) the containers belong to an installation in another directory of the same name
  reset_run inst11f ahtest AH_TEST_CONTAINERS=abc123 AH_TEST_WORKDIR=/srv/other/adminhelper
  { [ $rc -ne 0 ] && grep -q 'belongs to another directory: /srv/other/adminhelper' <<<"$out" \
    && ! grep -q 'Type the project name' <<<"$out"; } && ok "containers of another directory: --reset aborts before the question" \
    || { echo "$out" | sed 's/^/    │ /'; bad "containers of another directory: rc=$rc"; }
  unchanged inst11f
  # (g) only a volume without postgres or CA data: --reset still asks
  reset_run inst11g nein AH_TEST_VOLUME_KEYS="gateway-certs monitoring-data" AH_TEST_VOLUMES=ahtest_monitoring-data
  { [ $rc -ne 0 ] && grep -q 'Type the project name' <<<"$out" && grep -q ahtest_monitoring-data <<<"$out"; } \
    && ok "--reset over a monitoring-data volume asks, a wrong answer aborts" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--reset over monitoring-data: rc=$rc"; }
  unchanged inst11g
  # (h) a container without the working_dir label counts as another directory
  reset_run inst11h ahtest AH_TEST_CONTAINERS=abc123 AH_TEST_WORKDIR=
  { [ $rc -ne 0 ] && grep -q 'belongs to another directory: (no working_dir label)' <<<"$out"; } \
    && ok "container without a working_dir label: --reset aborts" \
    || { echo "$out" | sed 's/^/    │ /'; bad "container without a working_dir label: rc=$rc"; }
  unchanged inst11h
  # (i) the volume of PostgreSQL 17 (update.sh keeps it as the rollback; the compose
  # file no longer names it, so down -v leaves it): the question names it, and
  # docker volume rm removes it after down -v, before the pull
  reset_run inst11i ahtest AH_TEST_VOLUMES="ahtest_postgres-data" AH_TEST_DOWN_KEEPS=1
  grep -q ahtest_postgres-data <<<"$out" && ok "--reset names the postgres-data volume of PostgreSQL 17" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--reset over the volume of 17: no name in the question"; }
  [ "$(grep -nE '^compose (down -v|pull)|^volume rm ' <<<"$dlog" | cut -d: -f2 | tr '\n' ' ')" = "compose down -v volume rm ahtest_postgres-data " ] \
    && ok "--reset removes the postgres-data volume after down -v" || bad "--reset over the volume of 17: $(grep -E '^(compose|volume)' <<<"$dlog" | tr '\n' ' ')"
  { [ $rc -ne 0 ] && grep -q 'still has' <<<"$out"; } \
    && ok "postgres-data left after volume rm: abort before the pull" || { echo "$out" | sed 's/^/    │ /'; bad "volume of 17 left: rc=$rc"; }
  # (j) as (i), and docker volume rm removes it: the install goes on
  reset_run inst11j ahtest AH_TEST_VOLUMES="ahtest_postgres-data"
  { [ $rc -eq 0 ] && grep -q '^compose pull' <<<"$dlog"; } && ok "--reset over the volume of 17 removes it and installs" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--reset over the volume of 17: rc=$rc"; }
fi

# ── 12. without --domain the DOMAIN of the existing .env stays ──────────────
# setsid: no controlling terminal, so a question can never wait on the one of tmux (R-2433).
# (a) .env with DOMAIN=old.example (new_inst), --yes without --domain
new_inst inst12a
out=$(cd "$INST" && setsid -w bash "$INSTALL" --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
[ $rc -eq 0 ] && ok "rerun without --domain exit 0" || { echo "$out" | sed 's/^/    │ /'; bad "rerun without --domain: exit $rc"; }
[ "$(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env")" = DOMAIN=old.example ] && ok "rerun without --domain keeps DOMAIN=old.example" \
  || bad "rerun without --domain: $(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env" | tr '\n' ' ')"
# (b) .env without DOMAIN: localhost
new_inst inst12b; printf 'OTHER=1\n' > "$INST/.env"
out=$(cd "$INST" && setsid -w bash "$INSTALL" --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env")" = DOMAIN=localhost ]; } \
  && ok ".env without DOMAIN: DOMAIN=localhost" \
  || { echo "$out" | sed 's/^/    │ /'; bad ".env without DOMAIN: rc=$rc $(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env" | tr '\n' ' ')"; }
# (c) --domain wins over the .env
new_inst inst12c
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env")" = DOMAIN=new.example ]; } \
  && ok "--domain wins over the DOMAIN of the .env" \
  || { echo "$out" | sed 's/^/    │ /'; bad "--domain over .env: rc=$rc $(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env" | tr '\n' ' ')"; }
# (d) a commented line does not count, the last active line does
new_inst inst12d; printf 'DOMAIN=first.example\nDOMAIN=last.example\n#DOMAIN=commented.example\n' > "$INST/.env"
out=$(cd "$INST" && setsid -w bash "$INSTALL" --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
{ [ $rc -eq 0 ] && [ "$(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env")" = DOMAIN=last.example ]; } \
  && ok "the last active DOMAIN line is the default" \
  || { echo "$out" | sed 's/^/    │ /'; bad "last active DOMAIN: rc=$rc $(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env" | tr '\n' ' ')"; }
# (e) R-2433: --yes asks for no domain on a terminal either (on_tty from test 7;
# before the fix the question waited until timeout ended it with 124)
if [ -z "$TTY_SKIP" ]; then
  new_inst inst12e
  out=$(on_tty "$INST" bash "$INSTALL" --admin-password sikrit123 --yes 2>&1); rc=$?
  { [ $rc -eq 0 ] && ! grep -q 'Domain (' <<<"$out" && [ "$(LC_ALL=C grep -a 'DOMAIN=' "$INST/.env")" = DOMAIN=old.example ]; } \
    && ok "--yes on a terminal: no domain question, DOMAIN of the .env stays" \
    || { echo "$out" | sed 's/^/    │ /'; bad "--yes on a terminal: rc=$rc (124: the domain question waited)"; }
fi

# ── 13. the start waits with docker compose up --wait ───────────────────────
# start_run <name> <env assignments…> — a checkout install with a call log; sets out, rc, dlog.
start_run() {
  local name="$1"; shift
  new_inst "$name"; cp "$INST/.env" "$WORK/$name.env.orig"; DLOG="$WORK/docker-$name.log"
  out=$(cd "$INST" && env AH_TEST_DOCKER_LOG="$DLOG" "$@" bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
  dlog=$(cat "$DLOG" 2>/dev/null)
}
# (a) up --wait, no TCP loop, create-admin after it
start_run inst13a
[ $rc -eq 0 ] && ok "start with up --wait exit 0" || { echo "$out" | sed 's/^/    │ /'; bad "start with up --wait: exit $rc"; }
grep -qx 'compose up -d --wait --wait-timeout 600' <<<"$dlog" && ok "compose up -d --wait --wait-timeout 600 called" \
  || bad "compose up calls: $(grep -E '^compose up' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
! grep -q create_connection <<<"${dlog//compose up --help/}" && ok "no TCP readiness loop" || bad "TCP readiness loop still runs"
[ "$(grep -oE '^compose (up -d|exec -T server python -m app.cli create-admin)' <<<"$dlog" | tr '\n' ' ')" = "compose up -d compose exec -T server python -m app.cli create-admin " ] \
  && ok "create-admin runs after up --wait" || bad "order: $(grep -E '^compose (up|exec)' <<<"${dlog//compose up --help/}" | tr '\n' ' ')"
# (b) up --wait fails: abort before create-admin, the message names docker compose ps
start_run inst13b AH_TEST_UP_FAIL=1
{ [ $rc -ne 0 ] && grep -q 'docker compose ps' <<<"$out" && grep -q 'docker compose logs' <<<"$out"; } \
  && ok "failed up --wait aborts and names docker compose ps/logs" || { echo "$out" | sed 's/^/    │ /'; bad "failed up --wait: rc=$rc"; }
! grep -q create-admin <<<"$dlog" && ok "failed up --wait: no create-admin" || bad "failed up --wait: create-admin ran"
# (c) the server logs a refused Postgres password: the stale-volume message
start_run inst13c AH_TEST_UP_FAIL=1 AH_TEST_PG_AUTH=1
{ [ $rc -ne 0 ] && grep -q 'Postgres lehnt das Passwort ab' <<<"$out"; } \
  && ok "failed up --wait with a refused password names the stale volume" || { echo "$out" | sed 's/^/    │ /'; bad "refused password: rc=$rc"; }
# (d) compose without up --wait: abort before anything changes
start_run inst13d AH_TEST_NO_WAIT=1
{ [ $rc -ne 0 ] && grep -q "lacks 'up --wait'" <<<"$out" && grep -q 2.16.0 <<<"$out"; } \
  && ok "compose without up --wait aborts and names its version" || { echo "$out" | sed 's/^/    │ /'; bad "compose without up --wait: rc=$rc"; }
cmp -s "$WORK/inst13d.env.orig" "$INST/.env" && ok "compose without up --wait: .env byte-identical" \
  || bad "compose without up --wait: .env changed: $(tr '\n' ' ' < "$INST/.env")"
! grep -qE '^compose (pull|up -d|down)' <<<"$dlog" && ok "compose without up --wait: no compose pull/up/down" \
  || bad "compose without up --wait: $(grep -E '^compose' <<<"$dlog" | tr '\n' ' ')"

# ── 14. a .env written ahead is checked like update.sh checks it, before compose ──
# (a) a line compose rejects: abort with its line number, no byte of it, no compose call
new_inst inst14a; printf 'DOMAIN=old.example\nGEHEIM WERT\n' > "$INST/.env"; cp "$INST/.env" "$WORK/inst14a.env.orig"
DLOG="$WORK/docker-inst14a.log"
out=$(cd "$INST" && AH_TEST_DOCKER_LOG="$DLOG" bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
dlog=$(cat "$DLOG" 2>/dev/null)
{ [ $rc -ne 0 ] && grep -q 'line 2' <<<"$out" && ! grep -q GEHEIM <<<"$out" && ! grep -q WERT <<<"$out"; } \
  && ok "a .env line compose rejects: abort with the line number, without its text" \
  || { echo "$out" | sed 's/^/    │ /'; bad "rejected .env line: rc=$rc"; }
{ ! grep -q '^compose' <<<"$dlog" && cmp -s "$WORK/inst14a.env.orig" "$INST/.env"; } \
  && ok "a .env line compose rejects: no compose call, .env unchanged" \
  || bad "rejected .env line: calls=[$(tr '\n' ' ' <<<"$dlog")] .env=[$(tr '\n' ' ' < "$INST/.env")]"
# (b) a valid .env with the forms compose reads: the install runs as before
new_inst inst14b; printf 'DOMAIN=old.example\nexport A_B = "x\ny"\nC: \x27${D}\x27\n' > "$INST/.env"
out=$(cd "$INST" && bash "$INSTALL" --domain new.example --admin-password sikrit123 --yes </dev/null 2>&1); rc=$?
[ $rc -eq 0 ] && ok "a valid .env written ahead: the install runs" \
  || { echo "$out" | sed 's/^/    │ /'; bad "valid .env written ahead: rc=$rc"; }
# (c) install.sh holds the check of update.sh byte for byte
blk() { sed -n '/^# >>> env check/,/^# <<< env check$/p' "$1"; }
blk_i=$(blk "$REAL_INSTALL"); blk_u=$(blk "$REPO_ROOT/scripts/update.sh")
{ grep -q '^check_env_templates() {' <<<"$blk_u" && grep -q '^# <<< env check$' <<<"$blk_u" && [ "$blk_i" = "$blk_u" ]; } \
  && ok "install.sh holds the .env check of update.sh byte for byte" \
  || bad "the .env check of install.sh differs from that of update.sh"
# install.sh prepares backups/pg/ with the script of update.sh
blk_d() { sed -n "/^PG_DIR_SH='set -eu$/,/{} +'$/p" "$1"; }
blk_i=$(blk_d "$REAL_INSTALL"); blk_u=$(blk_d "$REPO_ROOT/scripts/update.sh")
{ grep -q 'chown -h' <<<"$blk_u" && grep -q '^as_ids find ' <<<"$blk_u" && [ "$blk_i" = "$blk_u" ]; } \
  && ok "install.sh holds the backups/pg script of update.sh byte for byte" \
  || bad "the backups/pg script of install.sh differs from that of update.sh"
blk_p() { sed -n '/^# >>> image pins/,/^# <<< image pins$/p' "$1"; }
blk_i=$(blk_p "$REAL_INSTALL"); blk_u=$(blk_p "$REPO_ROOT/scripts/update.sh")
{ grep -q '^image_pins() {' <<<"$blk_u" && grep -q '^# <<< image pins$' <<<"$blk_u" && [ "$blk_i" = "$blk_u" ]; } \
  && ok "install.sh holds the IMAGES check of update.sh byte for byte" \
  || bad "the IMAGES check of install.sh differs from that of update.sh"

# ── 15. a download cut short runs nothing (R-2226) ──────────────────────────
# curl | bash hands over what arrived; a script cut at any line must do nothing:
# no command (PATH leads nowhere, so one would print "command not found"), no
# echo, no file. Only the shell's own complaint about the missing end may show.
CUT="$WORK/cut"; mkdir -p "$CUT"
for spec in "bash:$REPO_ROOT/scripts/install.sh" "bash:$REPO_ROOT/scripts/agent-install.sh" \
            "dash:$REPO_ROOT/scripts/agent-install-bsd.sh"; do
  sh_=${spec%%:*}; f=${spec#*:}; name=$(basename "$f")
  shell=$(command -v "$sh_") || { bad "$name: $sh_ missing, the cut test cannot run"; continue; }
  total=$(wc -l < "$f"); badcut=""; n=0
  for ((cut = 1; cut < total; cut += 7)); do
    rm -rf "$CUT/run"; mkdir "$CUT/run"; head -n "$cut" "$f" > "$CUT/part"
    out=$(cd "$CUT/run" && env -i LC_ALL=C PATH=/nonexistent "$shell" "$CUT/part" --yes </dev/null 2>&1)
    extra=$(grep -vE 'syntax error|unexpected end of file|unexpected EOF|end of file unexpected|here-document' <<<"$out" | grep -c .)
    n=$((n + 1))
    { [ "$extra" -eq 0 ] && [ -z "$(ls -A "$CUT/run")" ]; } || { badcut="line $cut: $(head -c 200 <<<"$out")"; break; }
  done
  [ -z "$badcut" ] && [ "$n" -gt 20 ] && ok "$name cut at $n points: nothing runs" || bad "$name cut short runs something, $badcut"
  # Without its last line the function is defined and never called.
  out=$(cd "$CUT/run" && head -n $((total - 1)) "$f" | env -i LC_ALL=C PATH=/nonexistent "$shell" 2>&1); rc=$?
  { [ $rc -eq 0 ] && [ -z "$out" ] && [ "$(tail -n 1 "$f")" = 'main "$@"' ]; } \
    && ok "$name without its last line: nothing runs, main \"\$@\" is that line" || bad "$name without its last line: rc=$rc $(head -c 200 <<<"$out")"
done

echo
echo "──────────────────────────────────────────"
echo "  install_test: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ] || exit 1
[ -z "$LOCALE_SKIP" ] || echo "SKIP: $LOCALE_SKIP"
[ -z "$TTY_SKIP" ] || echo "SKIP: $TTY_SKIP"
[ -z "$RESET_SKIP" ] || echo "SKIP: $RESET_SKIP"
[ -z "$LOCALE_SKIP$TTY_SKIP$RESET_SKIP" ] || exit 75
