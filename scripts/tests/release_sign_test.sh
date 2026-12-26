#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# release_sign_test.sh - the three signing wrappers of release.yml with throwaway keys, each in
# a tree of its own with stubs in place of the build scripts (R-2378): a malformed secret and a
# foreign key stop the step, the good case signs, and no decrypted key stays on disk.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
for tool in minisign gpg; do
    command -v "$tool" >/dev/null || { echo "SKIP: $tool missing"; exit 75; }
done

T="$(mktemp -d)"
trap 'GNUPGHOME="$T/gpg" gpgconf --kill all >/dev/null 2>&1; rm -rf "$T"' EXIT
pass=0 fail=0
ok()  { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }

minisign -G -W -p "$T/pin.pub" -s "$T/pin.key" >/dev/null </dev/null
minisign -G -W -p "$T/other.pub" -s "$T/other.key" >/dev/null </dev/null
PUB="$(sed -n 2p "$T/pin.pub")"

# tree <dir> - an empty checkout with the pinned public key where the wrappers read it
tree() {
    mkdir -p "$1/scripts/release" "$1/apps/agent" "$1/release" "$1/tmp"
    printf 'MINISIGN_PUBKEY="%s"\n' "$PUB" > "$1/scripts/update.sh"
    cp "$ROOT"/scripts/release/sign-*.sh "$1/scripts/release/"
}
# run <dir> <script> [VAR=value…] - the wrapper as release.yml starts it, temp files inside <dir>
run() {
    local dir="$1" script="$2"; shift 2
    (cd "$dir" && env TMPDIR="$dir/tmp" "$@" bash "scripts/release/$script" </dev/null >"$dir/out.log" 2>&1)
}
# refused <dir> <rc> <message> <label>
refused() {
    if [ "$2" -ne 0 ] && grep -qF "$3" "$1/out.log"; then ok "$4"; else bad "$4: rc=$2 $(tail -5 "$1/out.log")"; fi
}
# no_key_left <dir> <label> - the wrapper's temp directory is gone with everything in it
no_key_left() {
    [ -z "$(ls -A "$1/tmp")" ] && ok "$2: no key left on disk" || bad "$2: left in TMPDIR: $(ls -AR "$1/tmp")"
}
b64() { base64 -w0 "$1"; }

echo "sign-sha256sums.sh"
D="$T/sums"; tree "$D"; echo 'abc  file' > "$D/release/SHA256SUMS"
rc=0; run "$D" sign-sha256sums.sh MINISIGN_SECRET_KEY="$(b64 "$T/pin.key")" || rc=$?
{ [ "$rc" -eq 0 ] && minisign -V -q -P "$PUB" -m "$D/release/SHA256SUMS" -x "$D/release/SHA256SUMS.minisig" >/dev/null; } \
    && ok "signs SHA256SUMS with the pinned key" || bad "happy path: rc=$rc $(cat "$D/out.log")"
no_key_left "$D" "happy path"
rc=0; run "$D" sign-sha256sums.sh MINISIGN_SECRET_KEY='not base64 !' || rc=$?
refused "$D" "$rc" "must be the base64 of the key file" "a secret that is not base64 is refused"
no_key_left "$D" "malformed secret"
rc=0; run "$D" sign-sha256sums.sh MINISIGN_SECRET_KEY="$(b64 "$T/other.key")" || rc=$?
refused "$D" "$rc" "does not verify against the public key pinned" "a key other than the pinned one is refused"
no_key_left "$D" "foreign key"
: > "$D/scripts/update.sh"
rc=0; run "$D" sign-sha256sums.sh MINISIGN_SECRET_KEY="$(b64 "$T/pin.key")" || rc=$?
refused "$D" "$rc" "no MINISIGN_PUBKEY pinned" "a missing pin is refused"

echo "sign-windows-update-set.sh"
D="$T/win"; tree "$D"
cat > "$D/apps/agent/build-windows-update.sh" <<'STUB'
printf '%s\n' "$VERSION" "$OUT_DIR" "$AGENT_EXE" "$FRPC_EXE" > call.log
cp "$MINISIGN_KEY" key.seen
STUB
rc=0; run "$D" sign-windows-update-set.sh GITHUB_REF_NAME=v1.2.3 MINISIGN_SECRET_KEY="$(b64 "$T/pin.key")" || rc=$?
want="1.2.3
windows-out
artifacts/agent/adminhelper-agent-windows-x86_64.exe
artifacts/agent/frpc-windows-x86_64.exe"
[ "$rc" -eq 0 ] && [ "$(cat "$D/call.log")" = "$want" ] && ok "hands version and binaries to the build script" \
    || bad "happy path: rc=$rc call=[$(cat "$D/call.log" 2>/dev/null)] $(cat "$D/out.log")"
cmp -s "$D/key.seen" "$T/pin.key" && ok "the build script gets the decoded key" || bad "the key file differs"
no_key_left "$D" "happy path"
rc=0; run "$D" sign-windows-update-set.sh GITHUB_REF_NAME=v1.2.3 MINISIGN_SECRET_KEY='not base64 !' || rc=$?
refused "$D" "$rc" "must be the base64 of the key file" "a secret that is not base64 is refused"
no_key_left "$D" "malformed secret"
echo 'exit 7' > "$D/apps/agent/build-windows-update.sh"
rc=0; run "$D" sign-windows-update-set.sh GITHUB_REF_NAME=v1.2.3 MINISIGN_SECRET_KEY="$(b64 "$T/pin.key")" || rc=$?
[ "$rc" -eq 7 ] && ok "a failing build fails the step" || bad "failing build: rc=$rc"
no_key_left "$D" "failing build"

echo "sign-agent-repo.sh"
export GNUPGHOME="$T/gpg"; mkdir -m 700 "$GNUPGHOME"
gpg --batch --passphrase '' --quick-generate-key "throwaway <release-sign@test.invalid>" rsa2048 sign never >/dev/null 2>&1
FPR="$(gpg --list-secret-keys --with-colons 2>/dev/null | awk -F: '/^fpr:/{print $10; exit}')"
SECRET="$(gpg --export-secret-keys --armor "$FPR" 2>/dev/null | base64 -w0)"
unset GNUPGHOME
agent_tree() {
    tree "$1"
    mkdir -p "$1/artifacts/agent" "$1/pkg-out/freebsd" "$1/windows-out"
    : > "$1/artifacts/agent/adminhelper-agent_1.2.3_amd64.deb"
    : > "$1/artifacts/agent/adminhelper-agent-1.2.3-1.x86_64.rpm"
    echo pkg > "$1/pkg-out/freebsd/meta"
    echo set > "$1/windows-out/VERSION"
    cat > "$1/apps/agent/build-repo.sh" <<'STUB'
printf '%s\n' "$VERSION" "$REPO_GPG_KEY_ID" "$DEB" "$RPM" > call.log
mkdir -p "$OUT_DIR/apt"
echo keyring > "$OUT_DIR/apt/adminhelper-archive-keyring.gpg"
STUB
}
D="$T/repo-foreign"; agent_tree "$D"
rc=0; run "$D" sign-agent-repo.sh GITHUB_REF_NAME=v1.2.3 REPO_GPG_PRIVATE_KEY="$SECRET" || rc=$?
refused "$D" "$rc" "!= pinned" "a key with another fingerprint than the pinned one is refused"
[ ! -e "$D/call.log" ] && ok "nothing is built with it" || bad "the repo was built with a foreign key"
no_key_left "$D" "foreign key"
rc=0; run "$D" sign-agent-repo.sh GITHUB_REF_NAME=v1.2.3 REPO_GPG_PRIVATE_KEY='not base64 !' || rc=$?
refused "$D" "$rc" "must be base64 of an exported secret key" "a secret that is not base64 is refused"
no_key_left "$D" "malformed secret"

# The good case pins the throwaway fingerprint in this copy only: the script has no override.
D="$T/repo"; agent_tree "$D"
sed -i "s/^EXPECTED_FPR=.*/EXPECTED_FPR=\"$FPR\"/" "$D/scripts/release/sign-agent-repo.sh"
rc=0; run "$D" sign-agent-repo.sh GITHUB_REF_NAME=v1.2.3 REPO_GPG_PRIVATE_KEY="$SECRET" || rc=$?
want="1.2.3
$FPR
artifacts/agent/adminhelper-agent_1.2.3_amd64.deb
artifacts/agent/adminhelper-agent-1.2.3-1.x86_64.rpm"
[ "$rc" -eq 0 ] && [ "$(cat "$D/call.log")" = "$want" ] && ok "builds the repo with the pinned key" \
    || bad "happy path: rc=$rc call=[$(cat "$D/call.log" 2>/dev/null)] $(cat "$D/out.log")"
bundle="$D/release/adminhelper-agent-repo-v1.2.3.tar.gz"
listing="$(tar tzf "$bundle" 2>/dev/null)"
for member in ./apt/adminhelper-archive-keyring.gpg ./freebsd/meta ./windows/VERSION; do
    grep -qxF "$member" <<<"$listing" && ok "the bundle holds $member" || bad "bundle lacks $member: $listing"
done
owners="$(tar tvzf "$bundle" --numeric-owner 2>/dev/null | awk '{print $2}' | sort -u)"
[ "$owners" = "0/0" ] && ok "the bundle belongs to 0:0" || bad "owners in the bundle: $owners"
cmp -s "$D/release/adminhelper-archive-keyring.gpg" "$D/repo/apt/adminhelper-archive-keyring.gpg" \
    && ok "the keyring is an asset of its own" || bad "no keyring asset"
no_key_left "$D" "happy path"

echo ""
echo "release_sign_test: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
