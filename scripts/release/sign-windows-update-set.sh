#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# sign-windows-update-set.sh — builds the minisign-signed Windows update set of a release
# into windows-out/.
# Runs inside the signing tools image, started by release.yml with the checkout at /work, no
# network and no capabilities; the key arrives only as an environment variable (R-1874).

set -euo pipefail
KEYDIR="$(mktemp -d)"; chmod 700 "$KEYDIR"
trap 'rm -rf "$KEYDIR"' EXIT
printf '%s' "$MINISIGN_SECRET_KEY" | base64 -d > "$KEYDIR/minisign.key" 2>/dev/null \
  || { echo "::error::MINISIGN_SECRET_KEY must be the base64 of the key file: base64 -w0 minisign.key"; exit 1; }
VERSION="${GITHUB_REF_NAME#v}" MINISIGN_KEY="$KEYDIR/minisign.key" OUT_DIR=windows-out \
  AGENT_EXE=artifacts/agent/adminhelper-agent-windows-x86_64.exe \
  FRPC_EXE=artifacts/agent/frpc-windows-x86_64.exe \
  bash apps/agent/build-windows-update.sh
