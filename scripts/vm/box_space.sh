#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# box_space.sh — runs ON a warm box, before the suite (scripts/vm/iter.sh). cargo never deletes
# old build output: after two toolchains the desktop's target/ held 14 of 30 GiB, and the first
# step that installs packages failed with "No space left on device" (R-2569). Below the threshold
# target/ goes; the next build is a cold one. Above it nothing happens.
set -euo pipefail
cd "$(dirname "$0")/../.."
TARGET="apps/desktop/src-tauri/target"
MIN_GIB=5

free_gib() { df --output=avail -BG . | tail -1 | tr -dc '0-9'; }

FREE="$(free_gib)"
[ "$FREE" -lt "$MIN_GIB" ] || exit 0
echo "== box space: ${FREE} GiB free, less than ${MIN_GIB} — removing $TARGET (the next desktop build is cold) =="
rm -rf -- "$TARGET" || true  # files of root may stay; the check below says so
FREE="$(free_gib)"
[ "$FREE" -ge "$MIN_GIB" ] || echo "WARN: still only ${FREE} GiB free — replace the box: bash scripts/vm/reap.sh"
