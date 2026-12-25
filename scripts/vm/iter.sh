#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# iter.sh — the fast dev loop. Reuses a warm box (scripts/vm/warm.sh), re-syncs
# only the changed source (target/ + node_modules/ survive the delete-sync →
# cargo/npm rebuild incrementally), and pulls the box's .ah-out back on every
# run. Minutes, not ~40. On failure the box is kept for `vm.py ssh`.
#
#   bash scripts/vm/iter.sh [--slot desktop|gui] <lint|unit|quick|integration|e2e|all> \
#        [--strict] [--only <keys…>] [--step <name>] [--part <gui|rest>] [--exclude <ids…>]
#       run run.sh <layer> on the warm full box, forwarding its flags (AH_ONLY=
#       "server web" is the env form of --only — the per-task fast loop)
#   bash scripts/vm/iter.sh [--slot desktop|gui] --cmd '<command>'
#       sync + run an arbitrary command on the warm full box (a task's Verify:)
#   bash scripts/vm/iter.sh --desktop [spec ...]
#       drive the Tauri GUI on the warm desktop box against the warm server box
#
# --slot (leading, default desktop) picks the warm box: `desktop` is the fast
# loop's box, `gui` the lane's second full box (warm.sh gui) that heavy.sh runs
# the GUI part of `all` on. VMID, name and frist all come from that slot.
#
# AH_NO_SYNC=1  -> drop --sync (re-run the already-synced tree, e.g. a flaky retry).
# AH_DRY_RUN=1  -> LAYER FORM ONLY: print the remote command and exit, WITHOUT
#                  cloning a box (--cmd and --desktop still warm; --desktop needs
#                  the warm pond for the server IP, so a dry run cannot mean much
#                  there). The argument handling is otherwise only observable by
#                  burning a VM.
# AH_OUT_DIR    -> where the box's .ah-out is pulled to (default .ah-out).
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/vm/lib.sh
. "$DIR/lib.sh"
cd "$VM_ROOT" || exit 1
# Read before vm_load_env, as every refusal here is: a wrong slot must reach
# neither the hypervisor nor a box. --desktop has no choice to make — the pond
# warm.sh builds is the server box and the desktop slot.
SLOT=desktop
if [ "${1:-}" = "--slot" ]; then
  case "${2:-}" in
    desktop|gui) SLOT="$2"; shift 2 ;;
    *) echo "invalid slot '${2:-}' (desktop|gui)"; exit 2 ;;
  esac
  [ "${1:-}" != "--desktop" ] || { echo "--slot does not apply to --desktop (the pond uses the desktop slot)"; exit 2; }
fi
# A dry run never reaches the hypervisor, so it must not demand a token either:
# that is what lets the argument handling be tested off this box — in CI, in a
# fresh clone, anywhere without the gitignored provider env.
# The lane is checked before warm.env is read, as reap.sh and warm.sh do: a run
# syncs onto the box a slot names. A dry run reaches no box.
if [ "${AH_DRY_RUN:-0}" != "1" ]; then
  vm_load_env || exit 1
  vm_lane >/dev/null || exit 2
fi

OUT_DIR="${AH_OUT_DIR:-.ah-out}"
# The box's own stdout, kept as a file as well as shown: heavy.sh reads the
# summary line out of it when a wrapper died before printing one, and a human
# watching a 40-minute layer should not have to guess whether it is alive.
BOX_LOG="$OUT_DIR/last.out.log"
# --extend renews with the frist the box was WARMED with (warm.sh records it as
# <slot>_ttl), not with this script's own default: a box warmed for 20 minutes
# must not turn into an 8-hour box because someone ran a lint on it (R-0049).
# An explicit AH_WARM_TTL still wins; a warm.env from before the key existed
# keeps the old 8h renewal.
TTL="${AH_WARM_TTL:-$(warm_get "${SLOT}_ttl")}"; TTL="${TTL:-8h}"

# The box does not rely on a .git of its own: from the main checkout the sync
# carries the repository along, from a worktree only a pointer file whose gitdir
# does not exist on the box — and the box needs no repository (Kevin, 2026-09-25).
# run.sh takes these two values before anything the box's git answers
# (evidence_field): the box's own hash, taken over the tree the sync shaped,
# never matches this one, and from a worktree the box answers nothing at all.
# Computed here, over the tree that is about to be synced.
#
# Nothing is passed under AH_NO_SYNC: the box then keeps an OLDER tree, and
# labelling it with today's hash would be a run claiming a tree it never saw.
# Empty evidence is honest, wrong evidence is not.
evidence_envs() {
  [ "${AH_NO_SYNC:-0}" = 1 ] && return 0
  local head tree
  head="$(git rev-parse HEAD 2>/dev/null)"
  tree="$(bash "$DIR/../dev/tree-hash.sh" 2>/dev/null)"
  # All-or-nothing on purpose: a garbled value discards the good one too, rather
  # than shipping half an identity that looks complete.
  case "$head$tree" in *[!0-9a-f]*) return 0 ;; esac
  [ -n "$head" ] && printf ' AH_HEAD=%s' "$head"
  [ -n "$tree" ] && printf ' AH_TREE_HASH=%s' "$tree"
  return 0
}

mkdir -p "$OUT_DIR"
SYNC=(--sync); [ "${AH_NO_SYNC:-0}" = 1 ] && SYNC=()
# Every green line carries it: without the sync the box ran the tree it last got,
# and a retry after an edit would otherwise read as green for code that never ran.
STALE=""; [ "${AH_NO_SYNC:-0}" = 1 ] && STALE=" (AH_NO_SYNC: the box ran its last synced tree, not this checkout)"

# box_run <vmid> <timeout> <command…> — the one place that calls vm.py run.
# Every run extends the warm box's lease, so a loop that is being worked on does
# not expire under the hands of the person working on it, and pulls .ah-out so
# the screenshots and service logs of a failed journey are local afterwards.
# The remote exit code is this function's, unchanged: a red suite stays 1, and
# vm.py's own 74 (no ssh, capacity, timeout) stays 74 so heavy.sh can sort it
# away as infrastructure instead of reporting a test that never ran.
#
# With the name warm.sh recorded for the slot, vm.py holds the box against it in
# fresh state: a VMID the pool has handed to another box since is refused before
# anything is synced. That ends this script with vm.py's exit, not as a red run.
box_run() {
  local vmid="$1" tmo="$2" name rc; shift 2
  local expect=()
  name="$(warm_get "${SLOT}_name")"
  [ -z "$name" ] || expect=(--expect-name "$name")
  vm_py run "$vmid" "${SYNC[@]}" --timeout "$tmo" --out "$OUT_DIR" --extend "$TTL" "${expect[@]}" \
    -- "$@" 2>&1 | tee "$BOX_LOG"
  rc="${PIPESTATUS[0]}"
  # vm.py's own refusal of this VMID, on the line it writes to stderr — not any line
  # of a suite's output that happens to end the same way.
  if [ "$rc" = 2 ] && [ -n "$name" ] && grep -qE "^vm\.py: $vmid is .* — refusing\$" "$BOX_LOG"; then
    echo "  ✗ box $vmid is not the warm slot's box $name now — nothing was synced; next: bash scripts/vm/warm.sh $SLOT"
    exit "$rc"
  fi
  return "$rc"
}

report_fail() {
  echo ""
  echo "  ✗ FAILED — auto-debug captured (no re-run needed):"
  echo "    output : $BOX_LOG   (full, untruncated)"
  echo "    pulled : $OUT_DIR/  (screenshots/*.png + service logs)"
  echo "    inspect: python3 scripts/vm/vm.py ssh $1   (box kept)"
}

if [ "${1:-}" = "--desktop" ]; then
  shift
  # warm.sh pond ensures server (stack up + creds) AND desktop are warm; idempotent.
  bash "$DIR/warm.sh" pond >/dev/null || exit 1
  DT="$(warm_get desktop)"; SRV_IP="$(warm_get server_ip)"
  PW="$(warm_get server_admin_pw)"; KEY="$(warm_get server_monitor_key)"
  [ -n "$DT" ] && [ -n "$SRV_IP" ] || { echo "warm pond not ready (run: warm.sh pond)"; exit 1; }
  echo "== desktop GUI on $DT vs https://$SRV_IP (specs: ${*:-default}) =="
  # ONE quoted string, not separate arguments: `vm.py run` joins its command with
  # spaces (verb_run), so an empty $PW would vanish and $KEY would slide into its
  # place — the box would then be handed a monitor key as the admin password.
  # The old wrapper handed argv to exec and kept empty elements; this is the
  # shape that survives the join. The single quotes hold because the values are
  # an IPv4, a hex password and a urlsafe key — none can contain a quote;
  # multibox.sh builds the same stage the same way and says the same thing.
  if box_run "$DT" 3000 \
       "bash scripts/tests/box_desktopbox.sh '$SRV_IP' '$PW' '$KEY' $*"; then
    echo "  ✓ desktop journeys green$STALE"
  else rc=$?; report_fail "$DT"; exit "$rc"; fi
elif [ "${1:-}" = "--cmd" ]; then
  shift
  CMD="${*:-}"
  [ -n "$CMD" ] || { echo "usage: iter.sh --cmd '<command>'"; exit 2; }
  bash "$DIR/warm.sh" "$SLOT" >/dev/null || exit 1
  BOX="$(warm_get "$SLOT")"
  [ -n "$BOX" ] || { echo "no warm box (run: warm.sh $SLOT)"; exit 1; }
  echo "== cmd on warm box $BOX: $CMD =="
  # run.sh's python suites install into the box venv (AH_VENV, default ~/.cache/ah-venv)
  # and only run.sh activates it — bridge it here so a task Verify like
  # 'python3 -m pytest …' sees the same deps. The $-expansion happens ON THE BOX.
  VENVPRE='v="${AH_VENV:-$HOME/.cache/ah-venv}"; [ -f "$v/bin/activate" ] && . "$v/bin/activate"; '
  # Same reason as the layer form: a Verify: command that writes an artifact needs
  # the evidence fields too, and the box cannot derive them.
  CMDENVS="$(evidence_envs)"; CMDENVS="${CMDENVS# }"
  [ -n "$CMDENVS" ] && VENVPRE="export $CMDENVS; $VENVPRE"
  if box_run "$BOX" 3000 "$VENVPRE$CMD"; then
    echo "  ✓ cmd green$STALE"
  else rc=$?; report_fail "$BOX"; exit "$rc"; fi
else
  LAYER="${1:-quick}"
  [ $# -gt 0 ] && shift
  # Forward run.sh's flags (--strict, --only, --step, --part, --exclude) instead of dropping them:
  # `iter.sh quick --strict` used to run the box suite WITHOUT the strict mode
  # and still report green — the failure mode stage 1 exists to remove.
  # Each argument is shell-quoted because the result is embedded in the remote
  # command string; an unknown flag is rejected rather than forwarded blind.
  FLAGS="" FLAGS_SHOWN=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --strict|--only|--step) ;;
      # run.sh reads an empty --part as no part and runs the whole layer: a run
      # meant for one box's part would run both parts there, without a word.
      --part) [ -n "${2:-}" ] || { echo "--part needs gui or rest"; exit 2; } ;;
      # run.sh refuses an --exclude without an id too, but only on the box, after
      # the lease. Its ids pass as plain words, like the keys of --only.
      --exclude) case "${2:-}" in ''|--*) echo "--exclude needs at least one step id"; exit 2 ;; esac ;;
      --*) echo "unsupported flag for the box run: $1 (use --strict, --only, --step, --part, --exclude)"; exit 2 ;;
    esac
    FLAGS="$FLAGS $(printf '%q' "$1")"; FLAGS_SHOWN="$FLAGS_SHOWN $1"; shift
  done
  # Same rule as AH_ONLY below, for the same reason: reject BEFORE warming, and
  # reject anything that could break out of the remote command string. A forgotten
  # layer (`iter.sh --strict`) used to become LAYER="--strict", slip past the flag
  # check above and clone a VM just to fail on the box. Charset, not a layer list:
  # run.sh stays the single authority on which layers exist.
  case "$LAYER" in ''|-*|*[!a-z0-9-]*)
    echo "invalid layer '$LAYER' (lint|unit|quick|integration|e2e|all)"; exit 2 ;;
  esac
  # Validate AH_ONLY BEFORE warming — a rejected value must not clone a box.
  # The value is embedded in the remote command string → reject anything beyond
  # the key charset so a stray quote can't break/inject the box shell; run.sh
  # validates the keys themselves.
  case "${AH_ONLY:-}" in *[!a-z0-9\ -]*)
    echo "invalid AH_ONLY '${AH_ONLY:-}' (lowercase keys, space-separated)"; exit 2 ;;
  esac
  # AH_REQUIRED rides along the same way — same charset rule, same reason.
  case "${AH_REQUIRED:-}" in *[!a-z0-9_\ -]*)
    echo "invalid AH_REQUIRED '${AH_REQUIRED:-}' (step ids, space-separated)"; exit 2 ;;
  esac
  # Forward AH_ONLY so a lane's per-task iteration only runs the touched
  # component's lint/unit steps (run.sh skips the rest). Forward AH_REQUIRED so
  # a caller can name the box's required set; when it is unset, run.sh derives
  # the heavy layers' set itself (heavy.sh relies on that and unsets it).
  ENVS="AH_ALLOW_REAL=1 AH_CAPTURE=1$(evidence_envs)"
  [ -n "${AH_ONLY:-}" ] && ENVS="$ENVS AH_ONLY='$AH_ONLY'"
  [ -n "${AH_REQUIRED:-}" ] && ENVS="$ENVS AH_REQUIRED='$AH_REQUIRED'"
  # Forward the schemathesis budget for the same reason: heavy.sh sets 100 for the
  # weekly box run, and a variable that stays in this shell would leave the box
  # fuzzing with the local default of 5 while the report claims a deep run.
  case "${AH_SCHEMATHESIS_EXAMPLES:-}" in
    *[!0-9]*) echo "invalid AH_SCHEMATHESIS_EXAMPLES '${AH_SCHEMATHESIS_EXAMPLES:-}' (a number)"; exit 2 ;;
  esac
  [ -n "${AH_SCHEMATHESIS_EXAMPLES:-}" ] \
    && ENVS="$ENVS AH_SCHEMATHESIS_EXAMPLES='$AH_SCHEMATHESIS_EXAMPLES'"
  # A box that lives for weeks fills up with build output; make room first (R-2569).
  REMOTE="bash scripts/vm/box_space.sh; $ENVS bash scripts/tests/run.sh $LAYER$FLAGS"
  if [ "${AH_DRY_RUN:-0}" = "1" ]; then
    echo "$REMOTE"; exit 0
  fi
  bash "$DIR/warm.sh" "$SLOT" >/dev/null || exit 1
  BOX="$(warm_get "$SLOT")"
  [ -n "$BOX" ] || { echo "no warm box (run: warm.sh $SLOT)"; exit 1; }
  echo "== run.sh $LAYER$FLAGS_SHOWN on warm box $BOX${AH_ONLY:+ (AH_ONLY=$AH_ONLY)} =="
  # 'all' = integration + GUI-e2e + unit + lint in one go. Green runs on a warm
  # box took 84-98 min lately, and the weekly run of 2026-10-21 went past 6000s
  # once desktop_e2e_workspaces joined; a cold box adds the Tauri release build
  # (~20 min). The bound only catches a hang: a kill mid-suite reads exactly like
  # a test failure (no summary line, box kept) — give the long layer its own headroom.
  case "$LAYER" in all) LAYER_TMO=9000 ;; *) LAYER_TMO=3000 ;; esac
  if box_run "$BOX" "$LAYER_TMO" "$REMOTE"; then
    echo "  ✓ run.sh $LAYER$FLAGS_SHOWN green$STALE"
  else rc=$?; report_fail "$BOX"; exit "$rc"; fi
fi
