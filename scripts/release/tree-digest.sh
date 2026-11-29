#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# tree-digest.sh <dir> — one SHA-256 over every file below <dir>: the line "<sha256>  <path>"
# per file, paths relative to <dir>, byte-sorted. A release job prints it as a job output before
# it uploads <dir>; the release job recomputes it over the downloaded artifact before it signs
# (R-1839). The lines are built here rather than taken from `sha256sum <files>`, which marks
# binary mode with '*' on Windows (Git Bash) and would differ from the same files on Linux.
# Fails on a missing or empty directory: an artifact without files is no artifact to vouch for.
# Fails on a path with a line break or CR: one line per file is unambiguous only without them.
set -euo pipefail
shopt -s inherit_errexit

dir="${1:?usage: tree-digest.sh <dir>}"
[ -d "$dir" ] || { echo "tree-digest: $dir is no directory" >&2; exit 1; }
cd "$dir"
# Set here, not inside the substitution below: Git Bash (Cygwin bash) reads $'\r' there as an
# empty string, and *$'\r'* matched every path (probe runs on the Windows runner).
nl=$'\n' cr=$'\r'
list="$(find . -type f -print0 | LC_ALL=C sort -z | while IFS= read -r -d '' f; do
    case "$f" in *"$nl"* | *"$cr"*) echo "tree-digest: line break in a path below $dir" >&2; exit 1 ;; esac
    printf '%s  %s\n' "$(sha256sum < "$f" | cut -d' ' -f1)" "$f"
done)"
[ -n "$list" ] || { echo "tree-digest: $dir holds no file" >&2; exit 1; }
printf '%s\n' "$list" | sha256sum | cut -d' ' -f1
