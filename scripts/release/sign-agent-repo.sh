#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# sign-agent-repo.sh — builds the GPG-signed agent package repo of a release as one asset
# under release/.
# Runs inside the signing tools image, started by release.yml with the checkout at /work, no
# network and no capabilities; the key arrives only as an environment variable (R-1874).

set -euo pipefail
TAG="${GITHUB_REF_NAME}"; VER="${TAG#v}"
GNUPGHOME="$(mktemp -d)"; export GNUPGHOME; chmod 700 "$GNUPGHOME"
# The decrypted repo signing key lives here — drop it when the step ends (even
# on failure) so it isn't on disk while later third-party steps run (3.53).
trap 'rm -rf "$GNUPGHOME"' EXIT
printf '%s' "$REPO_GPG_PRIVATE_KEY" | base64 -d | gpg --batch --import 2>/dev/null \
  || { echo "::error::REPO_GPG_PRIVATE_KEY must be base64 of an exported secret key: gpg --export-secret-keys --armor <KEYID> | base64 -w0"; exit 1; }
KEY_ID="$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr:/{print $10; exit}')"
# Assert the imported key matches the fingerprint pinned in the docs + client
# setup (docs/admin/agent-deployment.html). A rotated/wrong/typo'd secret would
# otherwise sign with a key the fleet's pinned keyring rejects (apt update
# breaks), unnoticed until the field instead of failing here in CI (4.24).
EXPECTED_FPR="912E1EC637F49C978EAD47DF926B404297E9DC1C"
[ "$KEY_ID" = "$EXPECTED_FPR" ] || { echo "::error::imported signing key $KEY_ID != pinned $EXPECTED_FPR — wrong REPO_GPG_PRIVATE_KEY? (keep in sync with docs/admin/agent-deployment)"; exit 1; }
DEB="$(ls artifacts/agent/adminhelper-agent_*_amd64.deb | head -1)"
RPM="$(ls artifacts/agent/adminhelper-agent-*.x86_64.rpm | head -1)"
VERSION="$VER" REPO_GPG_KEY_ID="$KEY_ID" OUT_DIR=repo DEB="$DEB" RPM="$RPM" \
  bash apps/agent/build-repo.sh
# The FreeBSD pkg repo of the step before; the :8445 repo plane serves /freebsd/.
cp -a pkg-out/freebsd repo/freebsd
# The signed Windows update set of the step before; served as /windows/.
cp -a windows-out repo/windows
# Owner 0:0 instead of the builder's id, as in the runtime bundle (R-2445).
tar czf "release/adminhelper-agent-repo-${TAG}.tar.gz" --owner=0 --group=0 --numeric-owner -C repo .
# Also publish the archive keyring as its OWN asset — a second, independent
# channel so an admin can fetch it and fingerprint-verify it against
# SHA256SUMS + minisign, instead of only trusting the certless :8445 repo
# plane it is meant to authenticate (3.21).
cp repo/apt/adminhelper-archive-keyring.gpg release/
# sed (not head) reads the whole stream, so tar never gets SIGPIPE — `tar | head`
# under `set -o pipefail` fails the step with exit 2 once the listing exceeds 10 lines.
echo "=== agent repo bundle ==="; tar tzf "release/adminhelper-agent-repo-${TAG}.tar.gz" | sed -n '1,10p'
