#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# heavy.sh — the terminal entrypoint of the heavy tier (stage 3).
#
#   bash scripts/tests/heavy.sh all|capstone|weekly [--base <sha>] [--no-second-vm]
#                                 [--notify]
#
#     all       scripts/vm/warm.sh desktop, then two parts at once on two boxes:
#                 rest  scripts/vm/iter.sh all --strict --part rest --exclude server-pytest
#                       (the CI runs the server suite on every main commit)
#                 gui   scripts/vm/warm.sh gui -> iter.sh --slot gui all --strict --part gui
#               no GUI box after a retry: part gui after part rest, on the desktop box
#               PASS only with both parts green
#     capstone  scripts/tests/multibox.sh --capstone --strict
#     weekly    all, then capstone — serially, capstone only after `all` has a
#               verdict (seven VMs must not burn into an already-known failure)
#
# Nothing here starts by itself: Kevin runs it, usually in tmux —
#   tmux new -d -s ah-weekly 'bash scripts/tests/heavy.sh weekly'
# — and reads the report afterwards.
#
# A WRAPPER, on purpose. Every VM operation goes through the warm/iter/multibox
# scripts — that is what let stage 2b swap the VM tool underneath while this
# file kept reading the same summary lines. heavy.sh owns the bookkeeping:
# what ran, what it said VERBATIM, and where the evidence is.
#
# Results land in $AH_OUT_DIR/weekly/<jjjj-mm-tt-hhmm>/ (report.md + the pulled
# artifacts), the history in tasks/private/history.csv — a report never contains a
# judgement, only facts.
#
# Exit: 0 = PASS · 1 = FAIL · 2 = usage · 74 = UNVERIFIED (infrastructure: the run
# could not happen, so nothing about the code was learned). The distinction is the
# whole point — "SKIP heisst nicht verifiziert" (CLAUDE.md).
#
# Overrides for the hermetic test (heavy_test.sh), never for real runs:
#   AH_HEAVY_WRAPPERS  one directory holding warm.sh / iter.sh / reap.sh /
#                      multibox.sh (really scripts/vm and scripts/tests)
#   AH_PRIVATE_DIR     the private repo (default tasks/private)
#   AH_OUT_DIR         output root (default .ah-out)
#   AH_HEAVY_ROOT      the checkout to worktree from (default: this repo) — the
#                      second-VM check adds and removes a git worktree, which a
#                      test must never do in the developer's own tree

set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/vm/lib.sh
. "$DIR/../vm/lib.sh"
ROOT="${AH_HEAVY_ROOT:-$VM_ROOT}"; cd "$ROOT" || exit 1

MODE=""; BASE=""; SECOND_VM=1; NOTIFY=0
usage() {
  echo "usage: heavy.sh all|capstone|weekly [--base <sha>] [--no-second-vm] [--notify]"
  exit 2
}
while [ $# -gt 0 ]; do
  case "$1" in
    --base) shift; [ $# -gt 0 ] || usage; BASE="$1" ;;
    --no-second-vm) SECOND_VM=0 ;;
    --notify) NOTIFY=1 ;;
    --*) echo "unknown flag: $1"; usage ;;
    *) [ -z "$MODE" ] || { echo "unexpected argument: $1 (mode is already '$MODE')"; usage; }
       MODE="$1" ;;
  esac
  shift
done
case "$MODE" in all|capstone|weekly) ;; *) usage ;; esac

# The box decides its own required set. AH_REQUIRED in this shell is the DEV
# BOX's (from .devenv.sh: no display, the heavy steps run on VMs, so no heavy ids) and
# iter.sh forwards it verbatim — on the box it would then exempt every
# heavy step from --strict, and a self-SKIP of upgrade-path would stay green.
# Unset => run.sh derives the layer's full set; AH_REQUIRED_BOX names one explicitly.
if [ -n "${AH_REQUIRED_BOX:-}" ]; then export AH_REQUIRED="$AH_REQUIRED_BOX"; else unset AH_REQUIRED; fi

# The weekly run is the one that may search deep: 100 examples per operation
# instead of the 5 a local `run.sh quick` and the PR CI use. iter.sh
# forwards the variable to the box.
export AH_SCHEMATHESIS_EXAMPLES="${AH_SCHEMATHESIS_EXAMPLES:-100}"

AH_OUT_DIR="${AH_OUT_DIR:-$ROOT/.ah-out}"; export AH_OUT_DIR
PRIVATE_DIR="${AH_PRIVATE_DIR:-$ROOT/tasks/private}"
# Two homes, one override: warm.sh, iter.sh and reap.sh live next to vm.py,
# multibox.sh next to the role scripts it drives. AH_HEAVY_WRAPPERS points both
# at one directory of shims for heavy_test.sh.
WRAPPERS="${AH_HEAVY_WRAPPERS:-$ROOT/scripts/vm}"
MB_WRAPPERS="${AH_HEAVY_WRAPPERS:-$DIR}"
STAMP="$(date +%Y-%m-%d-%H%M)"
DATE="${STAMP%%-[0-9][0-9][0-9][0-9]}"
OUT="$AH_OUT_DIR/weekly/$STAMP"
mkdir -p "$OUT" || { echo "cannot create $OUT"; exit 74; }
REPORT="$OUT/report.md"
HISTORY="$PRIVATE_DIR/history.csv"

COMMIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
BRANCH="$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
TREE="$(bash "$ROOT/scripts/dev/tree-hash.sh" 2>/dev/null || echo unknown)"

# ── verdict bookkeeping ───────────────────────────────────────────────────────
# One verdict for the whole run, and it only ever gets WORSE: an infra failure
# anywhere means the run did not verify the code, whatever else went green.
VERDICT="PASS"; REASON=""
SUMMARY_LINES=()   # the wrappers' own summary lines, verbatim
FINDINGS=()        # "<ebene>|<schritt>|<ergebnis>|<sekunden>|<vm>|<detail>"
NOTES=()

set_fail()  { [ "$VERDICT" = "UNVERIFIED" ] && return 0; VERDICT="FAIL"; }
# UNVERIFIED outranks FAIL — a run that could not happen says nothing about the
# code. But it must not HIDE a product failure found before the infrastructure
# broke, so the earlier verdict travels along in the reason.
set_infra() {
  local had_fail=""
  [ "$VERDICT" = "FAIL" ] && had_fail=" (FAIL already found before this)"
  VERDICT="UNVERIFIED"; [ -n "$REASON" ] || REASON="$(mask_addr "$1")$had_fail"
}
# The reason heads report.md, and AH-STATUS shows that line in every session: no
# address or host name of the lab in it. vm.py's API errors carry the hypervisor's
# URL and node. The rest stays word for word, for the triage.
# What heavy.sh prints goes into the transcript of its tmux run: notes and log tails
# pass through mask_stream on the way out (R-0351). report.md and the logs under
# $OUT stay word for word, for the triage.
mask_stream() {  # mask_stream < text -> URL hosts, /nodes/<name>, UPIDs, user@host and IPv4 masked
  LC_ALL=C sed -E 's#(https?://)[^/:[:space:]]+#\1<host>#g; s#(^|[^A-Za-z0-9_.-])nodes/[^/[:space:]]+#\1nodes/<node>#g; s#UPID[^/[:space:]]*#<upid>#g; s/[A-Za-z0-9._-]+@[A-Za-z0-9.-]+/<user>@<host>/g; s/([0-9]{1,3}[.]){3}[0-9]{1,3}/<ip>/g'
}
mask_addr() { printf '%s' "$1" | mask_stream; }  # mask_addr <text> -> the same, for one value
# A part of `all` runs in a background subshell, where NOTES dies with it: there
# NOTE_FILE is set, and run_all reads the file back into NOTES after the wait.
note()      { NOTES+=("$1"); [ -z "${NOTE_FILE:-}" ] || printf '%s\n' "$1" >> "$NOTE_FILE"; echo "  $(mask_addr "$1")"; }

# ── pre-flight ────────────────────────────────────────────────────────────────
# Kevin's own warm boxes and other lanes' ponds are none of this run's business:
# heavy.sh never stops a box it did not lease. A foreign box means the capacity
# for seven or eight VMs is not there, so the run stops BEFORE burning any.
# Returns 2 when the provider could not be ASKED. "No strays" and "no answer"
# must never look the same: the second one would let the run claim a clean
# hypervisor it never saw and then lease eight boxes on top of whatever is there.
foreign_boxes() {  # foreign_boxes <list-json>
  # Emptiness is the failure — then the hypervisor was not asked.
  [ -n "$1" ] || return 2
  printf '%s' "$1" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(2)
mine = sys.argv[1]
leaked = set(data.get("leaked", []))
for vm in data.get("vms", []):
    # Only RUNNING boxes: a stopped one holds disk, not capacity, and aborting a
    # 17 VM-h run over it would be a false positive (seen on the real
    # hypervisor: a stopped bake VM kept on purpose).
    if vm.get("status") != "running":
        continue
    # Another lane means somebody else is working; our own lane is foreign only
    # when nothing claims it — vm.py already worked that out and calls it a leak.
    if vm.get("lane") != mine or vm.get("vmid") in leaked:
        print("%s %s (lane %s)" % (vm.get("vmid"), vm.get("name", "?"), vm.get("lane", "?")))
' "$(vm_lane)"
}

# slots_to_clone <list-json> -> the slots of `all` that warm.sh will have to
# clone, comma-separated, possibly none. A slot whose box is running counts as
# nothing: doctor would otherwise reserve a second box on top of the one it
# already holds. Only the desktop slot is asked: a GUI box that does not fit no
# longer stops the run, part gui then runs on the desktop box (run_all), and
# whether it fits is the capacity check of vm.py clone to say.
slots_to_clone() {
  printf '%s' "$1" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except ValueError:
    data = {}
lane, slots = sys.argv[1], sys.argv[2:]
running = {str(v.get("vmid")): v for v in data.get("vms", []) if v.get("status") == "running"}
need = []
for i in range(0, len(slots), 3):
    slot, vmid, name = slots[i:i + 3]
    v = running.get(vmid) if vmid else None
    # The test warm.sh applies before it reuses a slot (slot_state): a box it
    # would not take over is one it clones.
    if (not v or v.get("lane") != lane or (v.get("role") or "") != slot or v.get("scenario")
            or v.get("ttl") == "EXPIRED" or (name and (v.get("name") or "") != name)):
        need.append(slot)
print(",".join(need))
' "$(vm_lane)" desktop "$(warm_get desktop)" "$(warm_get desktop_name)"
}

preflight() {
  echo "== pre-flight =="
  # The lane first, before the hypervisor is asked anything: in a worktree that
  # names none, every vm.py verb that reads it refuses, and `list` below would only
  # answer "unavailable" with the reason dropped.
  local lane_err
  if ! lane_err="$(vm_lane 2>&1 >/dev/null)"; then
    set_infra "${lane_err#vm_lib: }"
    return 74
  fi
  vm_load_env || { set_infra "vm.py env not loaded (~/.config/adminhelper/pve.env, .claude/settings.local.json)"; return 74; }
  # The listing first: which roles doctor must fit depends on it, and the
  # foreign-box check below reads the same answer. The exit code is not the
  # question: `list` answers 74 when it FINDS something (a VM of our lane nobody
  # claims), and that JSON is exactly what the guard wants to read.
  local json; json="$(vm_py list --json 2>/dev/null)"
  # --roles: doctor's capacity check needs to know what the run is about to ask
  # for, or it reports "fits" against a single probe box. `all` must have the
  # desktop slot, cloned only without a running box — an empty list is a check
  # against nothing new; its gui slot it can do without (slots_to_clone).
  # `capstone` clones the seven of the multibox scenario. weekly starts with
  # `all`, so its slots are what it needs HERE; the capstone that follows runs
  # its own doctor over its seven roles before it clones anything (multibox.sh).
  local roles
  if [ "$MODE" = capstone ]; then roles="server,agent,moncheck,rpm,tunnel,visitor,desktop"
  else roles="$(slots_to_clone "$json")"; fi
  if ! vm_py doctor --roles "$roles" >"$OUT/doctor.log" 2>&1; then
    set_infra "vm.py doctor red (see doctor.log)"
    tail -5 "$OUT/doctor.log" | mask_stream | sed 's/^/  /'
    return 74
  fi
  note "vm.py doctor ok"
  local strays rc=0; strays="$(foreign_boxes "$json" | paste -sd'; ' -)" || rc=$?
  if [ "$rc" != 0 ]; then
    set_infra "vm.py list unavailable — cannot rule out foreign boxes"
    note "vm.py list did not answer — not starting a run on an unknown hypervisor"
    return 74
  fi
  if [ -n "$strays" ]; then
    set_infra "foreign boxes running: $strays"
    note "foreign boxes (another lane, or unclaimed on ours): $strays"
    return 74
  fi
  note "no foreign boxes"
  return 0
}

# ── step artefacts ────────────────────────────────────────────────────────────
# The wrappers print their result; heavy.sh copies the line VERBATIM instead of
# re-deriving it. A re-derived number is a second source of truth, and the point
# of the report is that it can be checked against the run.
# iter.sh pulls the box's .ah-out back into the pull directory (its $AH_OUT_DIR):
# each part of `all` has its own under $OUT, so the screenshots and service logs
# stay there, per part, where the report points (Artefakte: $OUT). The JUnit XMLs
# of both parts go together into $OUT/junit, which the report counts — their
# names are unique per step. Nothing overwrites a part's directory afterwards: a
# retry of a red step pulls into the shared $AH_OUT_DIR.
collect_artifacts() {  # collect_artifacts <pull-dir>
  local d
  for d in screenshots logs; do
    [ -d "$1/$d" ] && note "artifacts: $d/ in $1"
  done
  [ -d "$1/junit" ] || return 0
  mkdir -p "$OUT/junit" && cp -r "$1/junit/." "$OUT/junit/" 2>/dev/null && note "artifacts: junit/ -> $OUT/junit"
}

capture_summary() {  # capture_summary <logfile> <grep-pattern> [<label>]
  local line
  line="$(grep -aE "$2" "$1" 2>/dev/null | tail -1)"
  [ -n "$line" ] || return 1
  # Leading run.sh indentation stripped, the text itself untouched; a label, if
  # any, goes in front as "[<label>] ".
  SUMMARY_LINES+=("${3:+[$3] }$(printf '%s' "$line" | sed 's/^[[:space:]]*//')")
}

# Since 2b the wrappers DO speak 74 — vm.py answers infrastructure with it and
# iter.sh passes it through — so this list is only what arrives as text: the
# wrapper's own refusals, and vm.py's reasons when they reach the log without the
# exit code (the capstone runs seven boxes and reports per role).
infra_marker() {  # infra_marker <logfile> [capstone] -> prints the line, or nothing
  # Matched against what the wrappers PRINT, not against their source: multibox's
  # bad() emits "  FAIL server lease", so a pattern written from the call site
  # ("bad \"server lease\"") never fires — and the commonest capstone failure,
  # a server box that cannot be leased, would be filed as a product FAIL.
  # Deliberately narrow: only the failures that stop the whole run. A single
  # agent or desktop lease failing degrades the run, it does not void it.
  # vm.py's own reasons, anchored on the prefix it writes them with, so a test
  # that merely PRINTS the words "no ssh" cannot void a run.
  #
  # `base` is only what stops the WHOLE run: no capacity for the scenario, a
  # missing privilege, a server box that never came. The capstone runs seven
  # boxes, and a single one that could not be cloned, reached or synced is a
  # per-role abort — capstone_scan files it against that role and leaves the
  # other six reporting real results. On the single-box `all` layer those same
  # reasons ARE the whole run, so they ride that layer's own pattern.
  local base='no warm box|warm pond not ready|FAIL server lease|strict-failed: no step ran|strict-failed: .*\(SKIP\)'
  base="$base"'|^vm\.py: (capacity|privilege)'
  local pat="$base"'|^vm\.py: (no ip|no ssh|timeout|sync failed|clone .*failed)'
  [ "${2:-}" = capstone ] && pat="$base"
  local line; line="$(grep -aE "$pat" "$1" 2>/dev/null | head -1)"
  [ -n "$line" ] || [ "${2:-}" = capstone ] || line="$(full_box_line "$1")"
  printf '%s' "$line" | sed 's/^[[:space:]]*//'
}

# A full box (R-1284): docker and runc could not write, and every step after that
# failed for it. Anchored on the two writers: the bare words are in test
# fixtures (a PVE backup error, nginx's errno 28) that a failing test prints.
# run.sh passes a step's output through unfiltered, so a test can print the
# writers' words too (R-1816): they count outside every step's "### " block (the
# wrappers' own output) or in two blocks, as a full disk fails every later step.
full_box_line() {  # full_box_line <logfile> -> prints the line, or nothing
  awk -v re='^[[:space:]]*(OCI runtime [a-z]+ failed|Error response from daemon): .*[Nn]o space left on device' '
    { l = $0; gsub(/\033\[[0-9;]*m/, "", l) }
    l ~ /^### / { blk++; next }
    l ~ re {
      if (!blk) { print l; exit }
      if (!(blk in seen)) { seen[blk] = 1; n++; if (n == 1) first = l }
      if (n >= 2) { print first; exit }
    }' "$1" 2>/dev/null
}

# last-all.json is written by run.sh ON THE BOX and pulled back by iter.sh.
# python3 (not jq): the client side already depends on it (scripts/vm/lib.sh), jq
# is not a documented prerequisite anywhere in this repo.
# run.sh stamps every artifact with the head and tree_hash the client passed in.
# An artifact from another tree is a leftover, not evidence of this run.
# When it is not ours, stdout names what the artifact claims, for the note.
# It also names the part it ran (run.sh --part). One of this tree but of another
# part is no leftover: the box ran something other than it was told, and a green
# artifact of the rest part must never stand in for the GUI suites.
artifact_is_ours() {  # artifact_is_ours <artifact> <part> -> 0 = ours; 1 = another tree, stdout "head <h>, tree_hash <t>"; 3 = another part, stdout its part as JSON
  python3 - "$1" "$COMMIT" "$TREE" "$2" <<'PY' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("unreadable")
    sys.exit(1)
head, tree = d.get("head", ""), d.get("tree_hash", "")
# An artifact that carries no evidence fields cannot be attributed either way;
# only a MISMATCH disqualifies it (a box without .git legitimately writes none).
if (head and head != sys.argv[2]) or (tree and tree != sys.argv[3]):
    print("head %s, tree_hash %s" % (head or "-", tree or "-"))
    sys.exit(1)
# run.sh writes the field on every run, empty without --part: a missing one is
# not this run.sh either.
if d.get("part") != sys.argv[4]:
    print(json.dumps(d.get("part")))
    sys.exit(3)
PY
}

read_steps() {  # read_steps <artifact> <part> -> lines "<name>\t<result>\t<seconds>\t<part>"
  [ -f "$1" ] || return 1
  python3 - "$1" "$2" <<'PY' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
for s in d.get("steps", []):
    print("%s\t%s\t%s\t%s" % (s.get("name", "?"), s.get("result", "?"), s.get("seconds", 0), sys.argv[2]))
PY
}

# ── the two layers ────────────────────────────────────────────────────────────
# One retry: the first real run died because the PROVIDER's own guest bootstrap
# raced cloud-init for the apt lists lock on a fresh VM — transient, and it cost
# the whole run. A second attempt is minutes; a lost weekly is a week.
# Keyed on the exit status, not on warm.env: the file says which box, not
# whether THIS call succeeded, and a stale entry would read as success.
warm_lease() {  # warm_lease <slot> <log> -> the exit code of the last warm.sh call
  local rc=0
  bash "$WRAPPERS/warm.sh" "$1" >"$2" 2>&1 </dev/null || rc=$?
  # Exit 2 is warm.sh refusing (a usage error, or lane state it will not read), not
  # the race above: a second attempt would only repeat it and blame the bootstrap.
  if [ "$rc" != 0 ] && [ "$rc" != 2 ]; then
    note "warm lease ($1) failed — retrying once (the guest bootstrap is racy on a fresh VM)"
    rc=0
    bash "$WRAPPERS/warm.sh" "$1" >>"$2" 2>&1 </dev/null || rc=$?
  fi
  return "$rc"
}

# `all` runs as two parts at once (run.sh --part): `rest` on the box of the slot
# desktop, `gui` — the desktop GUI E2E, ~30 min at the end of a single run, which
# need nothing the other steps do — on a second box of the lane (slot gui). The
# GUI box is leased while rest already runs: a cold one (bootstrap + Tauri build)
# would otherwise sit in front of everything. Each part logs to its own file and
# pulls into its own directory, so neither can overwrite the other's evidence.
# Without a GUI box part gui runs after part rest on the desktop box (run_all).
#
# part_job runs in the background. It leases its slot unless that is desktop
# (run_all holds that box already), runs the part and writes $OUT/<part>.rc:
# "<exit code> <seconds> <stage>", stage `lease` when the box was never had.
# Once the box is had the job writes stage `leased` first: a job that dies before
# its run ends (killed, out of memory) still leaves the lease on record, so the
# GUI box it holds is released or kept for inspection, not forgotten (R-0745).
# The file, not the status of `wait`: wait answers 127 for a pid that is no child
# of this shell, and that must never be read as a result. The seconds include the
# lease — a cold GUI box is part of what its part costs.
part_job() {  # part_job <part> <slot>
  local part="$1" slot="$2" rc=0 t0=$SECONDS slot_flag=() exclude=()
  NOTE_FILE="$OUT/$part.notes"
  # The CI runs the server suite on every main commit, every test of it, where the
  # box skipped some for want of a service: a second, thinner nightly run of the
  # same tests learns nothing the CI has not (R-1338). The other suites stay.
  if [ "$part" = rest ]; then
    exclude=(--exclude server-pytest)
    note "part rest leaves out server-pytest: the CI runs the same suite on every main commit (R-1338)"
  fi
  if [ "$slot" != desktop ]; then
    warm_lease "$slot" "$OUT/warm-$slot.log" || rc=$?
    if [ "$rc" != 0 ]; then
      echo "$rc $((SECONDS - t0)) lease" > "$OUT/$part.rc"
      return 0
    fi
    slot_flag=(--slot "$slot")
    echo "0 $((SECONDS - t0)) leased" > "$OUT/$part.rc"
  fi
  AH_OUT_DIR="$OUT/$part" bash "$WRAPPERS/iter.sh" ${slot_flag[@]+"${slot_flag[@]}"} \
    all --strict --part "$part" ${exclude[@]+"${exclude[@]}"} >"$OUT/all-$part.log" 2>&1 </dev/null || rc=$?
  echo "$rc $((SECONDS - t0)) run" > "$OUT/$part.rc"
}

# A background job of a non-interactive shell ignores SIGINT, and none of them
# hears a signal sent to heavy.sh: Ctrl-C in the tmux window, or a kill, would end
# heavy.sh and leave both suites running on their boxes. So the trap ends each job
# with everything it started (iter.sh, vm.py, ssh) — a process before its
# children, so it starts no next command once the current one dies.
PART_PIDS=()
kill_tree() {  # kill_tree <pid>
  local kids c
  kids="$(pgrep -P "$1" 2>/dev/null)"
  kill -TERM "$1" 2>/dev/null
  for c in $kids; do kill_tree "$c"; done
}
stop_parts() {
  local p
  for p in ${PART_PIDS[@]+"${PART_PIDS[@]}"}; do kill_tree "$p"; done
}

run_all() {
  echo "== all: warm box + run.sh all --strict, parts rest and gui on two boxes =="
  local t_layer0=$SECONDS warm_rc=0
  warm_lease desktop "$OUT/warm.log" || warm_rc=$?
  if [ "$warm_rc" = 2 ]; then
    set_infra "warm.sh refused (exit 2), see warm.log"
    tail -5 "$OUT/warm.log" | mask_stream | sed 's/^/  /'
    FINDINGS+=("all|-|infra|$((SECONDS - t_layer0))|-|warm.sh refused (exit 2)")
    return 74
  fi
  if [ "$warm_rc" != 0 ]; then
    set_infra "warm box could not be leased after a retry (see warm.log)"
    tail -5 "$OUT/warm.log" | mask_stream | sed 's/^/  /'
    # A row even here: the history must show that a run was attempted and why it
    # produced nothing. Returning silently leaves a hole in history.csv exactly on
    # the days something went wrong — and the --base default reads that file.
    FINDINGS+=("all|-|infra|$((SECONDS - t_layer0))|-|warm box could not be leased")
    return 74
  fi
  local -A part_box=() part_res=() part_detail=() part_secs=()
  part_box[rest]="$(warm_get desktop)"
  note "warm box: ${part_box[rest]:-?} (part rest)"
  local part slot rc s stage line
  : > "$OUT/steps-all.tsv"
  for part in rest gui; do
    # The pull directory of the part. Drop a previous run's artifact FIRST: the run
    # directory is named by the minute, so a run started in the same minute left
    # its files here. If the box dies before the pull, the old file stays behind
    # and its steps would be filed under today's date, commit and tree hash — green
    # rows for steps that never ran. run.sh deletes its own artifact for the same
    # reason: missing evidence is honest, stale is not. The same for the JUnit
    # XMLs: the pull merges into this directory, so an old file would be copied
    # and counted as today's.
    mkdir -p "$OUT/$part"
    rm -f "$OUT/$part/last-all.json" "$OUT/$part.rc" "$OUT/$part.notes"
    rm -rf "$OUT/$part/junit"
  done
  # The stamp of both parts for the freshness check of their box capture: the
  # moment their jobs start.
  local t0=$SECONDS since
  since="$(date +%s)"
  trap 'stop_parts; exit 130' INT
  trap 'stop_parts; exit 143' TERM
  trap 'stop_parts; exit 129' HUP
  PART_PIDS=()
  part_job rest desktop & PART_PIDS+=("$!")
  part_job gui gui & PART_PIDS+=("$!")
  wait "${PART_PIDS[@]}"
  local -A part_slot=([rest]=desktop [gui]=gui) part_since=([rest]="$since" [gui]="$since")
  # No GUI box even on the retry (Kevin 2026-10-21): part gui runs after part
  # rest on the desktop box — a longer run instead of a lost one. A refusal
  # (exit 2) is no missing box and stays UNVERIFIED. Its own stamp: a capture in
  # gui/ written while part rest ran is older than this run of part gui and must
  # not pass for its own.
  rc=0 stage=none
  [ -f "$OUT/gui.rc" ] && read -r rc _ stage < "$OUT/gui.rc"
  if [ "$stage" = lease ] && [ "$rc" != 2 ]; then
    tail -5 "$OUT/warm-gui.log" | mask_stream | sed 's/^/  /'
    line="$(tail -1 "$OUT/warm-gui.log" 2>/dev/null | sed 's/^[[:space:]]*//')"
    note "part gui runs serially on the desktop box ${part_box[rest]:-?} after part rest: no GUI box, warm.sh gui failed after a retry (${line:-warm-gui.log is empty})"
    rm -f "$OUT/gui.rc"
    part_slot[gui]=desktop
    part_since[gui]="$(date +%s)"
    PART_PIDS=()
    part_job gui desktop & PART_PIDS+=("$!")
    wait "${PART_PIDS[@]}"
  fi
  trap - INT TERM HUP
  PART_PIDS=()
  local wall=$((SECONDS - t0))

  for part in rest gui; do
    slot="${part_slot[$part]}"
    if [ -f "$OUT/$part.notes" ]; then
      while IFS= read -r line; do NOTES+=("$line"); done < "$OUT/$part.notes"
    fi
    rc=74 s=0 stage=none
    [ -f "$OUT/$part.rc" ] && read -r rc s stage < "$OUT/$part.rc"
    case "$rc$s" in ''|*[!0-9]*) rc=74 s=0 stage=none ;; esac
    part_secs[$part]="$s"
    part_box[$part]="$(warm_get "$slot")"; part_box[$part]="${part_box[$part]:-?}"
    case "$stage" in
      run)
        # A part on the gui slot leased the GUI box, so this run holds it
        # (release_gui_box). Run on the desktop box, part gui holds none.
        [ "$slot" = gui ] && GUI_HELD=1
        evaluate_all "$OUT/all-$part.log" "$rc" "${part_box[$part]}" "$OUT/$part" "$part" "$slot" "${part_since[$part]}" ;;
      leased)
        # The job had its box and died before its run ended: no result, but the
        # box is this run's to release or keep.
        [ "$slot" = gui ] && GUI_HELD=1
        PART_RESULT=infra PART_DETAIL="the part ended without a result (died after the lease)" ;;
      lease)
        # Only a refusal is left here: any other failed lease has run the part
        # on the desktop box (above).
        part_box[$part]="-"
        tail -5 "$OUT/warm-$slot.log" | mask_stream | sed 's/^/  /'
        PART_RESULT=infra PART_DETAIL="warm.sh refused (exit $rc), see warm-$slot.log" ;;
      *)
        PART_RESULT=infra PART_DETAIL="the part ended without a result (no $part.rc)" ;;
    esac
    part_res[$part]="$PART_RESULT"; part_detail[$part]="$PART_DETAIL"
    note "part $part: $PART_RESULT after $s s on ${part_box[$part]}${PART_DETAIL:+ — $PART_DETAIL}"
  done
  GUI_RESULT="${part_res[gui]}"
  # Both parts have had every retry; only now may the GUI box go for a w2 box.
  judge_candidates

  # One verdict from two parts. Infra in either makes the run UNVERIFIED, and the
  # reason names a red part as well, whichever of the two was judged first:
  # set_fail after set_infra keeps nothing, so the FAIL would vanish. Otherwise a
  # red part makes it FAIL. PASS only with two green parts.
  local result=pass why="" failed=""
  for part in rest gui; do
    case "${part_res[$part]}" in
      infra) why="${why:+$why; }${part_detail[$part]} ($part)" ;;
      fail)  failed="${failed:+$failed, }$part" ;;
    esac
  done
  if [ -n "$why" ]; then
    result=infra; set_infra "$why${failed:+; FAIL in part $failed}"
  elif [ -n "$failed" ]; then
    result=fail; set_fail
  fi
  FINDINGS+=("all|-|$result|$wall|${part_box[rest]}+${part_box[gui]}|rest ${part_secs[rest]} s, gui ${part_secs[gui]} s")
}

# One finished part of `all`, judged: its summary line, the artifact it pulled and
# its red steps, re-run on the box of its slot. The label names the part (rest or
# gui): it prefixes the summary line, tags the part's rows in steps-all.tsv and
# has to match the artifact's own. <since> is the epoch second the part's job
# started, the stamp that tells this run's box capture from a leftover. Sets
# PART_RESULT (pass, fail or infra) and PART_DETAIL; run_all combines the two parts
# into the verdict and the one layer row.
PART_RESULT=""; PART_DETAIL=""
evaluate_all() {  # evaluate_all <log> <rc> <box> <pull-dir> <label> <slot> <since>
  local log="$1" rc="$2" box="$3" pull="$4" label="$5" slot="$6" since="$7" logname="${1##*/}"
  PART_RESULT="pass"; PART_DETAIL=""
  # iter.sh tees the box's stdout into this file as well as showing it, so the
  # summary line survives a wrapper that died before printing one itself. The first
  # real run reported PASS from an exit code alone for want of it — the summary and
  # last-all.json were on disk the whole time, just not where this script looked.
  local box_out="$pull/last.out.log" summary=0
  tail -25 "$log" | mask_stream | sed 's/^/  /'
  # $log first — iter.sh passes the box's output through — then where it also
  # captured it, but only if that file belongs to THIS run. $box_out is a fixed
  # path each run overwrites: if the wrapper died before writing it, the previous
  # run's summary is still sitting there, and adopting it is the same lie as a
  # stale artifact. The artifact carries a tree hash to check; a log does not, so
  # its mtime is the only honest stamp.
  if capture_summary "$log" 'run\.sh\[all\]:' "$label"; then
    summary=1
  elif [ -f "$box_out" ] && [ "$(stat -c %Y "$box_out" 2>/dev/null || echo 0)" -ge "$since" ]; then
    if capture_summary "$box_out" 'run\.sh\[all\]:' "$label"; then summary=1
    else note "no run.sh[all] summary line in $log or $box_out"; fi
  else
    note "no summary line: $log has none and $box_out predates this run"
  fi
  collect_artifacts "$pull"

  # INFRA first, and it ends the part: a step that could not RUN says nothing
  # about the code, and re-running it three times would only spend VM time on an
  # environment problem. Never a regression (spec: classification rule 1).
  local marker; marker="$(infra_marker "$log")"
  if [ -n "$marker" ]; then
    note "infra marker in $logname: $marker"
    PART_RESULT=infra PART_DETAIL="the 'all' layer could not run: $marker"
    return 0
  fi
  if [ "$rc" = 74 ]; then
    PART_RESULT=infra PART_DETAIL="iter.sh all exited 74 (infrastructure)"
    return 0
  fi

  # Whatever the exit code says, the artifact is what the box actually did.
  local art="$pull/last-all.json" tsv="$OUT/steps-all.tsv" name result secs part verdict
  local reds=0 redsteps=0 funds=0 unretried="" steps_read=0 theirs ours=0
  if [ -f "$art" ]; then
    theirs="$(artifact_is_ours "$art" "$label")" || ours=$?
    if [ "$ours" = 3 ]; then
      note "last-all.json of part $label names part $theirs — the box did not run part $label"
      PART_RESULT=infra PART_DETAIL="the box ran part $theirs, not $label"
      return 0
    fi
    # Both identities in the note, so the report carries the cause: a bare
    # "another tree" went unexplained for 16 runs (R-0603).
    if [ "$ours" != 0 ]; then
      note "last-all.json describes another tree — ignored (evidence must match this run): artifact ${theirs:-?}; this run head $COMMIT, tree_hash $TREE"
      rm -f "$art"
    fi
  fi
  if read_steps "$art" "$label" >> "$tsv"; then
    steps_read=1
    # A required step the box could not RUN (strict-failed = SKIP under --strict,
    # since the box rule made every heavy step required) says nothing about the
    # code: INFRA for the part, never a red step, no retries — and the weekly
    # must not burn seven capstone VMs behind it. The box prints the strict-failed
    # line into its own capture, not into the part's log, so the artifact is the
    # only place this is visible from here.
    local strict_steps
    strict_steps="$(awk -F'\t' -v p="$label" '$4 == p && $2 == "strict-failed" { printf "%s%s", (n++ ? ", " : ""), $1 }' "$tsv")"
    if [ -n "$strict_steps" ]; then
      while IFS="$(printf '\t')" read -r name result secs part <&3; do
        [ -n "$name" ] && [ "$part" = "$label" ] || continue
        local detail=""
        case "$result" in
          strict-failed) result="infra"; detail="strict-failed on the box (required step could not run)" ;;
          fail)          detail="not classified (layer infra)" ;;
        esac
        FINDINGS+=("all|$name|$result|$secs|$box|$detail")
      done 3< "$tsv"
      PART_RESULT=infra PART_DETAIL="required step(s) could not run on the box (strict-failed): $strict_steps"
      return 0
    fi
    # fd 3, not stdin: classify_red_step leases and drives boxes, and anything
    # in there that reaches ssh without its own stdin would read the rest of this
    # file and end the loop after the first red step (R-0092).
    while IFS="$(printf '\t')" read -r name result secs part <&3; do
      [ -n "$name" ] && [ "$part" = "$label" ] || continue
      verdict="$result"; STEP_DETAIL=""
      if [ "$result" = "fail" ]; then
        redsteps=$((redsteps + 1))
        # Sets CLASS_VERDICT + STEP_DETAIL. NOT called through $(...): the notes
        # it appends and the detail it sets would die with the subshell, and its
        # progress output would end up inside the captured verdict.
        classify_red_step "$name" "$log" "$box" "$slot"
        verdict="$CLASS_VERDICT"
        case "$verdict" in
          flaky) ;;
          infra) unretried="${unretried:+$unretried, }$name" ;;
          fund) funds=$((funds + 1)) ;;
          *) reds=$((reds + 1)) ;;
        esac
      fi
      FINDINGS+=("all|$name|$verdict|$secs|$box|$STEP_DETAIL")
      if [ "$verdict" = kandidat ]; then
        CANDIDATES+=("$((${#FINDINGS[@]} - 1))|$name|$CAND_SPEC|$CAND_MARKER")
      fi
    done 3< "$tsv"
  else
    note "no readable last-all.json from part $label — per-step results unavailable"
    # Exit 2 is a refusal (vm.py run declining a box of another lane, or a usage
    # error): nothing ran, so there is no red step to count, see below.
    [ "$rc" = 0 ] || [ "$rc" = 2 ] || reds=1
  fi

  if [ -n "$unretried" ]; then
    # A red step whose retry could not run is neither flaky nor a candidate:
    # nothing about it was learned, so the part is UNVERIFIED (R-1206).
    PART_RESULT=infra PART_DETAIL="red step(s) could not be retried (not addressable by --step): $unretried"
    [ "$reds" -gt 0 ] && PART_DETAIL="$PART_DETAIL; $reds step(s) red after retries"
    [ "$funds" -gt 0 ] && PART_DETAIL="$PART_DETAIL; $funds fuzz find(s), not retried"
  elif [ "$reds" -gt 0 ]; then
    PART_RESULT=fail PART_DETAIL="$reds step(s) red after retries"
    [ "$funds" -gt 0 ] && PART_DETAIL="$PART_DETAIL; $funds fuzz find(s), not retried"
  elif [ "$funds" -gt 0 ]; then
    PART_RESULT=fail PART_DETAIL="$funds fuzz find(s), not retried"
  elif [ "$redsteps" -gt 0 ]; then
    # Red steps, all of them green again on a retry: the wrapper's non-zero exit
    # is explained, and a quarantined flake is not a failing run (spec 3b).
    PART_DETAIL="$redsteps flaky step(s), quarantined"
  elif [ "$rc" = 0 ]; then
    # "The wrapper exited 0" is not evidence — it is a claim. Without a summary
    # line AND without a readable artifact, nothing is known about which steps
    # ran, so the part is UNVERIFIED rather than green. This is the rule the whole
    # stage is built on, applied to heavy.sh itself (found by the first real run,
    # which reported PASS from an exit code and an empty step table). Counted per
    # part: the other part's summary line says nothing about this one.
    if [ "$steps_read" = 0 ] && [ "$summary" = 0 ]; then
      PART_RESULT=infra PART_DETAIL="the layer exited 0 but produced no evidence (no summary line, no artifact)"
    fi
  elif [ "$rc" = 2 ]; then
    # A refusal says nothing about the code: UNVERIFIED, never a regression.
    PART_RESULT=infra PART_DETAIL="iter.sh all refused (exit 2), see $logname"
  else
    # Every step green but the wrapper red: something outside the step list said
    # no (a crashed run, a strict layer that ran nothing). Not quietly a pass.
    PART_RESULT=fail PART_DETAIL="wrapper exit $rc without a red step"
  fi
}

# ── classification of a red step (spec 3b) ────────────────────────────────────
# The step is re-run on the SAME box, up to three times, with AH_NO_SYNC=1 so the
# tree is byte-identical to the one that just failed — anything else would be a
# different experiment. One green run makes it FLAKY (quarantined, not a
# failure); three reds with the SAME first marker make it a candidate for the
# second-VM check.
STEP_DETAIL=""; CLASS_VERDICT=""; CAND_SPEC=""; CAND_MARKER=""
RETRIES=3

# The first line the step printed that reads like a failure. Two identical reds
# must fail the same WAY, not merely fail — a step that breaks differently each
# time is not a stable candidate for a regression claim.
first_marker() {  # first_marker <logfile>
  # A random port (`tcp-NNNNN`) differs on every retry of the same fault (R-1421).
  # Plain sed: session_status_test reads the one `sed -E` program here as the log mask.
  grep -aE '^[[:space:]]*(FAIL|strict-failed:|FEHLER|Error:)' "$1" 2>/dev/null \
    | head -1 | sed 's/^[[:space:]]*//; s/tcp-[0-9][0-9]*/tcp-<port>/g'
}

# A rerun by name that run.sh rejected in its dry pass (R-1206): the step never
# ran, so the red exit says nothing about it. The base commit of the second VM
# carries its own, older run.sh, so the log is the only place to read this off.
step_unaddressable() {  # step_unaddressable <logfile>
  grep -aqE '^(ambiguous|unknown) step: ' "$1" 2>/dev/null
}

# A desktop spec whose `tauri build` failed runs against whatever binary the box
# still holds, so its red result says nothing about the commit (R-1667: a missing
# sidecar on the base hid a regression as `extern`). Only the wdio hook of a
# desktop spec step says so (R-1672): the launcher unit test prints the same words.
build_failed() {  # build_failed <step> <logfile>
  case "$1" in desktop_e2e_*|"desktop-e2e smoke") ;; *) return 1 ;; esac
  grep -aqF 'HookError [SevereServiceError]: tauri build failed' "$2" 2>/dev/null
}

# Desktop suites report per spec (`spec <name>: fail`), so the retry can target
# the one spec that failed instead of re-running the whole GUI suite.
failing_spec() {  # failing_spec <step> <log>
  case "$1" in desktop_e2e_*) ;; *) return 0 ;; esac
  grep -aoE '^spec [a-z0-9-]+: fail' "$2" 2>/dev/null | head -1 | sed 's/^spec //; s/: fail$//'
}

# </dev/null on both suite runs (here and in w2_run): an ssh-backed `vm.py run`
# hands its stdin to the box, and a suite there that reads it would wait on
# whatever terminal heavy.sh was started from. The step loop no longer depends
# on this: it reads steps-all.tsv from fd 3, since the second box's warm.sh once
# drained the file through stdin and cut the report after the first red step
# (R-0092).
rerun_step() {  # rerun_step <slot> <step> <spec-or-empty> <logfile> -> rc
  # desktop is iter.sh's default slot and goes without --slot.
  local slot_flag=()
  [ "$1" = desktop ] || slot_flag=(--slot "$1")
  if [ -n "$3" ]; then
    AH_NO_SYNC=1 bash "$WRAPPERS/iter.sh" "${slot_flag[@]+"${slot_flag[@]}"}" \
      --cmd "AH_SPEC=$3 bash scripts/tests/$2.sh" >"$4" 2>&1 </dev/null
  else
    AH_NO_SYNC=1 bash "$WRAPPERS/iter.sh" "${slot_flag[@]+"${slot_flag[@]}"}" \
      all --strict --step "$2" >"$4" 2>&1 </dev/null
  fi
}

classify_red_step() {  # classify_red_step <step> <all-log> <box> <slot>; sets CLASS_VERDICT
  local step="$1" log="$2" box="$3" slot="$4" spec i rc rlog marker first="" same=1 safe
  CLASS_VERDICT="fail"; STEP_DETAIL=""
  # A fuzz find does not repeat on demand: schemathesis draws new examples each
  # run, so a green retry proves nothing, and the base commit carries the same
  # latent bug. Retry and counter-check labelled four product bugs flaky or
  # extern (09-25 to 11-04, R-1337). The failing example is in the log: a FUND,
  # red, for a BUG row — never quarantined, never a regression claim.
  if [ "$step" = schemathesis ]; then
    CLASS_VERDICT="fund"; STEP_DETAIL="fuzz find, not retried: the failing example is in the log — a BUG row, a neutral SEC row instead if it touches auth, enrollment, tokens or a path of scripts/dev/review-risk.txt"
    note "red step 'schemathesis' -> fund (a fuzz find does not repeat on demand; no retry)"
    return 0
  fi
  spec="$(failing_spec "$step" "$log")"
  safe="$(printf '%s' "$step" | tr -c 'A-Za-z0-9._-' '_')"
  note "red step '$step'${spec:+ (spec $spec)} — up to $RETRIES retries on $box"
  for i in $(seq 1 "$RETRIES"); do
    rlog="$OUT/retry-$safe-$i.log"
    rc=0; rerun_step "$slot" "$step" "$spec" "$rlog" || rc=$?
    if [ "$rc" = 0 ]; then
      quarantine "$step"
      STEP_DETAIL="green on retry $i — quarantined"
      CLASS_VERDICT="flaky"
      note "  retry $i: green -> flaky"
      return 0
    fi
    if step_unaddressable "$rlog"; then
      CLASS_VERDICT="infra"; STEP_DETAIL="step not addressable by --step, retry could not run"
      note "  retry $i: run.sh rejected the step name ($(grep -aEm1 '^(ambiguous|unknown) step: ' "$rlog")) -> infra"
      return 0
    fi
    marker="$(first_marker "$rlog")"
    [ "$i" = 1 ] && first="$marker"
    [ "$marker" = "$first" ] || same=0
    note "  retry $i: red (${marker:-no marker})"
  done
  if [ "$same" = 1 ]; then
    note "  3x red with the same marker -> candidate"
    # The second VM waits for judge_candidates, after the retries of both parts:
    # it frees the GUI box first, and a red GUI step retried after that would
    # have iter.sh warm a fresh box that never got this tree.
    CLASS_VERDICT="kandidat"; STEP_DETAIL="3x red (${first:-none})"
    CAND_SPEC="$spec" CAND_MARKER="${first:-none}"
  else
    # Red every time but in different ways: reproducibly broken, yet not the
    # stable signature a regression claim needs.
    STEP_DETAIL="3x red, differing markers"
    CLASS_VERDICT="fail"
  fi
}

# ── the second VM and the counter-check (spec 3b, steps 3 + 4) ────────────────
# A candidate is red three times on ONE box. That is not yet a regression: the
# box itself could be the reason. So the same step runs once more on a FRESH box
# from a second worktree, and — if still red — once more there on the last commit
# this suite is known to have passed.
#
#   fresh box green      -> unbestaetigt (Kevin looks; never a REG)
#   base green, HEAD red -> reg          (the code since the base did it)
#   base red too         -> extern       (environment/dependency, not our change)
#
# The worktree and its lane belong to this function; Kevin's own warm box
# (lane `main`) is never touched — only the GUI box this run leased makes room
# first (release_gui_box).
W2_DIR=""
last_pass_commit() {
  [ -f "$HISTORY" ] || return 0
  awk -F, '$4=="all" && $5=="-" && $6=="pass" {c=$2} END{if (c != "") print c}' "$HISTORY"
}

w2_run() {  # w2_run <step> <spec> <logfile> -> rc
  # The worktree's OWN wrappers: iter.sh syncs the tree it lives in, so calling
  # the main checkout's copy would ship the wrong tree to the box.
  if [ -n "$2" ]; then
    AH_LANE=w2 AH_NO_SYNC=0 bash "$W2_DIR/scripts/vm/iter.sh" \
      --cmd "AH_SPEC=$2 bash scripts/tests/$1.sh" >"$3" 2>&1 </dev/null
  else
    AH_LANE=w2 AH_NO_SYNC=0 bash "$W2_DIR/scripts/vm/iter.sh" \
      all --strict --step "$1" >"$3" 2>&1 </dev/null
  fi
}

w2_teardown() {
  [ -n "$W2_DIR" ] || return 0
  AH_LANE=w2 bash "$W2_DIR/scripts/vm/reap.sh" --lane w2 >>"$OUT/w2.log" 2>&1 || true
  git -C "$ROOT" worktree remove --force "$W2_DIR" >>"$OUT/w2.log" 2>&1 || true
  git -C "$ROOT" worktree prune >/dev/null 2>&1 || true
  W2_DIR=""
}

# The GUI box of `all` holds as much RAM as the desktop box next to it. With both
# still held, the w2 box does not fit, nor do the capstone's roles: a candidate
# ended unbestaetigt instead of reg or extern, the capstone UNVERIFIED. So the
# GUI box goes first — once per run, and only if this run leased it. A failed
# release is a note: whether the next clone fits is vm.py's capacity check to say.
GUI_HELD=0
release_gui_box() {  # release_gui_box <when, for the note> [<what a failed release leaves>]
  [ "$GUI_HELD" = 1 ] || return 0
  GUI_HELD=0
  local box rc=0
  box="$(warm_get gui)"
  bash "$WRAPPERS/reap.sh" --role gui >>"$OUT/reap-gui.log" 2>&1 </dev/null || rc=$?
  if [ "$rc" = 0 ]; then
    note "gui box ${box:-?} released $1 (reap.sh --role gui)"
  else
    note "gui box ${box:-?} not released $1: reap.sh --role gui exited $rc (see reap-gui.log) — ${2:-the capacity check of vm.py decides the next clone}"
  fi
}

# After the run (Kevin 2026-10-21): a green part gui frees its box; a red one
# (infra included) stays for inspection — unless the second VM or the capstone
# took it first. Part rest sets the wall time, so a GUI box kept warm would
# shorten the next part gui but hardly the next run, and hold its RAM until its
# ttl runs out. GUI_RESULT is how part gui ended (pass, fail or infra; run_all).
GUI_RESULT=""
settle_gui_box() {
  [ "$GUI_HELD" = 1 ] || return 0
  if [ "$GUI_RESULT" = pass ]; then
    release_gui_box "after a green part gui" "the reaper takes it when its ttl runs out"
    return 0
  fi
  local box; box="$(warm_get gui)"
  note "gui box ${box:-?} kept for inspection (part gui: ${GUI_RESULT:-?}): python3 scripts/vm/vm.py ssh ${box:-<vmid>} — reap.sh --role gui frees it, else the reaper when its ttl runs out"
}

# The candidates of `all`, "<index of the step's row in FINDINGS>|<step>|<spec>|
# <marker>". They go to the second VM only once both parts have had all their
# retries (classify_red_step); each check rewrites its step's row.
CANDIDATES=()
# The first Node error code in a log: the signature R-1127 compares. Not the
# marker: ten GUI specs broken by one dependency report ten different markers.
# Only Node's network codes (undici's UND_ERR_*, sockets, TLS, HTTP): they point
# at something outside the code. A generic one (ERR_MODULE_NOT_FOUND,
# ERR_ASSERTION) names any broken step and would let one extern counter-check
# hide a second regression (R-1816); an errno (ECONNREFUSED …) has too many
# unrelated causes. A green `ok` line may quote a code it expected (ERR_TLS_CERT_ALTNAME_INVALID).
error_code() {  # error_code <logfile>
  grep -av '^[[:space:]]*ok[[:space:]]' "$1" 2>/dev/null \
    | grep -oE '\b(UND_ERR_[A-Z_]+|ERR_(SOCKET|TLS|SSL|HTTP|HTTP2)_[A-Z0-9_]+)\b' | head -1
}

judge_candidates() {
  local c idx step spec marker ebene schritt secs vm safe code
  local -A extern_of=()
  for c in ${CANDIDATES[@]+"${CANDIDATES[@]}"}; do
    IFS='|' read -r idx step spec marker <<<"$c"
    safe="$(printf '%s' "$step" | tr -c 'A-Za-z0-9._-' '_')"
    code="$(error_code "$OUT/retry-$safe-1.log")"
    if [ -n "$code" ] && [ -n "${extern_of[$code]-}" ]; then
      # A counter-check costs a fresh box and two runs; one that already found
      # this code extern stands for every later step with it (R-1127).
      CLASS_VERDICT="extern"
      STEP_DETAIL="3x red ($code), the same code as '${extern_of[$code]}', whose counter-check was extern; no second VM"
      note "second VM for '$step' skipped: $code as '${extern_of[$code]}' -> extern"
    else
      note "second VM for '$step'"
      second_vm_check "$step" "$spec" "$marker"
      if [ -n "$code" ] && [ "$CLASS_VERDICT" = extern ]; then extern_of[$code]="$step"; fi
    fi
    IFS='|' read -r ebene schritt _ secs vm _ <<<"${FINDINGS[$idx]}"
    FINDINGS[$idx]="$ebene|$schritt|$CLASS_VERDICT|$secs|$vm|$STEP_DETAIL"
  done
  CANDIDATES=()
}

second_vm_check() {  # second_vm_check <step> <spec> <marker>; sets CLASS_VERDICT
  local step="$1" spec="$2" marker="$3" rc base head safe
  safe="$(printf '%s' "$step" | tr -c 'A-Za-z0-9._-' '_')"
  if [ "$SECOND_VM" = 0 ]; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="3x red ($marker); --no-second-vm"
    note "  --no-second-vm: candidate stays unconfirmed"
    return 0
  fi
  W2_DIR="$ROOT/.ah-worktrees/w2"
  # A leftover from a killed run is still REGISTERED, and `worktree add` refuses
  # a registered path however empty the directory is.
  git -C "$ROOT" worktree remove --force "$W2_DIR" >>"$OUT/w2.log" 2>&1 || true
  git -C "$ROOT" worktree prune >/dev/null 2>&1 || true
  rm -rf "$W2_DIR" 2>/dev/null
  if ! git -C "$ROOT" worktree add -f --detach "$W2_DIR" HEAD >>"$OUT/w2.log" 2>&1; then
    W2_DIR=""
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="3x red ($marker); second worktree failed"
    note "  could not create the w2 worktree — candidate stays unconfirmed"
    return 0
  fi
  head="$(git -C "$W2_DIR" rev-parse HEAD 2>/dev/null)"
  release_gui_box "before the second-VM check"
  if ! AH_LANE=w2 bash "$W2_DIR/scripts/vm/warm.sh" desktop >>"$OUT/w2.log" 2>&1; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="3x red ($marker); second box could not be leased"
    note "  second box could not be leased — candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  rc=0; w2_run "$step" "$spec" "$OUT/w2-head-$safe.log" || rc=$?
  if [ "$rc" != 0 ] && step_unaddressable "$OUT/w2-head-$safe.log"; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="3x red ($marker); step not addressable by --step on the second box"
    note "  second box: run.sh rejected the step name — candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  if [ "$rc" != 0 ] && build_failed "$step" "$OUT/w2-head-$safe.log"; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="3x red ($marker); tauri build failed on the second box"
    note "  second box: tauri build failed — the spec ran against an old binary, candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  if [ "$rc" = 0 ]; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="green on a fresh box — the first box was the difference"
    note "  fresh box: green -> unbestaetigt"
    w2_teardown; return 0
  fi
  note "  fresh box: red too"
  base="${BASE:-$(last_pass_commit)}"
  if [ -z "$base" ]; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="red on two boxes; no PASS in history.csv to compare against"
    note "  no PASS commit in history.csv — no counter-check possible"
    w2_teardown; return 0
  fi
  if ! git -C "$W2_DIR" checkout -q --detach "$base" >>"$OUT/w2.log" 2>&1; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="red on two boxes; base $base not checkoutable"
    note "  base $base could not be checked out — candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  note "  counter-check against the last PASS commit ${base:0:8}"
  rc=0; w2_run "$step" "$spec" "$OUT/w2-base-$safe.log" || rc=$?
  if [ "$rc" != 0 ] && step_unaddressable "$OUT/w2-base-$safe.log"; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="red on two boxes; step not addressable by --step on base ${base:0:8}"
    note "  base ${base:0:8}: run.sh rejected the step name — no counter-check, candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  if [ "$rc" != 0 ] && build_failed "$step" "$OUT/w2-base-$safe.log"; then
    CLASS_VERDICT="unbestaetigt"; STEP_DETAIL="red on two boxes; tauri build failed on base ${base:0:8}"
    note "  base ${base:0:8}: tauri build failed — no counter-check, candidate stays unconfirmed"
    w2_teardown; return 0
  fi
  if [ "$rc" = 0 ]; then
    CLASS_VERDICT="reg"; STEP_DETAIL="base ${base:0:8} green, HEAD red on two boxes ($marker)"
    note "  base green, HEAD red -> REG"
    reg_finding "$step" "$marker" "$base"
  elif ! git -C "$W2_DIR" diff --quiet "$base" "$head" -- scripts/vm/bootstrap_linux.sh 2>/dev/null; then
    # The box was warmed from HEAD's bootstrap: when that changed since the base,
    # a red base may be the new box, not the base (R-1126). An unreadable diff
    # counts as changed.
    CLASS_VERDICT="unbestaetigt"
    STEP_DETAIL="red on two boxes; base ${base:0:8} red too, but it ran on a box bootstrapped from HEAD"
    note "  base red, but bootstrap_linux.sh differs since ${base:0:8} -> unbestaetigt"
  else
    # Red on the base too, so nothing since the base broke it. The roadmap's
    # wording ("counter-check red => REG") is a slip; this is the meant logic
    # (spec question 2, confirmed at the design gate).
    CLASS_VERDICT="extern"; STEP_DETAIL="base ${base:0:8} red as well — environment, not the change"
    note "  base red as well -> extern"
  fi
  w2_teardown
}

# ── the private repo: roadmap line, short ledger, dedup (spec 3b step 5) ──────
# A confirmed regression becomes a roadmap row and a small ledger — the same two
# artefacts /feature-plan would produce — so Kevin's next move is a tick, not a
# reconstruction. The FREEING of it stays his (D4): the row is `neu`, never
# `freigegeben`.
# The row goes in through roadmap.py (stage 5): the lock, the .bak, the row-count
# check, the Dedup-Key and the commit in the private repo are its job; it takes
# every new row, however many are `neu`. A refused or failed add is said loudly in
# the report — no finding may be lost quietly. The new ID comes back in
# ROADMAP_ID, not on stdout: called as $(...), every note here would die with
# the subshell, and none reached the report.
roadmap_append() {  # roadmap_append <klasse> <titel> <quelle> <ledger|""> <dedup-key> -> ROADMAP_ID
  local rm="$PRIVATE_DIR/ROADMAP.md" err="$OUT/roadmap-add.err" id rc why
  ROADMAP_ID=""
  local ledger=()
  [ -f "$rm" ] || { note "no ROADMAP.md at $rm — no row appended"; return 1; }
  [ -n "$4" ] && ledger=(--ledger "$4")
  mkdir -p "$OUT" 2>/dev/null
  id="$(python3 "$VM_ROOT/scripts/dev/roadmap.py" --file "$rm" add --class "$1" --title "$2" \
        --source "$3" --dedup-key "$5" "${ledger[@]+"${ledger[@]}"}" 2>"$err")"; rc=$?
  why="$(grep -m1 'Dedup-Key' "$err" 2>/dev/null | sed 's/^roadmap.py: //')"
  case "$rc" in
    0) ROADMAP_ID="$id"; return 0 ;;
    4) note "roadmap: $why — no second row" ;;
    *) note "roadmap.py add failed (exit $rc): $(tail -1 "$err" 2>/dev/null | sed 's/^roadmap.py: //') — no row appended" ;;
  esac
  return 1
}

# seen.md doubles as the dedup memory: a step that fails the same way every week
# must not produce a new roadmap row every week. Same step + same marker inside
# 30 days -> history.csv only. A REG passes its base in front of the marker: a
# marker like "FAIL monitoring pytest" names no cause, and a PASS since then (a
# new base) makes the next red a new regression, not the reported one (R-1934).
seen_recently() {  # seen_recently <kind> <key> <marker>
  local seen="$PRIVATE_DIR/seen.md" cutoff line d
  [ -f "$seen" ] || return 1
  cutoff="$(date -d '30 days ago' +%F 2>/dev/null || echo 0000-00-00)"
  while IFS= read -r line; do
    d="$(printf '%s' "$line" | awk -F' · ' '{print $3}')"
    [ -n "$d" ] || continue
    # Plain string compare: ISO dates sort chronologically.
    [ "$d" \> "$cutoff" ] && return 0
  done < <(grep -F "$1 · $2 · " "$seen" 2>/dev/null | grep -F " · $3")
  return 1
}
seen_record() {  # seen_record <kind> <key> <marker>
  local seen="$PRIVATE_DIR/seen.md"
  mkdir -p "$PRIVATE_DIR" 2>/dev/null || return 0
  printf '%s · %s · %s · %s\n' "$1" "$2" "$DATE" "$3" >> "$seen"
}

# The short ledger: a draft in the shape of `/feature-plan --kurz` (head with
# Review: am Ende and Heavy:, the proof lines of tasks/README.md), which
# `/feature-plan --kurz` completes with component, Verify and Semantik.
write_reg_ledger() {  # write_reg_ledger <name> <step> <marker> <base> <roadmap-id> <slug>
  local f="$ROOT/tasks/$1.md" step="$2" marker base="$4" rid="$5" slug="$6" head_line=""
  # The ledger lands in the public tree: the marker goes in masked like the reason,
  # the rest of it word for word for whoever fixes the step.
  marker="$(mask_addr "$3")"
  mkdir -p "$ROOT/tasks" 2>/dev/null || return 1
  # Someone may be working on it already: an existing ledger is never replaced.
  [ ! -e "$f" ] || { note "reg ledger: tasks/$1.md exists — left as it is"; return 0; }
  # HEAD: is linted as a SHA; a run that could not read its commit leaves the
  # line out, newline and all.
  case "$COMMIT" in *[!0-9a-f]* | "") ;; *) head_line="HEAD: $COMMIT"$'\n' ;; esac
  cat > "$f" <<LEDGER
<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Regression $step ($DATE) — Task-Ledger
Status: geplant · Branch: feature/$1 · Review: am Ende
Roadmap: $rid · Quelle: Wochenlauf $STAMP
Heavy: linux-full — der Schritt ist im Wochenlauf rot; der Fix beweist sich auf einer Box (\`/test\`: \`bash scripts/tests/run.sh all --strict --step "$step"\`)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### R1 — $step wieder grün  [ ]
Komponente: (aus dem Schritt ableiten)
Änderung: erst den Fehler reproduzieren, dann die Ursache beheben — kein Workaround, der den Schritt nur wieder grün färbt.
Beweis: $BRANCH@$COMMIT · \`bash scripts/tests/run.sh all --strict --step "$step"\` → rot mit \`$marker\` (erste Box 3x, frische Zweit-VM), grün auf \`$base\`
Dedup-Key: reg:$slug
${head_line}Verify: bash scripts/dev/verify.sh <komponente> --strict

## Beweis (heavy.sh, $STAMP)
- Schritt \`$step\` war auf der ersten Box 3x rot, jedes Mal mit demselben Marker: \`$marker\`
- auf einer frischen zweiten VM (Lane w2) ebenfalls rot
- auf dem letzten PASS-Commit \`$base\` in derselben Lane grün
- Artefakte: \`$OUT\`
LEDGER
  note "reg ledger: tasks/$1.md"
}

reg_finding() {  # reg_finding <step> <marker> <base>
  local step="$1" marker="$2" base="$3" slug name id sum
  if seen_recently reg "$step" "${base:0:12} · $marker"; then
    note "reg '$step' already reported within 30 days against ${base:0:8} — history.csv only"
    return 0
  fi
  # The name is the slug of the REG worktree and its lane (worktree-setup.sh):
  # lowercase [a-z0-9-], at most 40 characters, no dash at either end (R-1123).
  slug="$(printf '%s' "$step" | tr 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' 'abcdefghijklmnopqrstuvwxyz' \
    | tr -c 'abcdefghijklmnopqrstuvwxyz0123456789' '-' | tr -s '-' | sed 's/^-//; s/-$//')"
  name="reg-$DATE-$slug"
  # A cut name ends on a checksum of the step: two steps with the same first
  # characters would share a name, and with it a ledger and a branch (R-1805).
  if [ "${#name}" -gt 40 ]; then
    sum="$(printf '%s' "$step" | sha256sum | cut -c1-6)"
    name="$(printf '%s' "$name" | cut -c1-33 | sed 's/-*$//')-$sum"
  fi
  roadmap_append REG \
    "$step rot im Wochenlauf $DATE" \
    "weekly $DATE · ${COMMIT:0:8} · Zweit-VM rot · Basis ${base:0:8} grün" \
    "tasks/$name.md" "reg:$slug" || return 0
  id="$ROADMAP_ID"
  note "roadmap: $id ($PRIVATE_DIR/ROADMAP.md)"
  write_reg_ledger "$name" "$step" "$marker" "$base" "$id" "$slug"
  seen_record reg "$step" "${base:0:12} · $marker"
}

# ── audit.yml, read not run ───────────────────────────────────────────────────
# The dependency audit runs on its own schedule; the weekly report is where Kevin
# looks, so its verdict belongs there. Anonymous (the repo is public), bounded,
# and a failure to ASK is never a failure of the run.
AUDIT_LINE=""
check_audit() {
  local json concl when
  json="$(curl -fsSL --max-time 10 \
    'https://api.github.com/repos/AdminCave/AdminHelper/actions/workflows/audit.yml/runs?branch=main&per_page=1' 2>/dev/null)" \
    || { AUDIT_LINE="nicht abfragbar (Netz/Rate-Limit)"; return 0; }
  concl="$(printf '%s' "$json" | sed -n 's/.*"conclusion"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)"
  when="$(printf '%s' "$json" | sed -n 's/.*"created_at"[[:space:]]*:[[:space:]]*"\([^"T]*\)T.*/\1/p' | head -1)"
  [ -n "$concl" ] || { AUDIT_LINE="keine Läufe gefunden"; return 0; }
  AUDIT_LINE="$concl (Lauf $when)"
  # One roadmap row per red PHASE, not per red run: audit.yml runs weekly, and a
  # per-run key produced a fresh REL row every Monday until someone fixed the
  # dependency. The entry stays open in seen.md until a green run resolves it.
  case "$concl" in
    success)
      # Only a GREEN run closes the entry. cancelled / timed_out / skipped say
      # nothing about the dependencies and must not flip the state either way.
      if audit_open; then
        seen_record deps-audit resolved "$when"
        note "audit.yml green again (run $when) — deps-audit entry resolved"
      fi
      return 0 ;;
    failure) ;;
    *) return 0 ;;
  esac
  if audit_open; then
    note "audit.yml red (run $when), roadmap row already open — report only"
    return 0
  fi
  local id
  roadmap_append REL "Dependency Audit rot (audit.yml, Lauf $when)" \
    "audit.yml $when · weekly $DATE" "" "rel:deps-audit" || return 0
  id="$ROADMAP_ID"
  note "roadmap: $id (audit.yml red)"
  seen_record deps-audit open "$when"
}
# The last deps-audit line decides: `open` (or the pre-3b key `deps-audit`) means
# the roadmap already carries the red audit; `resolved` means a green run closed it.
audit_open() {
  local last
  last="$(grep -aE '^deps-audit · ' "$PRIVATE_DIR/seen.md" 2>/dev/null | tail -1 | awk -F' · ' '{print $2}')"
  case "$last" in open|deps-audit) return 0 ;; *) return 1 ;; esac
}

# seen.md is the quarantine list Kevin reads: one line per quarantined step, with
# how often it has happened, so a step that keeps coming back is visible as a
# pattern rather than as three unrelated notes.
quarantine() {  # quarantine <step>
  local step="$1" seen="$PRIVATE_DIR/seen.md" n=1 until
  mkdir -p "$PRIVATE_DIR" 2>/dev/null || { note "cannot write $seen"; return 0; }
  # `grep -c` prints 0 AND exits 1 when nothing matches, so a `|| echo 0` fallback
  # yields "0\n0" and the arithmetic dies with a syntax error. Take the count as-is.
  [ -f "$seen" ] && n=$(( $(grep -cF "quarantine · $step · " "$seen" 2>/dev/null | head -1) + 1 ))
  until="$(date -d '+30 days' +%F 2>/dev/null || echo '?')"
  printf 'quarantine · %s · %s · %s · Ablauf +30 d (%s)\n' "$step" "$DATE" "$n" "$until" >> "$seen"
}

# capstone_scan <log> -> one line per event, tab-separated:
#   A<TAB><role>            a role's setup could not run / was cut short
#   F<TAB><role><TAB><text> a FAIL assertion, with the role of the section it fell in
# The role is read from the "== … ==" section headers multibox prints; a failure
# that follows an aborted setup of the same role is a consequence of the abort,
# not a product defect, and is filed as infra by run_capstone. On 2026-09-11 all
# eight capstone failures were such consequences (moncheck and tunnel setups
# cancelled mid-apt) and the report could not say so.
capstone_scan() {  # capstone_scan <logfile>
  awk '
    function role_of(h) {
      h = tolower(h)
      if (h ~ /moncheck/)                  return "moncheck"
      if (h ~ /tunnel/)                    return "tunnel"
      if (h ~ /cross-distro|rpm/)          return "rpm"
      if (h ~ /desktop|gui/)               return "desktop"
      if (h ~ /provision each agent/)      return "agent"
      # A role of its own, not agent and not other: an agent abort does not
      # excuse a Docker failure on the box that did provision, and an abort
      # inside the stage does not excuse the ingest assertion (other) after it.
      if (h ~ /^== docker /)               return "docker"
      if (h ~ /server|stack/)              return "server"
      return "other"
    }
    # A box that never arrived is known by the ROLE the wrapper names in the
    # line, not by the section it was cloned in: agent boxes are cloned under
    # the "clone 1 server + N agent" header and the desktop box before its own
    # header, so keying on the header would land on the wrong role — and excuse
    # a real failure there.
    function role_of_lease_fail(t) {
      # multibox prints the strict follow-up of a lost desktop box without a
      # header of its own (the GUI header sits in the success branch); it
      # belongs to that box, not to the section it happens to fall in.
      if (t ~ /^strict: .*\(no desktop box\)/)  return "desktop"
      # The Docker stage prints its header either way, but without a
      # provisioned agent box its strict follow-up belongs to that box.
      if (t ~ /^strict: .*\(no provisioned agent box\)/)  return "agent"
      if (t ~ /^server lease/)        return "server"
      if (t ~ /^agent[0-9]* lease/)   return "agent"
      if (t ~ /^moncheck-box lease/)  return "moncheck"
      if (t ~ /^rpm-agent lease/)     return "rpm"
      if (t ~ /^(tunnel-agent|visitor) lease/) return "tunnel"
      if (t ~ /^desktop lease/)       return "desktop"
      return ""
    }
    /^== / { role = role_of($0); next }
    # The visitor box is its own clone but belongs to the tunnel scenario: the
    # section header and role_of_lease_fail both file it under `tunnel`, and the
    # two halves have to agree — a role named here that the FAIL lookup spells
    # differently turns a lost box into a product failure, which is the one
    # thing this scan exists to prevent.
    function norm(r) { return (r == "visitor") ? "tunnel" : r }
    # A box that never arrived. multibox names the role it was cloning; vm.py
    # names the box once it has one.
    /^(clone failed for role|clone printed no VMID for role|no address for) [a-z]+/ {
      r = $0; sub(/^(clone failed for role|clone printed no VMID for role|no address for) /, "", r); sub(/ .*/, "", r)
      if (r == "") r = (role == "" ? "other" : role)
      print "A\t" norm(r); next }
    /^[a-z]+ box [0-9]+ never came up/ {
      r = $0; sub(/ box .*/, "", r); print "A\t" norm(r); next }
    # vm.py could not carry out the role command at all: the sync that never
    # delivered the tree, the ssh that never answered, the bound that ran out.
    # Anchored on the vm.py prefix, not on a bare phrase a role script might
    # echo from a tool log. NO APOSTROPHES in here — this awk program lives in a
    # single-quoted shell string, and one would end it.
    /^vm\.py: (sync|ssh|timeout|no ssh|no ip|clone)/ {
      if (role == "") role = "other"; print "A\t" role; next }
    /^[[:space:]]*FAIL / { t = $0; sub(/^[[:space:]]*FAIL[[:space:]]*/, "", t)
      r = role_of_lease_fail(t); if (r == "") r = (role == "" ? "other" : role)
      print "F\t" r "\t" t }
  ' "$1" 2>/dev/null
}

run_capstone() {
  echo "== capstone: multibox.sh --capstone --strict =="
  local log="$OUT/multibox.log" rc=0 t0=$SECONDS secs_layer
  # In `weekly` the `all` layer leaves its 6 GB desktop box running, and the
  # capstone now checks capacity for all seven roles BEFORE its first clone —
  # asking for an eighth box can fail a run that would otherwise fit. Handing
  # the warm one over takes the desktop role out of that sum and skips ~30 min
  # of re-bootstrap.
  #
  # ONLY in `weekly`, where run_all just leased that box and wrote the entry a
  # minute ago. warm.env outlives a run, so in `capstone` mode the entry is
  # either stale — multibox trusts AH_DESKTOP_VM unchecked, and `vm.py: no VM
  # '3001' in pool` matches no abort rule, so a dead id would be filed as a
  # product failure — or it belongs to Kevin's fast loop, which this run has no
  # business driving a 50-minute GUI suite over.
  local warm_desktop=""
  [ "$MODE" = weekly ] && warm_desktop="$(warm_get desktop)"
  [ -n "$warm_desktop" ] && note "capstone reuses the warm desktop box $warm_desktop"
  AH_DESKTOP_VM="$warm_desktop" bash "$MB_WRAPPERS/multibox.sh" --capstone --strict >"$log" 2>&1 || rc=$?
  secs_layer=$((SECONDS - t0))
  tail -25 "$log" | mask_stream | sed 's/^/  /'
  capture_summary "$log" 'multibox:' || note "no multibox summary line in multibox.log"
  # INFRA first, exactly as in run_all: an unleasable server box prints a
  # "FAIL server lease" line and aborts, so scraping the assertions first would
  # file that one failure as several product defects in history.csv.
  local marker; marker="$(infra_marker "$log" capstone)"
  if [ -n "$marker" ]; then
    set_infra "the capstone could not run: $marker"
    note "infra marker in multibox.log: $marker"
    FINDINGS+=("capstone|-|infra|$secs_layer|multibox|$marker")
    return 0
  fi
  # Each red assertion by name, so the report says WHICH guard failed — and
  # whether it failed on its own or because that role never got its setup (then
  # it is infra, filed per role, not a product defect).
  local kind role line aborted="" infra_n=0 fail_n=0
  while IFS=$'\t' read -r kind role line; do
    case "$kind" in
      A) case " $aborted " in *" $role "*) ;; *) aborted="${aborted:+$aborted }$role" ;; esac ;;
      F) [ -n "$line" ] || continue
         # FINDINGS is '|'-separated, and an assertion text may contain one — it
         # would shift every later column of the CSV and break the report table.
         case " $aborted " in
           *" $role "*) FINDINGS+=("capstone|${line//|/ }|infra|0|multibox|setup abort: $role"); infra_n=$((infra_n + 1)) ;;
           *)           FINDINGS+=("capstone|${line//|/ }|fail|0|multibox|assertion");           fail_n=$((fail_n + 1)) ;;
         esac ;;
    esac
  done < <(capstone_scan "$log")
  [ -n "$aborted" ] && note "setup could not run for: $aborted ($infra_n failure(s) filed as infra)"
  case "$rc" in
    0)  FINDINGS+=("capstone|-|pass|$secs_layer|multibox|") ;;
    74) set_infra "multibox.sh exited 74 (infrastructure)"
        FINDINGS+=("capstone|-|infra|$secs_layer|multibox|wrapper exit 74") ;;
    *)  if [ "$fail_n" -eq 0 ] && [ -n "$aborted" ]; then
          # The run happened (there is a summary line), but every failure follows a
          # cancelled setup: nothing was learned about the code, so UNVERIFIED — with
          # the cause named, not "could not run".
          local roles_n mb_summary
          roles_n=$(printf '%s\n' "$aborted" | wc -w)
          # The multibox line from THIS log — SUMMARY_LINES also holds the `all`
          # layer's line in weekly mode and may be empty in capstone mode.
          mb_summary="$(grep -a 'multibox:' "$log" | tail -1 | sed 's/^[[:space:]]*//')"
          set_infra "capstone infra: das Setup von $roles_n Rolle(n) kam nicht durch ($aborted); ${mb_summary:-keine Summary-Zeile} — die $infra_n Fehler folgen dem Abbruch"
          FINDINGS+=("capstone|-|infra|$secs_layer|multibox|setup aborts: $aborted")
        else
          set_fail
          FINDINGS+=("capstone|-|fail|$secs_layer|multibox|wrapper exit $rc")
        fi ;;
  esac
}

# ── report + history ──────────────────────────────────────────────────────────
csv_field() {  # csv_field <value> -> RFC 4180: quoted when it carries , " or a newline
  case "$1" in
    *[,\"]*|*$'\n'*) printf '"%s"' "${1//\"/\"\"}" ;;
    *) printf '%s' "$1" ;;
  esac
}
write_history() {
  mkdir -p "$PRIVATE_DIR" 2>/dev/null || { note "cannot write $HISTORY"; return 0; }
  [ -f "$HISTORY" ] || echo "datum,commit,tree_hash,ebene,schritt,ergebnis,sekunden,vm" > "$HISTORY"
  local e ebene schritt ergebnis secs vm
  for e in ${FINDINGS+"${FINDINGS[@]}"}; do
    IFS='|' read -r ebene schritt ergebnis secs vm _ <<<"$e"
    # Step names come from assertion texts and may carry commas or quotes; RFC 4180
    # quoting keeps the row parseable for every CSV reader (and for last_pass_commit,
    # whose awk only ever looks at rows whose step is "-").
    printf '%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "$DATE" "$COMMIT" "$TREE" "$ebene" "$(csv_field "$schritt")" "$(csv_field "$ergebnis")" "$secs" "$(csv_field "$vm")" >> "$HISTORY"
  done
  note "history: $HISTORY"
}

write_report() {
  local e ebene schritt ergebnis secs vm detail vms_now junit_n
  junit_n="$(find "$OUT/junit" -type f -name '*.xml' 2>/dev/null | wc -l)"
  {
    # EXACTLY one line, and it is the first: the hook and `/test status` read it.
    if [ "$VERDICT" = "UNVERIFIED" ]; then echo "UNVERIFIED ($REASON)"; else echo "$VERDICT"; fi
    echo ""
    echo "# Wochenlauf $STAMP"
    echo ""
    echo "- Modus: \`$MODE\`"
    echo "- Commit: \`$COMMIT\` · Tree: \`$TREE\`"
    echo "- Artefakte: \`$OUT\`"
    echo "- JUnit: $junit_n XML in \`$OUT/junit\`"
    echo ""
    echo "## Summary-Zeilen (wörtlich)"
    echo ""
    if [ "${#SUMMARY_LINES[@]}" -eq 0 ]; then echo "    (keine — kein Wrapper hat eine Summary-Zeile gedruckt)"
    else printf '    %s\n' "${SUMMARY_LINES[@]}"; fi
    echo ""
    echo "## Schritte"
    echo ""
    echo "| Ebene | Schritt | Ergebnis | s | VM | Detail |"
    echo "|---|---|---|---|---|---|"
    for e in ${FINDINGS+"${FINDINGS[@]}"}; do
      IFS='|' read -r ebene schritt ergebnis secs vm detail <<<"$e"
      echo "| $ebene | $schritt | $ergebnis | $secs | $vm | $detail |"
    done
    echo ""
    local sichten=""
    for e in ${FINDINGS+"${FINDINGS[@]}"}; do
      IFS='|' read -r ebene schritt ergebnis secs vm detail <<<"$e"
      case "$ergebnis" in unbestaetigt|extern|fund) sichten="$sichten- \`$schritt\` ($ergebnis): $detail
" ;; esac
    done
    if [ -n "$sichten" ]; then
      echo "## Kevin sichtet"
      echo ""
      printf '%s' "$sichten"
      echo ""
    fi
    if [ "${#NOTES[@]}" -gt 0 ]; then
      echo "## Notizen"
      echo ""
      printf -- '- %s\n' "${NOTES[@]}"
      echo ""
    fi
    echo "## audit.yml"
    echo ""
    echo "    ${AUDIT_LINE:-nicht abgefragt}"
    echo ""
    echo "## VMs nach dem Lauf"
    echo ""
    echo '```'
    # `list` exits 74 when it FINDS something (a leak), and prints the table
    # anyway — so the fallback is keyed on there being no output at all.
    vms_now="$(vm_py list 2>&1)"; printf '%s\n' "${vms_now:-(vm.py list unavailable)}"
    echo '```'
  } > "$REPORT"
  echo "  report: $REPORT"
}

# ── notification (off by default) ─────────────────────────────────────────────
# The run takes hours and is started in the evening; --notify pushes the one line
# that matters plus where to read the rest. A failed POST is a failed POST, never
# a failed run — the report on disk is the result.
notify() {
  [ "$NOTIFY" = 1 ] || return 0
  local url="${AH_NOTIFY_URL:-}" head
  if [ -z "$url" ]; then
    note "--notify: AH_NOTIFY_URL is not set (declare it in .devenv.sh) — nothing sent"
    return 0
  fi
  head="$(head -1 "$REPORT" 2>/dev/null)"
  if curl -fsS -m 10 -X POST --data-binary "heavy.sh[$MODE] ${head:-?} — $REPORT" "$url" >/dev/null 2>&1; then
    note "--notify: sent"
  else
    note "--notify: POST failed (the report is on disk regardless)"
  fi
}

commit_private() {
  [ -d "$PRIVATE_DIR/.git" ] || { note "no private repo at $PRIVATE_DIR — files written, nothing committed"; return 0; }
  # One file at a time: `git add a b c` adds NOTHING when one pathspec does not
  # match, and seen.md only exists once something wrote it. ROADMAP.md is not
  # ours: roadmap.py commits every row it adds itself.
  local f
  for f in history.csv seen.md; do
    [ -e "$PRIVATE_DIR/$f" ] && git -C "$PRIVATE_DIR" add "$f" 2>/dev/null
  done
  # -q and no push: the private repo is Kevin's to push (CLAUDE.md).
  git -C "$PRIVATE_DIR" commit -qm "weekly $DATE" 2>/dev/null \
    && note "committed in $PRIVATE_DIR (not pushed)" \
    || note "nothing to commit in $PRIVATE_DIR"
}

# ── run ───────────────────────────────────────────────────────────────────────
echo "heavy.sh $MODE — $STAMP (commit ${COMMIT:0:8})"
if preflight; then
  case "$MODE" in
    all)      run_all ;;
    capstone) run_capstone ;;
    weekly)
      run_all
      # Seven VMs must not burn into an already-known infrastructure problem.
      if [ "$VERDICT" = "UNVERIFIED" ]; then
        note "capstone skipped: the 'all' layer is UNVERIFIED — fix the infrastructure first"
      else
        # The capstone fits its roles before the first clone; the GUI box is no
        # longer needed and would only stand in the way.
        release_gui_box "before the capstone"
        run_capstone
      fi ;;
  esac
  # Before the report: its note belongs in it, and the VM list there shows the
  # box gone.
  settle_gui_box
fi

check_audit
write_history
# BEFORE the report: its note ("committed" / "no private repo") belongs in the
# report, and NOTES is frozen the moment write_report runs.
commit_private
write_report
notify

echo ""
echo "──────────────────────────────────────────────"
if [ "$VERDICT" = "UNVERIFIED" ]; then echo "  heavy.sh[$MODE]: UNVERIFIED ($REASON)"; exit 74; fi
echo "  heavy.sh[$MODE]: $VERDICT"
[ "$VERDICT" = "PASS" ] || exit 1
exit 0
