#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# iter_flags_test.sh — the remote command scripts/vm/iter.sh builds.
#
# The failure this guards is the one stage 1 exists to remove: the wrapper used
# to read only $1, so `iter.sh quick --strict` ran the box suite WITHOUT the
# strict mode and still reported green. AH_DRY_RUN=1 prints the command and exits
# before any clone, so this runs anywhere — no Proxmox, no network, no VM.
#
# Run: bash scripts/tests/iter_flags_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail
unset AH_ONLY AH_NO_SYNC AH_REQUIRED AH_SCHEMATHESIS_EXAMPLES GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE AH_LANE

HERE=$(cd "$(dirname "$0")" && pwd)
ITER="$HERE/../vm/iter.sh"

# Claude Code exports the `env` block of .claude/settings.local.json into every
# shell, so the real Proxmox values are already here on the dev box — and that
# is exactly what would hide the CI case. The second half of this file leaves
# the dry-run path and calls iter.sh for real, which loads the provider env; a
# value that goes nowhere makes vm_load_env return before it looks for the
# gitignored file, so the ops-scripts runner (which has neither) passes too.
export AH_PVE_URL="https://iter-flags-test.invalid"

# A dry run must not reach the hypervisor — the script skips vm_load_env for
# AH_DRY_RUN. The stub is the safety net under that: should the dry-run exit ever
# regress, this test fails loudly with exit 99 instead of cloning a real VM.
SHIM=$(mktemp -d); trap 'rm -rf "$SHIM"' EXIT
printf '#!/bin/sh\necho "vm.py must not be called by this test" >&2; exit 99\n' > "$SHIM/vm.py"
chmod +x "$SHIM/vm.py"
export AH_VM_PY="$SHIM/vm.py"

# iter.sh takes the evidence from the git of the checkout it runs in, and that
# checkout need not have a usable one: a worktree synced to a box carries a .git
# file pointing at a path on the dev box, so the box runs this test with no repo
# behind it. A throwaway repo makes the result independent of where it runs.
# GIT_DIR/GIT_WORK_TREE rather than a `cd`, because iter.sh changes into its own
# checkout first.
REPO="$SHIM/repo"
{ git init -q "$REPO" && echo seed > "$REPO/seed" && git -C "$REPO" add seed \
    && git -C "$REPO" -c user.name=iter-flags-test -c user.email=iter-flags-test@invalid \
         commit -q -m seed; } || { echo "cannot create the throwaway repo" >&2; exit 1; }
export GIT_DIR="$REPO/.git" GIT_WORK_TREE="$REPO"
REPO_HEAD=$(git rev-parse HEAD)

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

dry() { OUT=$(AH_DRY_RUN=1 bash "$ITER" "$@" 2>&1); rc=$?; }

dry quick --strict
[ $rc -eq 0 ] && grep -q 'run.sh quick --strict$' <<<"$OUT" \
  && ok "--strict reaches the box" || bad "--strict lost: rc=$rc out=$OUT"

dry quick --strict --only web desktop-ui
grep -q 'run.sh quick --strict --only web desktop-ui$' <<<"$OUT" \
  && ok "--only keeps its multi-key list" || bad "flag list: $OUT"

dry unit
[ $rc -eq 0 ] && grep -q 'run.sh unit$' <<<"$OUT" \
  && ok "a bare layer is unchanged" || bad "bare layer: rc=$rc out=$OUT"

dry
[ $rc -eq 0 ] && grep -q 'run.sh quick$' <<<"$OUT" \
  && ok "no argument still means quick" || bad "default layer: rc=$rc out=$OUT"

# An argument that could break out of the remote command must never reach it.
dry 'quick; id'
[ $rc -eq 2 ] && grep -q "invalid layer" <<<"$OUT" \
  && ok "a layer carrying a command is rejected" || bad "injection via layer: rc=$rc out=$OUT"

# A forgotten layer must not lease a box just to fail there.
dry --strict
[ $rc -eq 2 ] && grep -q "invalid layer '--strict'" <<<"$OUT" \
  && ok "a flag in the layer position is rejected" || bad "flag as layer: rc=$rc out=$OUT"

dry quick --bogus
[ $rc -eq 2 ] && grep -q "unsupported flag" <<<"$OUT" \
  && ok "an unknown flag is rejected, not forwarded" || bad "unknown flag: rc=$rc out=$OUT"

# --step values carry spaces and parentheses. What matters is not HOW they are
# quoted (printf %q uses backslashes) but that the box's shell parses them back
# into ONE word — so re-parse the built command exactly as that shell would.
dry unit --step 'cargo test (desktop)'
# Guard the eval: on an unexpected output (a regressed dry run, a stub firing)
# evaluating the message itself would replace the assertion with a syntax error.
case "$OUT" in *"run.sh "*) ;; *) bad "no remote command to re-parse: $OUT"; OUT="x run.sh " ;; esac
rest="${OUT#*run.sh }"
# shellcheck disable=SC2086
eval "set -- $rest"
{ [ "$#" -eq 3 ] && [ "$1" = "unit" ] && [ "$2" = "--step" ] && [ "$3" = "cargo test (desktop)" ]; } \
  && ok "a step name with spaces re-parses as one argument" || bad "step quoting: $# args from: $rest"

# ── the part of a heavy run, and the warm slot it runs on ────────────────────
# heavy.sh runs `all` as two parts on two boxes: --part has to reach run.sh, and
# --slot picks the box without ever reaching the remote command.
dry all --strict --part gui
[ $rc -eq 0 ] && grep -q 'run.sh all --strict --part gui$' <<<"$OUT" \
  && ok "--part reaches the box" || bad "--part lost: rc=$rc out=$OUT"
dry --slot gui all --strict --part gui
[ $rc -eq 0 ] && grep -q 'run.sh all --strict --part gui$' <<<"$OUT" && ! grep -q -- '--slot' <<<"$OUT" \
  && ok "--slot is the wrapper's own: the remote command stays the same" || bad "--slot gui dry run: rc=$rc out=$OUT"
# run.sh reads an empty --part as no part and runs the whole layer — on a box
# that was meant to carry one part only.
dry all --strict --part ''
[ $rc -eq 2 ] && grep -q -- "--part needs gui or rest" <<<"$OUT" \
  && ok "an empty --part is rejected, not forwarded as the whole layer" || bad "empty --part: rc=$rc out=$OUT"
dry all --strict --part
[ $rc -eq 2 ] && grep -q -- "--part needs gui or rest" <<<"$OUT" \
  && ok "--part without a value is rejected before a box is warmed" || bad "bare --part: rc=$rc out=$OUT"
# heavy.sh leaves server-pytest out of part rest (R-1338): --exclude has to reach
# run.sh with every id, and one without an id must not warm a box to fail there.
dry all --strict --part rest --exclude server-pytest
[ $rc -eq 0 ] && grep -q 'run.sh all --strict --part rest --exclude server-pytest$' <<<"$OUT" \
  && ok "--exclude reaches the box with its id" || bad "--exclude lost: rc=$rc out=$OUT"
dry unit --exclude server-pytest schemathesis --strict
[ $rc -eq 0 ] && grep -q 'run.sh unit --exclude server-pytest schemathesis --strict$' <<<"$OUT" \
  && ok "--exclude keeps its list of ids" || bad "exclude list: rc=$rc out=$OUT"
dry all --strict --exclude
[ $rc -eq 2 ] && grep -q -- "--exclude needs at least one step id" <<<"$OUT" \
  && ok "--exclude without an id is rejected before a box is warmed" || bad "bare --exclude: rc=$rc out=$OUT"
dry all --exclude --strict
[ $rc -eq 2 ] && grep -q -- "--exclude needs at least one step id" <<<"$OUT" \
  && ok "--exclude followed by a flag is rejected too" || bad "--exclude --strict: rc=$rc out=$OUT"
dry quick --bogus
[ $rc -eq 2 ] && grep -qF -- ', --exclude)' <<<"$OUT" \
  && ok "the refusal of an unknown flag names --exclude" || bad "unknown flag message: rc=$rc out=$OUT"
# The vm.py stub answers any call with exit 99 and a line of its own, so these
# would show a lease that a wrong slot must never start.
dry --slot nope lint
[ $rc -eq 2 ] && grep -q "invalid slot 'nope'" <<<"$OUT" && ! grep -q "must not be called" <<<"$OUT" \
  && ok "an unknown slot is exit 2, and vm.py is not called" || bad "--slot nope: rc=$rc out=$OUT"
dry --slot
[ $rc -eq 2 ] && grep -q "invalid slot ''" <<<"$OUT" && ! grep -q "must not be called" <<<"$OUT" \
  && ok "--slot without a value is exit 2, and vm.py is not called" || bad "bare --slot: rc=$rc out=$OUT"
for s in gui desktop; do
  dry --slot "$s" --desktop
  [ $rc -eq 2 ] && grep -q -- "--slot does not apply to --desktop" <<<"$OUT" && ! grep -q "must not be called" <<<"$OUT" \
    && ok "--slot $s with --desktop is exit 2, and vm.py is not called" || bad "--slot $s --desktop: rc=$rc out=$OUT"
done

# ── the evidence fields the box cannot compute itself ────────────────────────
# A box need not have a usable .git (from a worktree the sync carries only a
# pointer), so head and tree_hash must ride along in the remote command; without
# them such a box returns an artifact that proves nothing.
dry quick --strict
grep -qE 'AH_HEAD=[0-9a-f]{40} ' <<<"$OUT" \
  && ok "AH_HEAD travels to the box as 40 hex" || bad "AH_HEAD: $OUT"
grep -qE 'AH_TREE_HASH=[0-9a-f]{40} ' <<<"$OUT" \
  && ok "AH_TREE_HASH travels to the box as 40 hex" || bad "AH_TREE_HASH: $OUT"
grep -q "AH_HEAD=$REPO_HEAD " <<<"$OUT" \
  && ok "AH_HEAD is the HEAD of the checkout iter.sh runs from" || bad "AH_HEAD is not $REPO_HEAD: $OUT"

# Where git has nothing to say (the box, a dead worktree pointer), the run goes
# ahead unlabelled: empty evidence is honest, and the command must not suffer.
OUT=$(GIT_DIR="$SHIM/no-repo" AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 0 ] && ! grep -qE 'AH_HEAD=|AH_TREE_HASH=' <<<"$OUT" && grep -q 'run.sh quick --strict$' <<<"$OUT" \
  && ok "without a usable git the command runs without evidence" || bad "no git: rc=$rc out=$OUT"

# Under AH_NO_SYNC the box keeps an OLDER tree — labelling it with today's hash
# would be a run claiming a tree it never saw.
OUT=$(AH_NO_SYNC=1 AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
grep -q 'AH_HEAD=' <<<"$OUT" && bad "AH_NO_SYNC still labelled the run" \
  || ok "AH_NO_SYNC passes no evidence at all"
grep -q 'run.sh quick --strict' <<<"$OUT" \
  && ok "AH_NO_SYNC leaves the command otherwise intact" || bad "no-sync command: $OUT"

# AH_REQUIRED rides along like AH_ONLY: forwarded when set, rejected when it could
# break out of the remote command, absent when unset (run.sh then derives the set).
OUT=$(AH_REQUIRED="ruff go-agent" AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "AH_REQUIRED='ruff go-agent' bash scripts/tests/run.sh quick --strict" <<<"$OUT" \
  && ok "AH_REQUIRED is forwarded to the box" || bad "AH_REQUIRED forwarding: rc=$rc out=$OUT"
OUT=$(AH_REQUIRED="ruff'; id; echo '" AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 2 ] && grep -q "invalid AH_REQUIRED" <<<"$OUT" \
  && ok "an AH_REQUIRED that closes the quote is rejected" || bad "injection via AH_REQUIRED: rc=$rc out=$OUT"
dry quick --strict
grep -q "AH_REQUIRED=" <<<"$OUT" && bad "AH_REQUIRED appears although unset" || ok "unset AH_REQUIRED stays absent"

# The schemathesis budget rides along for the same reason: heavy.sh sets 100 for
# the weekly box run, and a variable that never leaves this shell would let the
# box fuzz with the local default of 5 under a report that claims a deep run.
OUT=$(AH_SCHEMATHESIS_EXAMPLES=100 AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "AH_SCHEMATHESIS_EXAMPLES='100'" <<<"$OUT" \
  && ok "the schemathesis budget is forwarded to the box" \
  || bad "AH_SCHEMATHESIS_EXAMPLES forwarding: rc=$rc out=$OUT"
OUT=$(AH_SCHEMATHESIS_EXAMPLES="20abc" AH_DRY_RUN=1 bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 2 ] && grep -q "invalid AH_SCHEMATHESIS_EXAMPLES" <<<"$OUT" \
  && ok "a non-numeric schemathesis budget is rejected" \
  || bad "AH_SCHEMATHESIS_EXAMPLES validation: rc=$rc out=$OUT"
dry quick --strict
grep -q "AH_SCHEMATHESIS_EXAMPLES=" <<<"$OUT" \
  && bad "AH_SCHEMATHESIS_EXAMPLES appears although unset" \
  || ok "unset schemathesis budget stays absent"

# ── what actually reaches vm.py ──────────────────────────────────────────────
# The dry run proves the REMOTE command; these prove the wrapper's own argument
# list, which the migration to vm.py rewrote from scratch. A missing --extend
# lets the warm box expire mid-session, a missing --out loses the screenshots of
# a failed journey, and a wrong --timeout kills a long layer mid-suite and reads
# exactly like a red test. The recorder replaces vm.py; warm.sh runs for real
# against it and finds the slot below already warm, so nothing is cloned.
REC="$SHIM/rec.log"
export FAKE_LOG="$REC"
cat > "$SHIM/vm.py" <<'REC_EOF'
#!/usr/bin/env bash
set -u
printf '%s\n' "$*" >> "$FAKE_LOG"
case "${1:-}" in
  list) [ "${2:-}" = "--json" ] && printf '%s\n' \
          '{"vms": [{"vmid": 3001, "status": "running", "lane": "main", "role": "desktop", "name": "ah-desktop-main-0001", "scenario": ""}, {"vmid": 3002, "status": "running", "lane": "main", "role": "server", "name": "ah-server-main-0002", "scenario": ""}]}' \
                               || echo "2 ours, 0 not ours" ;;
  run)  exit "${FAKE_RUN_RC:-0}" ;;
esac
exit 0
REC_EOF
chmod +x "$SHIM/vm.py"
export AH_VM_STATE_DIR="$SHIM/state"; mkdir -p "$AH_VM_STATE_DIR"
echo "desktop=3001" > "$AH_VM_STATE_DIR/warm.env"
export AH_OUT_DIR="$SHIM/out"

: > "$REC"; OUT=$(bash "$ITER" quick --strict 2>&1); rc=$?
[ $rc -eq 0 ] && ok "a green box run is green here" || bad "layer run: rc=$rc out=$OUT"
grep -q "^run 3001 --sync --timeout 3000 --out $AH_OUT_DIR --extend 8h --expect-name ah-desktop-main-0001 -- bash scripts/vm/box_space.sh; AH_ALLOW_REAL=1 AH_CAPTURE=1 .*bash scripts/tests/run.sh quick --strict$" "$REC"   && ok "the layer run syncs, extends the lease and pulls the artifacts"   || bad "run args: $(grep '^run' "$REC")"
[ -f "$AH_OUT_DIR/last.out.log" ] && ok "the box output is kept as a file for heavy.sh"   || bad "no $AH_OUT_DIR/last.out.log"

: > "$REC"; bash "$ITER" all --strict >/dev/null 2>&1
grep -q -- '--timeout 9000 ' "$REC" && ok "the 'all' layer gets its own headroom"   || bad "all timeout: $(grep '^run' "$REC")"

: > "$REC"; AH_NO_SYNC=1 bash "$ITER" quick >/dev/null 2>&1
grep -q -- '--sync' "$REC" && bad "AH_NO_SYNC still synced: $(grep '^run' "$REC")"   || ok "AH_NO_SYNC drops the sync"
# Without the sync the box runs the tree it last got, not this checkout: the green
# line has to say so, or a retry after an edit reads as green for code that never ran
# (R-2426). The synced run above must not carry the note.
OUT=$(AH_NO_SYNC=1 bash "$ITER" quick 2>&1); rc=$?
LINE=$(grep -F 'green' <<<"$OUT")
{ [ $rc -eq 0 ] && grep -qF 'AH_NO_SYNC' <<<"$LINE" && grep -qF 'not this checkout' <<<"$LINE"; } \
  && ok "AH_NO_SYNC: the green line names the unsynced box tree" || bad "no-sync green line: rc=$rc [$LINE]"
OUT=$(AH_NO_SYNC=1 bash "$ITER" --cmd 'echo hi' 2>&1); rc=$?
LINE=$(grep -F 'green' <<<"$OUT")
{ [ $rc -eq 0 ] && grep -qF 'not this checkout' <<<"$LINE"; } \
  && ok "AH_NO_SYNC: the green line of --cmd names it too" || bad "no-sync --cmd green line: rc=$rc [$LINE]"
OUT=$(bash "$ITER" quick 2>&1); rc=$?
LINE=$(grep -F 'green' <<<"$OUT")
{ [ $rc -eq 0 ] && [ -n "$LINE" ] && ! grep -qF 'not this checkout' <<<"$LINE"; } \
  && ok "a synced run's green line carries no such note" || bad "synced green line: rc=$rc [$LINE]"

: > "$REC"; OUT=$(bash "$ITER" --cmd 'echo hi' 2>&1); rc=$?
[ $rc -eq 0 ] && grep -qE "^run 3001 --sync --timeout 3000 .* -- .*echo hi$" "$REC"   && ok "--cmd runs the command with the box venv bridged" || bad "--cmd: rc=$rc $(grep '^run' "$REC")"

# vm.py answers infrastructure with 74, and heavy.sh sorts that away as `infra`
# instead of reporting a test that never ran — so the wrapper must not flatten
# every failure to 1 the way the old one did.
: > "$REC"; OUT=$(FAKE_RUN_RC=74 bash "$ITER" quick 2>&1); rc=$?
[ $rc -eq 74 ] && ok "exit 74 reaches the caller unchanged" || bad "74 passthrough: rc=$rc"
: > "$REC"; OUT=$(FAKE_RUN_RC=1 bash "$ITER" quick 2>&1); rc=$?
[ $rc -eq 1 ] && grep -q "vm.py ssh 3001" <<<"$OUT" \
  && ok "a red run names the kept box" || bad "red run: rc=$rc out=$OUT"

# ── the desktop stage: an empty credential must not shift the arguments ──────
# `vm.py run` joins its command with spaces, so passing the four values as
# separate arguments would drop an empty password and slide the monitor key into
# its place — the box would authenticate with the wrong secret and the failure
# would look like a broken login.
printf 'desktop=3001\nserver=3002\nserver_ip=192.0.2.5\nserver_admin_pw=\nserver_monitor_key=k7\n' \
  > "$AH_VM_STATE_DIR/warm.env"
: > "$REC"; bash "$ITER" --desktop >/dev/null 2>&1
grep -qF "box_desktopbox.sh '192.0.2.5' '' 'k7'" "$REC" \
  && ok "an empty password keeps its place in the argument list" \
  || bad "desktop args: $(grep '^run' "$REC")"

# ── box_space.sh: the warm box makes room before the suite (R-2569) ──────────
# df is a shim: the first call reports $1 GiB, every later one 12.
BOXTREE="$SHIM/box"; TGT="$BOXTREE/apps/desktop/src-tauri/target"
mkdir -p "$BOXTREE/scripts/vm" "$SHIM/bin"
cp "$HERE/../vm/box_space.sh" "$BOXTREE/scripts/vm/"
cat > "$SHIM/bin/df" <<'DF_EOF'
#!/bin/sh
echo Avail
if [ -e "$DF_SEEN" ]; then echo " 12G"; else : > "$DF_SEEN"; echo " ${DF_FIRST}G"; fi
DF_EOF
chmod +x "$SHIM/bin/df"
space() {  # space <GiB free>
  rm -f "$SHIM/df.seen"; mkdir -p "$TGT/debug"; touch "$BOXTREE/apps/desktop/src-tauri/keep"
  OUT=$(DF_FIRST="$1" DF_SEEN="$SHIM/df.seen" PATH="$SHIM/bin:$PATH" bash "$BOXTREE/scripts/vm/box_space.sh" 2>&1); rc=$?
}
space 4
{ [ $rc -eq 0 ] && [ ! -e "$TGT" ] && [ -e "$BOXTREE/apps/desktop/src-tauri/keep" ] && grep -qF '4 GiB free' <<<"$OUT"; } \
  && ok "box_space.sh: below 5 GiB the desktop target/ goes, and it says so" || bad "box_space 4: rc=$rc out=$OUT"
# What rm cannot take, as files of root in target/, must not end it before the hint (R-2599).
printf '#!/bin/sh\necho "rm: cannot remove" >&2; exit 1\n' > "$SHIM/bin/rm"; chmod +x "$SHIM/bin/rm"
printf '#!/bin/sh\necho Avail; echo " 4G"\n' > "$SHIM/bin/df.full"; chmod +x "$SHIM/bin/df.full"
cp "$SHIM/bin/df" "$SHIM/df.keep"; cp "$SHIM/bin/df.full" "$SHIM/bin/df"
space 4
cp "$SHIM/df.keep" "$SHIM/bin/df"; command rm -f "$SHIM/bin/rm"
{ [ $rc -eq 0 ] && grep -qF 'replace the box: bash scripts/vm/reap.sh' <<<"$OUT"; } \
  && ok "box_space.sh: a failed removal still names the way out" || bad "box_space rm: rc=$rc out=$OUT"
space 5
{ [ $rc -eq 0 ] && [ -d "$TGT/debug" ] && [ -z "$OUT" ]; } \
  && ok "box_space.sh: with 5 GiB free nothing is touched" || bad "box_space 5: rc=$rc out=$OUT"

echo ""
echo "iter_flags_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
