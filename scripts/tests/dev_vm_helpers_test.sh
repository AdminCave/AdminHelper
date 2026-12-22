#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# dev_vm_helpers_test.sh — hermetic test for scripts/dev/format-file.sh and
# scripts/vm/bake.sh.
#
# format-file.sh is the PostToolUse hook that formats a file after Edit/Write: it
# takes the path as $1 or from the hook JSON on stdin, picks the formatter by
# extension and always exits 0. bake.sh wraps `vm.py bake`: it refuses an unknown
# profile and passes vm.py's exit code on. Formatters and vm.py are shims on PATH
# (AH_VM_PY for vm.py); no network, no VM, no token.
#
# Run: bash scripts/tests/dev_vm_helpers_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail
# The real Proxmox values may be exported into every shell; bake.sh must never
# reach them, the vm.py shim stands in for all of it.
unset AH_LANE AH_PVE_URL AH_PVE_NODE AH_PVE_TOKEN AH_PVE_CA AH_PVE_STORAGE \
      AH_PVE_BRIDGE AH_PVE_POOL AH_PVE_VMID_RANGE AH_VM_MAX AH_VM_SSH_KEY

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
FORMAT="$REPO_ROOT/scripts/dev/format-file.sh"
BAKE="$REPO_ROOT/scripts/vm/bake.sh"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin"
CALLS="$WORK/calls"
# Every formatter the hook may call: record the call, touch nothing.
for t in ruff gofmt prettier rustfmt; do
  printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "$t" "$CALLS" > "$WORK/bin/$t"
  chmod +x "$WORK/bin/$t"
done
fmt() { : > "$CALLS"; PATH="$WORK/bin:$PATH" bash "$FORMAT" "$@"; rc=$?; }

# ── format-file.sh ──────────────────────────────────────────────────────────
echo "── format-file.sh ──"
for pair in "a.py:ruff format -q" "a.go:gofmt -w" "a.ts:prettier --write" "a.svelte:prettier --write" \
            "a.rs:rustfmt --edition 2021"; do
  f="${pair%%:*}"; want="${pair#*:}"
  : > "$WORK/$f"
  fmt "$WORK/$f" </dev/null
  [ $rc -eq 0 ] && grep -qx "$want $WORK/$f" "$CALLS" && [ "$(wc -l < "$CALLS")" = 1 ] \
    && ok "$f -> $want" || bad "$f: rc=$rc calls=$(cat "$CALLS")"
done
: > "$WORK/a.txt"
fmt "$WORK/a.txt" </dev/null
[ $rc -eq 0 ] && [ ! -s "$CALLS" ] && ok "an unknown extension calls no formatter" || bad "txt: rc=$rc $(cat "$CALLS")"
fmt "$WORK/missing.py" </dev/null
[ $rc -eq 0 ] && [ ! -s "$CALLS" ] && ok "a missing file: exit 0, nothing called" || bad "missing: rc=$rc $(cat "$CALLS")"
# Hook mode: no argument, the path comes from tool_input.file_path.
fmt <<<"{\"tool_name\":\"Edit\",\"tool_input\":{\"file_path\" : \"$WORK/a.py\",\"old_string\":\"x\"}}"
[ $rc -eq 0 ] && grep -qx "ruff format -q $WORK/a.py" "$CALLS" && ok "hook JSON on stdin names the file" \
  || bad "hook: rc=$rc $(cat "$CALLS")"
fmt <<<'{"tool_name":"Edit","tool_input":{}}'
[ $rc -eq 0 ] && [ ! -s "$CALLS" ] && ok "hook JSON without a path: exit 0, nothing called" || bad "no path: rc=$rc"
# A formatter that fails must not fail the hook: the edit already happened.
printf '#!/bin/sh\necho "ruff $*" >> "%s"; exit 3\n' "$CALLS" > "$WORK/bin/ruff"
fmt "$WORK/a.py" </dev/null
[ $rc -eq 0 ] && grep -q '^ruff ' "$CALLS" && ok "a failing formatter still exits 0" || bad "failing: rc=$rc"

# ── bake.sh ─────────────────────────────────────────────────────────────────
echo "── bake.sh ──"
export AH_VM_STATE_DIR="$WORK/state" AH_PVE_URL="https://192.0.2.10:8006" AH_VM_PY="$WORK/vmpy"
vmpy() { printf '#!/bin/sh\necho "vm.py $*" >> "%s"\n%s\n' "$CALLS" "$1" > "$AH_VM_PY"; chmod +x "$AH_VM_PY"; }
bake() { : > "$CALLS"; OUT=$(bash "$BAKE" "$@" 2>&1); rc=$?; }

vmpy 'echo "template 9001 baked"; exit 0'
bake nonsense
[ $rc -eq 2 ] && grep -q '^usage: bake.sh' <<<"$OUT" && [ ! -s "$CALLS" ] \
  && ok "an unknown profile -> 2, vm.py not called" || bad "profile: rc=$rc $OUT"
bake
[ $rc -eq 2 ] && [ ! -s "$CALLS" ] && ok "no profile -> 2" || bad "bare: rc=$rc"
bake linux-full
[ $rc -eq 0 ] && grep -qx 'vm.py bake --profile linux-full' "$CALLS" \
  && grep -q '^baked linux-full: template 9001 baked' <<<"$OUT" && [ -s "$WORK/state/bake-linux-full.log" ] \
  && ok "linux-full: vm.py bake, its last line reported, the log kept" || bad "full: rc=$rc $OUT"
vmpy 'echo "clone failed" >&2; exit 4'
bake linux-server
[ $rc -eq 4 ] && grep -q '^bake linux-server FAILED after .* (exit 4)' <<<"$OUT" && ! grep -q '^baked' <<<"$OUT" \
  && ok "a failing bake passes vm.py's exit on" || bad "fail: rc=$rc $OUT"

# Registered, or the block never runs it.
LIST="$(sed -n '/^AH_SCRIPT_TESTS_DEFAULT=/,/"$/p' "$REPO_ROOT/scripts/tests/run.sh")"
grep -qw 'dev_vm_helpers_test' <<<"$LIST" && ok "registered in AH_SCRIPT_TESTS_DEFAULT" || bad "not registered"

echo "dev_vm_helpers_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
