#!/usr/bin/env bash
#
# run.sh — single-entry test aggregator for AdminHelper.
#
# One command the VM harness (or a dev) runs on a real Linux box. It mirrors the
# per-component commands in .github/workflows/ci.yml and delegates the heavy
# docker/display suites to the existing scripts/tests/*.sh (which self-SKIP when
# their deps are missing). Every step is dependency-gated, so the SAME command
# degrades gracefully on a bare box and runs fully on a hydrated one
# (see scripts/vm/bootstrap_linux.sh).
#
# Usage:
#   bash scripts/tests/run.sh [lint|unit|quick|integration|e2e|all] [flags]
#     lint         ruff + gofmt + shellcheck            (fast, no stack)
#     unit         all language unit suites             (no docker/display needed;
#                                                         server pytest needs docker/DATABASE_URL)
#     quick        lint + unit                          (default)
#     integration  docker-backed integration/e2e-stack  (needs docker; opt-in)
#     e2e          desktop GUI + web Playwright          (needs docker + display; opt-in)
#     all          everything                            (opt-in)
#
#   Flags (they set the AH_* envs below; the envs stay valid because scripts on a
#   box run without an allowlist, while the flag form is what a Bash allow-rule
#   can match — an env prefix never matches one):
#     --strict         a SKIP of a required step is a FAILURE, not a pass
#     --only <keys…>   restrict lint/unit to the named components (= AH_ONLY)
#     --step <name>    run exactly one step (substring of its name, unambiguous;
#                      a name equal to one step wins over longer ones)
#     --part <gui|rest> run one part of the layer (= AH_PART): gui = the desktop
#                      GUI suites and their smoke test, rest = every other step;
#                      heavy.sh runs the two parts of `all` on two boxes at once
#     --exclude <ids…> leave the named steps out (= AH_EXCLUDE; step ids as in
#                      AH_REQUIRED): not run, not a SKIP, not in the artifact;
#                      the summary names them, an unknown id is exit 2
#
# The heavy layers (integration|e2e|all) refuse to run unless AH_ALLOW_REAL=1,
# so they never fire by accident on a dev box. The /test skill sets it.
#
# AH_ONLY="server web …" limits the lint/unit steps to the named components —
# the per-task fast loop of a parallel lane (see scripts/vm/iter.sh). Filtered
# steps report SKIP (reason AH_ONLY). Keys: server monitoring ca-issuer agent
# desktop (or desktop-rs|desktop-ui|desktop-e2e) web scripts.
#
# AH_REQUIRED="<step-ids…>" (space-separated, usually set in .devenv.sh) is the
# set of steps that MUST really run under --strict; it overrides the built-in
# AH_REQUIRED_DEFAULT per host: the dev box has docker but no display, and its
# heavy steps run on a VM box (CLAUDE.md §8), so its set carries none of them.
# Step ids are listed next to AH_REQUIRED_DEFAULT.
#
# Exit code: non-zero if any step FAILED. Without --strict a SKIP never fails the
# run; with --strict a skipped required step does ("SKIP heisst nicht verifiziert").

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 1

# Layer is positional and optional; everything after it is flags. --only eats all
# following non-flag words, so `--only web desktop-ui` is one list, not a layer.
LAYER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --strict) AH_STRICT=1; shift ;;
    --only)
      shift; _only=""
      while [ $# -gt 0 ]; do case "$1" in --*) break ;; *) _only="$_only $1"; shift ;; esac; done
      [ -n "$_only" ] || { echo "--only needs at least one key"; exit 2; }
      AH_ONLY="${_only# }" ;;
    --step)
      shift; [ $# -gt 0 ] || { echo "--step needs a step name"; exit 2; }
      case "$1" in --*) echo "--step needs a step name, got the flag '$1'"; exit 2 ;; esac
      AH_STEP="$1"; shift ;;
    --part)
      shift; [ $# -gt 0 ] || { echo "--part needs gui or rest"; exit 2; }
      AH_PART="$1"; shift ;;
    --exclude)
      shift; _exclude=""
      while [ $# -gt 0 ]; do case "$1" in --*) break ;; *) _exclude="$_exclude $1"; shift ;; esac; done
      [ -n "$_exclude" ] || { echo "--exclude needs at least one step id"; exit 2; }
      AH_EXCLUDE="${_exclude# }" ;;
    --*) echo "unknown flag: $1 (use --strict, --only <keys…>, --step <name>, --part <gui|rest>, --exclude <ids…>)"; exit 2 ;;
    *)
      [ -z "$LAYER" ] || { echo "unexpected argument: $1 (layer is already '$LAYER')"; exit 2; }
      LAYER="$1"; shift ;;
  esac
done
LAYER="${LAYER:-quick}"
AH_STRICT="${AH_STRICT:-0}"
AH_ONLY="${AH_ONLY:-}"
AH_STEP="${AH_STEP:-}"
AH_PART="${AH_PART:-}"
AH_EXCLUDE="${AH_EXCLUDE:-}"
# The flag and the env form alike, before a step has run: an unknown part would
# filter every step away and leave a run that verified nothing.
case "$AH_PART" in
  ""|gui|rest) ;;
  *) echo "unknown part: '$AH_PART' (use gui or rest)"; exit 2 ;;
esac
export AH_ONLY AH_STRICT

# Steps that MUST really run under --strict. Ids (not display names) so a host can
# override the set in one space-separated line; the effective set is printed with
# the summary so it can never silently shrink a run to nothing.
#   lint/unit: ruff · ruff-vm · gofmt · shellcheck · server-pytest
#              monitoring-pytest · ca-issuer-pytest · schemathesis · go-agent · desktop-cargo
#              desktop-ui-vitest · desktop-e2e-lint · web-vitest · scripts
#              vm-pytest · dev-pytest
#   integration: integration · integration-stack · backup-restore · sse-push
#                agent-monitoring · repo-build · pkg-repo-build · upgrade-path · stack-pytest
#                web-live
#   e2e: web-playwright · desktop-e2e-smoke · desktop-e2e-gui · desktop_e2e_<name>
#        (each GUI suite carries its script name as id, underscores and all)
# Unset AH_REQUIRED + a heavy layer (integration|e2e|all) => the layer's own ids are
# added to the default set (see AH_HEAVY_* below); a host-given AH_REQUIRED wins as is.
AH_REQUIRED_DEFAULT="ruff ruff-vm gofmt shellcheck server-pytest monitoring-pytest ca-issuer-pytest schemathesis go-agent desktop-cargo desktop-ui-vitest desktop-e2e-lint web-vitest scripts vm-pytest dev-pytest"
# Named by the host or derived here? Only an unset (or empty — iter.sh does
# not forward an empty value either) AH_REQUIRED gets the heavy step ids added
# below; a host that names its set keeps exactly that set.
AH_REQUIRED_GIVEN="${AH_REQUIRED:+x}"
AH_REQUIRED="${AH_REQUIRED:-$AH_REQUIRED_DEFAULT}"
# The heavy layers are only ever asked for on a box that has docker and a display,
# so when nobody named a required set, every step of the requested heavy layer is
# required — including the whole-layer guards (`integration`, `desktop-e2e-gui`).
# Without this, `run.sh all --strict` on a box that lacked tauri-cli or the network
# went green with the heavy steps silently SKIPped: the default set above only
# names lint/unit ids, and iter.sh forwards AH_REQUIRED from the client,
# where it is the DEV BOX's (heavy-free) set — heavy.sh unsets it for that reason.
AH_HEAVY_INTEGRATION="integration integration-stack backup-restore sse-push agent-monitoring repo-build pkg-repo-build upgrade-path stack-pytest web-live"
# The GUI suites are globbed from the directory exactly as layer_e2e runs them: a
# hand-kept list would let a ninth suite run without being required, and its
# self-SKIP would be green again — the very hole this block closes.
AH_HEAVY_E2E="web-playwright desktop-e2e-smoke desktop-e2e-gui"
for _f in "$ROOT"/scripts/tests/desktop_e2e_*.sh; do
  _s="$(basename "$_f" .sh)"
  [ "$_s" = "desktop_e2e_skip_test" ] && continue
  AH_HEAVY_E2E="$AH_HEAVY_E2E $_s"
done
unset _f _s
if [ -z "$AH_REQUIRED_GIVEN" ]; then
  case "$LAYER" in
    integration) AH_REQUIRED="$AH_REQUIRED $AH_HEAVY_INTEGRATION" ;;
    e2e)         AH_REQUIRED="$AH_REQUIRED $AH_HEAVY_E2E" ;;
    all)         AH_REQUIRED="$AH_REQUIRED $AH_HEAVY_INTEGRATION $AH_HEAVY_E2E" ;;
  esac
fi

# Under --strict the python suites must report their own skips; without -rs a
# skipped test leaves no trace in `pytest -q` output at all. Exported because the
# suite commands run in `bash -c` subshells.
AH_PYTEST_RS=""; [ "$AH_STRICT" = "1" ] && AH_PYTEST_RS="-rs"
export AH_PYTEST_RS

# AH_ARGS — extra arguments for the suite runner itself, how verify.sh forwards
# `verify.sh server -- tests/test_x.py`. The suites get them word-split by their shell,
# so a single argument cannot contain spaces; run.sh itself reads them: the
# scripts step takes them as test names, a targeted run skips schemathesis, a
# go/cargo/vitest step that ran no test with them is red (filtered), and a Go
# package (`./internal/x/...`) replaces the agent's `./...` in go test (R-1659).
AH_ARGS="${AH_ARGS:-}"
export AH_ARGS

# Python suites install into a venv (AH_VENV, default ~/.cache/ah-venv) so a dev's
# default `run.sh quick` never mutates the host's system site-packages (PEP 668) —
# no host-wide PIP_BREAK_SYSTEM_PACKAGES. ensure_venv (called at the top of
# layer_unit) creates + activates it; the activation reaches the run_step `bash -c`
# subshells via the exported PATH/VIRTUAL_ENV. Ephemeral boxes reuse it too (6.140).
# Under the home, not /tmp: systemd-tmpfiles clears /tmp after ten days, and a
# venv half gone there turned four suites red without a code change (2026-09-21).
# The path .devenv.sh sets. Without HOME (an `env -i` shell)
# the home comes from passwd, as for AH_PY_LOCK_FILE below.
AH_VENV="${AH_VENV:-${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}/.cache/ah-venv}"
# python3.14 where it is installed: the Dockerfiles' Python, which a box gets
# from bootstrap_linux.sh while its system python3 is older (R-1418). A venv of
# another version is rebuilt: a warm box keeps its venv across runs.
ensure_venv() {
  local py=python3 want have
  command -v python3.14 >/dev/null 2>&1 && py=python3.14
  if [ -x "$AH_VENV/bin/python" ]; then
    want=$("$py" -c 'import sys; print(sys.version_info[:2])' 2>/dev/null) || want=""
    have=$("$AH_VENV/bin/python" -c 'import sys; print(sys.version_info[:2])' 2>/dev/null) || have=""
    if [ -n "$want" ] && [ -n "$have" ] && [ "$have" != "$want" ]; then
      "$py" -m venv --clear "$AH_VENV" \
        || { echo "  (venv rebuild failed; python suites may hit PEP 668)" >&2; return 1; }
    fi
  fi
  [ -x "$AH_VENV/bin/python" ] || "$py" -m venv "$AH_VENV" \
    || { echo "  (venv creation failed; python suites may hit PEP 668)" >&2; return 1; }
  # shellcheck disable=SC1091
  . "$AH_VENV/bin/activate"
}

# pip_dev — install the component's requirements-dev.txt (run in its directory) at the
# versions of its lock, requirements.txt. requirements-dev.txt pulls the loose
# requirements.in, so without the lock pip takes the newest release and the tests run
# against versions production never sees (R-1024). The lock itself cannot be the
# constraint: pip rejects extras and hashes there, so the constraint is a plain
# name==version extract of it under AH_OUT_DIR.
pip_dev() {
  local c="$AH_OUT_DIR/constraints-${PWD##*/}.txt"
  mkdir -p "$AH_OUT_DIR" \
    && LC_ALL=C sed -nE 's/^([A-Za-z0-9._-]+)(\[[^]]*\])?==([^ ;\\]+).*/\1==\3/p' requirements.txt > "$c" \
    || { echo "  (${PWD##*/}: no constraints from requirements.txt)"; return 1; }
  # An empty extract would install unpinned again, the very drift this guards against.
  [ -s "$c" ] || { echo "  (${PWD##*/}: requirements.txt pins nothing)"; return 1; }
  python3 -m pip install -q -r requirements-dev.txt -c "$c"
}
export -f pip_dev  # the run_py_step `bash -c` subshells call it

# Auto-debug: e2e specs (wdio afterTest) drop screenshots here on failure, and the
# finalizer below runs the on-box collector when AH_CAPTURE=1. iter.sh pulls
# this dir back via -artifact-glob. No effect on plain dev/CI runs (AH_CAPTURE unset).
export AH_OUT_DIR="${AH_OUT_DIR:-$ROOT/.ah-out}"
# Absolute: the pytest steps cd into their component before writing their JUnit
# XML to $AH_OUT_DIR/junit/<step-id>.xml, which heavy.sh collects for the report.
case "$AH_OUT_DIR" in /*) ;; *) AH_OUT_DIR="$ROOT/$AH_OUT_DIR" ;; esac

PASS=0 FAIL=0 SKIP=0
# --only is honoured by the lint/unit layers only; integration/e2e always run
# their whole set. Without the distinction, `integration --strict --only server`
# would strict-fail steps nobody asked for — a false red.
ONLY_APPLIES=0
FAILED_STEPS=()
STRICT_FAILED=()
STEP_RESULTS=()   # "name|result|seconds" per step, for the run artifact
TEST_SKIPS=()     # tests pytest itself skipped (-rs), invisible in the summary before
# RERUNS stays 0 and is true at 0: run.sh repeats no step, and the one runner
# with retries, Playwright, retries only under CI, where failOnFlakyTests turns a
# test that passed on a retry red. A green run thus had no rerun to count.
RERUNS=0
SKIP_VERDICT=""   # set by _skip: "skip" or "strict-failed"
STEP_NAMES=()
STEP_IDS=" "   # every step id the dry pass met, for --exclude
STEP_PROBE=0   # 1 = --step/--exclude dry pass: collect names and ids, run nothing
STEP_EXACT=0   # 1 = --step equals one step's whole name: match only that one
hdr()  { printf '\n\033[1m### %s\033[0m\n' "$*"; }
pass() { echo   "  PASS  $*"; PASS=$((PASS+1)); }
fail() { echo   "  FAIL  $*"; FAIL=$((FAIL+1)); FAILED_STEPS+=("$1"); }

required() {  # required <id> -> 0 if the id is in the effective required set
  case " $AH_REQUIRED " in *" $1 "*) return 0 ;; esac
  return 1
}

# skip <id> <name> <reason> — a SKIP is a non-result. Under --strict it becomes a
# FAILURE when the step was either required or explicitly asked for via --only;
# a step filtered away BY --only (reason AH_ONLY) is never one of those.
# The wrapper honours --step (a step that CAN only skip on this box is still a
# valid --step target); run_step calls _skip directly, having filtered already.
skip() {
  excluded "$1" && return 0
  want_step "$2" || return 0
  [ "$STEP_PROBE" = "1" ] && return 0
  _skip "$@"
  record_step "$2" "$SKIP_VERDICT" 0
}
_skip() {
  local id="$1" name="$2" reason="$3"
  echo "  SKIP  $name ($reason)"; SKIP=$((SKIP+1)); SKIP_VERDICT="skip"
  [ "$AH_STRICT" = "1" ] || return 0
  # AH_ONLY and AH_ARGS are the caller narrowing the run on purpose, not a hole in it.
  case "$reason" in AH_ONLY|AH_ARGS) return 0 ;; esac
  # Counted as a SKIP *and* a FAIL on purpose: both are true, so the summary line
  # is informative, not additive. The artifact carries one verdict per step
  # instead ("strict-failed"), which is where a single value belongs.
  if { [ "$ONLY_APPLIES" = 1 ] && [ -n "$AH_ONLY" ]; } || required "$id"; then
    echo "  strict-failed: $name (SKIP)"
    STRICT_FAILED+=("$name"); FAIL=$((FAIL+1)); FAILED_STEPS+=("$name")
    SKIP_VERDICT="strict-failed"
  fi
}
record_step() { STEP_RESULTS+=("$1|$2|$3"); }

# gui_part_step <name> -> 0 if the step belongs to part gui (--part): the desktop
# GUI suites under the names layer_e2e runs them by, their guard row and the
# smoke test, which needs the same Tauri build and display and narrows a red
# down before them. Part rest is the negation, not a second list: every step, a
# future one too, lies in exactly one part — with two lists a new step could sit
# in neither and silently drop out of both runs heavy.sh drives in parallel.
gui_part_step() {
  case "$1" in "desktop-e2e smoke"|"desktop GUI E2E"|desktop_e2e_*) return 0 ;; esac
  return 1
}

# excluded <id> -> 0 if --exclude names the step: like a step outside --part, it
# is not this run's. Asked before want_step, so an id is valid whatever --part
# and --step narrow the run to, and the dry pass meets every id it passes. One
# loop splits AH_EXCLUDE for this check and the dry pass alike, so an id the
# dry pass accepted is the id this check finds.
excluded() {
  [ "$STEP_PROBE" = 1 ] && STEP_IDS="$STEP_IDS$1 "
  local x; for x in $AH_EXCLUDE; do [ "$x" = "$1" ] && return 0; done
  return 1
}

# want_step <name> -> 0 if this step should run at all. A step outside --part is
# not this run's: it neither runs nor shows up as a SKIP or in the artifact, and
# --step only searches the part. With --step it also records the name, so the
# dry pass can reject an unknown or ambiguous one BEFORE a single suite has run.
want_step() {
  case "$AH_PART" in
    gui)  gui_part_step "$1" || return 1 ;;
    rest) gui_part_step "$1" && return 1 ;;
  esac
  [ -n "$AH_STEP" ] || return 0
  if [ "$STEP_EXACT" = 1 ]; then [ "$1" = "$AH_STEP" ]; return; fi
  case "$1" in *"$AH_STEP"*) STEP_NAMES+=("$1"); return 0 ;; esac
  return 1
}

# run_step <id> <name> -- <command...> : run, classify by exit code. Exit 75
# (EX_TEMPFAIL) is the self-SKIP sentinel: a suite that can't run (no venv, no go,
# e2e_require unmet) exits 75 so it's reported SKIP, not PASS — a bare exit 0 would
# silently become a green PASS though nothing ran, and the summary line is the
# authoritative result ("SKIP heisst nicht verifiziert") (6.9).
run_step() { local id="$1" name="$2"; shift 2; [ "$1" = "--" ] && shift
  excluded "$id" && return 0
  want_step "$name" || return 0
  [ "$STEP_PROBE" = "1" ] && return 0
  hdr "$name"; local rc=0 t0=$SECONDS result=""
  ( "$@" ) || rc=$?
  case "$rc" in
    0)  pass "$name"; result="pass" ;;
    75) _skip "$id" "$name" "self-skipped"; result="$SKIP_VERDICT" ;;
    *)  fail "$name"; result="fail" ;;
  esac
  record_step "$name" "$result" "$((SECONDS - t0))"
}

# The two python steps that have collided for real when two checkouts ran at
# once: two server suites on one box took each other's tables and memory
# (2026-09-18, -21, -22), and two Schemathesis runs set off the OOM killer. They
# take a lock that all of this user's checkouts share, so a lane and the main
# checkout queue up instead; every other step stays parallel (Kevin, gate
# 2026-09-23). Which file, in this order: AH_PY_LOCK_FILE from the environment;
# the file shared across users (AH_PY_LOCK_SHARED, a directory the box's admin
# creates; DEVELOPMENT.md) once its directory exists — decided by the
# directory, not the file, because a file this user cannot see (directory not
# searchable, file not there yet) must not read as "no shared lock": from then
# on a run never falls back to a file of its own, that would split the lock
# again, and py_lock skips with the reason instead; otherwise a fixed
# path under $HOME, for a box without the runner setup (VMs, CI). Fixed, because
# XDG_RUNTIME_DIR is set in one shell and not in the next, and two runs must never
# lock two different files. Without HOME (an `env -i` shell) the home comes from
# passwd — the same directory, so still the same lock, and no `set -u` abort.
# AH_PY_LOCK=0 switches it off for a box that only ever runs one suite.
AH_PY_LOCK="${AH_PY_LOCK:-1}"
AH_PY_LOCK_WAIT="${AH_PY_LOCK_WAIT:-3600}"
AH_PY_LOCK_SHARED="${AH_PY_LOCK_SHARED:-/var/lib/adminhelper-dev/py.lock}"
if [ -z "${AH_PY_LOCK_FILE:-}" ]; then
  if [ -d "$(dirname "$AH_PY_LOCK_SHARED")" ]; then
    AH_PY_LOCK_FILE="$AH_PY_LOCK_SHARED"
  else
    AH_PY_LOCK_FILE="${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}/.cache/adminhelper-py.lock"
  fi
fi
py_step_locked() { case "$1" in server-pytest|schemathesis) [ "$AH_PY_LOCK" != 0 ] ;; *) return 1 ;; esac; }

# py_lock <name> — take the lock on fd 9 of the CALLING subshell, so it is held
# for exactly as long as the step's processes live. A busy lock is waited for and
# said so once, naming who holds it; giving up after AH_PY_LOCK_WAIT is a self-SKIP
# (75) — "not run", which --strict turns red, never a verdict on the code.
py_lock() {
  [ "$AH_PY_LOCK_FILE" = "$AH_PY_LOCK_SHARED" ] || mkdir -p "$(dirname "$AH_PY_LOCK_FILE")" 2>/dev/null
  if ! have flock; then
    echo "  (flock not installed — $1 runs WITHOUT the shared python lock)"
    return 0
  fi
  # Append, never truncate: the file names the holder, and a waiter reads it. A
  # file this user may not write still locks — flock works whatever the open mode —
  # only the holder line is left out; one it may not open at all is a SKIP, never
  # a quiet fall back to a lock of its own.
  local writable=1
  if ! { exec 9>>"$AH_PY_LOCK_FILE"; } 2>/dev/null; then
    writable=0
    if ! { exec 9<"$AH_PY_LOCK_FILE"; } 2>/dev/null; then
      echo "  cannot open the python lock $AH_PY_LOCK_FILE — $1 NOT run"
      if [ "$AH_PY_LOCK_FILE" = "$AH_PY_LOCK_SHARED" ]; then
        echo "  (have it created with sudo, open to every user of the box — DEVELOPMENT.md — or set AH_PY_LOCK=0)"
      else
        echo "  (make it readable for $(id -un), or set AH_PY_LOCK=0)"
      fi
      return 75
    fi
  fi
  if ! flock -n 9; then
    # Another user may have written the holder line: printable ASCII only, short.
    local holder; holder="$(head -c 200 "$AH_PY_LOCK_FILE" 2>/dev/null | LC_ALL=C tr -cd '[:print:]')"
    echo "  waiting for the shared python lock ($AH_PY_LOCK_FILE), up to ${AH_PY_LOCK_WAIT}s — held by: ${holder:-unknown}"
    flock -w "$AH_PY_LOCK_WAIT" 9 || {
      echo "  gave up after ${AH_PY_LOCK_WAIT}s waiting for the shared python lock — $1 NOT run"
      return 75
    }
  fi
  [ "$writable" = 0 ] || printf '%s pid %s in %s\n' "$1" "$$" "$PWD" > "$AH_PY_LOCK_FILE"
}

# run_py_step — run_step for the python suites, keeping the output so pytest's
# OWN skips can be judged. A test that skipped inside a passing suite is
# invisible in "N passed": test_migrations_smoke and test_stream_redis have been
# skipping for months while the summary read green.
run_py_step() { local id="$1" name="$2"; shift 2; [ "$1" = "--" ] && shift
  excluded "$id" && return 0
  want_step "$name" || return 0
  [ "$STEP_PROBE" = "1" ] && return 0
  mkdir -p "$AH_OUT_DIR" 2>/dev/null
  local log="$AH_OUT_DIR/step-$id.log"
  hdr "$name"; local rc=0 t0=$SECONDS result=""
  ( if py_step_locked "$id"; then py_lock "$name" || exit $?; fi
    "$@" ) 2>&1 | tee "$log"; rc=${PIPESTATUS[0]}
  case "$rc" in
    0)  pass "$name"; result="pass" ;;
    75) _skip "$id" "$name" "self-skipped"; result="$SKIP_VERDICT" ;;
    *)  fail "$name"; result="fail" ;;
  esac
  record_step "$name" "$result" "$((SECONDS - t0))"
  scan_test_skips "$id" "$log"
}

# Tests that MUST NOT skip once their precondition is met. Each guards a path
# nothing else covers, and a skip inside an otherwise passing suite is invisible:
# "N passed" quietly means "N minus this one". Each precondition mirrors what
# that test gates on, so a box that truly cannot run it stays honest while a box
# that can may not hide the hole. test_auth_token_lifecycle has no skipif today
# and therefore never skips; it is listed because the spec names it and because
# the entry costs nothing if one is ever added.
#   test_migrations_smoke     reads DATABASE_URL from the environment. The dev box
#     deliberately leaves it unset (.devenv.sh: a global DATABASE_URL would arm
#     this very test against the wrong database); CI's postgres service sets it.
#   test_auth_token_lifecycle runs in the server suite, which run.sh feeds from
#     DATABASE_URL or AH_TEST_DB, and which can also fall back to testcontainers.
#   test_stream_redis         needs a reachable Redis at the URL it reads
#     (AH_TEST_REDIS_URL, else the PR CI's localhost:6380).
#   test_db_token_store       needs a real Postgres in DATABASE_URL or AH_TEST_DB
#     (the suite's _postgres_url); the TOCTOU test needs true concurrency, so its
#     SQLite fallback is not a substitute.
#   test_alembic_builtin      pytest-alembic builds the chain in a throwaway database
#     of its own; without a Postgres in DATABASE_URL there is no server to create
#     it on.
#   test_check_engine_concurrency  same shape on the monitoring side: FOR UPDATE is
#     a no-op on SQLite, so the row lock it covers is only ever executed where
#     DATABASE_URL points at a Postgres. Skipping it there would leave the one
#     test of that lock silently unrun.
#   test_db_session_utc       the session's time zone is a Postgres setting (the
#     stack's runs with TZ=Europe/Berlin); a skip under a Postgres URL leaves the
#     zone the naive UTC columns depend on unchecked. Two tests carry the name:
#     monitoring's skips without a Postgres DATABASE_URL, the server's only without
#     any.
#   test_bell_catch_up, test_service_tables, test_module_tables  monitoring's row
#     lock and migration tests; each gates on DATABASE_URL.startswith("postgres").
#   test_findings_api, test_check_rules_api  skip when db_engine is no Postgres; that
#     fixture follows _postgres_url of the monitoring conftest (DATABASE_URL, else
#     AH_TEST_DB), so they mirror test_db_token_store below.
# The URL rules read the URL the pytest step gives its suite, not run.sh's own: a
# skip line does not say which suite it came from, so run_py_step hands its id on.
# The server step falls back to AH_TEST_DB (the dev box and the builder profile
# leave DATABASE_URL unset on purpose), and its copies of test_db_session_utc and
# test_alembic_builtin count there too. The schemathesis step sets DATABASE_URL per
# service itself; `-m schemathesis` deselects every test listed here.
# test_alembic_builtin, test_check_engine_concurrency and test_db_session_utc
# match on a URL that starts with postgres rather than on "is set": the first two
# and monitoring's test_db_session_utc gate on DATABASE_URL.startswith("postgres")
# (a SQLite URL makes FOR UPDATE a no-op), so a run with such a URL skips honestly
# — and calling that strict-failed would be a red with nothing behind it. A
# postgres elsewhere in the URL (sqlite:///…/postgres/x.db) is no Postgres.
# test_db_token_store mirrors _postgres_url of the ca-issuer conftest (test_findings_api
# and test_check_rules_api that of the monitoring conftest): the first of
# DATABASE_URL and AH_TEST_DB that starts with postgres; the step passes both on.
# The host and port test_stream_redis.py's REDIS_URL connects to, taken the way
# redis.from_url takes them: any scheme, credentials dropped, 6379 without a port.
redis_reachable() {
  local hp="${AH_TEST_REDIS_URL:-redis://localhost:6380/0}" host port
  hp="${hp#*://}"; hp="${hp%%/*}"; hp="${hp##*@}"
  host="${hp%:*}"; port="${hp##*:}"
  [ "$host" = "$hp" ] && port=6379
  (exec 3<>"/dev/tcp/$host/$port") >/dev/null 2>&1
}

test_skip_is_required() {  # test_skip_is_required <step id> <skip line> -> 0 if it must not skip
  local db="${DATABASE_URL:-}"
  # The same expression the server step exports to its suite (layer_unit).
  [ "$1" = server-pytest ] && db="${DATABASE_URL:-${AH_TEST_DB:-}}"
  case "$2" in
    *test_migrations_smoke*)     [ -n "$db" ] ;;
    *test_auth_token_lifecycle*) [ -n "${DATABASE_URL:-${AH_TEST_DB:-}}" ] || have_docker ;;
    *test_stream_redis*)         redis_reachable ;;
    *test_db_token_store*)       case "${DATABASE_URL:-}" in postgres*) return 0 ;; esac
                                 case "${AH_TEST_DB:-}" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    *test_check_engine_concurrency*) case "$db" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    *test_alembic_builtin*) case "$db" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    *test_db_session_utc*) case "$db" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    # Monitoring's other Postgres-only groups (row locks, pg_stat_activity, migrations).
    *test_bell_catch_up*|*test_service_tables*|*test_module_tables*)
                                 case "$db" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    *test_findings_api*|*test_check_rules_api*)
                                 case "${DATABASE_URL:-}" in postgres*) return 0 ;; esac
                                 case "${AH_TEST_DB:-}" in postgres*) return 0 ;; *) return 1 ;; esac ;;
    *) return 1 ;;
  esac
}

# scan_test_skips <step id> <logfile> — read pytest's `-rs` short summary. Only
# populated under --strict, where the suites are told to report their skips at all.
scan_test_skips() {
  local step="$1" log="$2" line name
  [ -f "$log" ] || return 0
  while IFS= read -r line; do
    # Strip pytest's own "SKIPPED [n] " prefix, count included.
    name="${line#SKIPPED }"; name="${name#\[*\] }"
    TEST_SKIPS+=("$name")
    [ "$AH_STRICT" = "1" ] || continue
    if test_skip_is_required "$step" "$line"; then
      echo "  strict-failed: $name (test-skip)"
      STRICT_FAILED+=("$name"); FAIL=$((FAIL+1)); FAILED_STEPS+=("$name")
    fi
  # -a because a single NUL byte anywhere in the log makes GNU grep treat the
  # file as binary and print NOTHING — the skips would vanish and the run would
  # report green, which is the exact failure this function exists to catch. The
  # pattern is anchored on pytest's short-summary format so a test that merely
  # PRINTS a line starting with SKIPPED cannot forge one. No 2>/dev/null: a grep
  # that fails must be visible.
  done < <(grep -aE '^SKIPPED \[[0-9]+\] ' "$log")
}

# py_step_possible -> 0 unless --step names something the shared venv is for.
# The names must stay in sync with the run_py_step calls in layer_unit below —
# except `vm.py pytest` and `scripts/dev pytest`, which are deliberately absent:
# they need nothing but pytest itself, and creating a venv for them would be a
# side effect nobody asked for (the steps dep-gate on `import pytest` instead).
py_step_possible() {
  [ -n "$AH_STEP" ] || return 0
  local n; for n in "monitoring pytest" "ca-issuer pytest" "server pytest" "schemathesis"; do
    case "$n" in *"$AH_STEP"*) return 0 ;; esac
  done
  return 1
}

# ── run artifact ──────────────────────────────────────────────────────────────
# Written by every run so a "green" can be checked against a tree instead of
# believed. No python3 here on purpose: run.sh must stay runnable on a box whose
# python is exactly what a step is about to install.
# Control characters (a tab in a pytest skip reason) are invalid inside a JSON
# string and would make the artifact unparseable for the very readers it exists
# for (verify.sh, the ledger's own Verify line). Replace them with a space.
json_str() {
  printf '"%s"' "$(printf '%s' "$1" \
    | LC_ALL=C tr '\000-\037' ' ' \
    | sed 's/\\/\\\\/g; s/"/\\"/g')"
}
json_list() {  # json_list <item…>
  local first=1 i
  printf '['
  for i in "$@"; do [ "$first" = 1 ] && first=0 || printf ', '; json_str "$i"; done
  printf ']'
}
# The evidence fields: the CLIENT's values first, the box's own git second
# (Kevin, 2026-09-25: the box needs no repository, iter.sh passes head and tree
# hash in from the client that synced the tree). The box's own hash is the wrong
# measuring point: it is computed at the END of the run, over a tree the sync
# shaped (the tracked apps/server/data/.gitkeep stays home) and the run changed.
# Synced from the main checkout, where .git arrives as a whole repository, it
# therefore never matched the client's, and heavy.sh discarded every artifact as
# one from another tree. From a worktree .git is a dead pointer, and the box's
# git answers nothing at all.
#
# iter.sh passes the values only on a run WITH sync; a run without one keeps the
# answer of its own git. run.sh cannot tell a box from a dev machine: wherever
# the two variables are set, they are stamped. A local run answers from its own
# git only while nothing sets them — task-close.sh, whose tree check needs this
# run's own measurement, unsets both before its Verify. A client value counts
# only as exactly 40 lowercase hex characters: anything else is no identity, and
# stamping it would be wrong evidence rather than missing evidence.
#
# The client's values describe the CLIENT's tree, which is not byte-for-byte the
# box's: the sync excludes what scripts/vm/rsync-exclude.txt lists, the hash
# excludes tasks/ and the output dirs. They stay truthful only as long as no
# exclude covers tracked source beyond that empty .gitkeep.
#
# The box's own answer must be hex as well: a git that exits 0 with nothing, or
# with anything else, on stdout leaves the field empty instead of filling it.
# The classes are spelled out because a range like 0-9a-f may follow the locale.
evidence_field() {  # evidence_field <client value> <command…>
  local c="$1" v; shift
  if [ "${#c}" -eq 40 ]; then
    case "$c" in *[!0123456789abcdef]*) ;; *) printf '%s' "$c"; return 0 ;; esac
  fi
  v="$("$@" 2>/dev/null)"
  case "$v" in
    *[!0123456789abcdef]*|"") ;;
    *) printf '%s' "$v" ;;
  esac
}
evidence_head()      { evidence_field "${AH_HEAD:-}" git rev-parse HEAD; }
evidence_tree_hash() { evidence_field "${AH_TREE_HASH:-}" bash "$ROOT/scripts/dev/tree-hash.sh"; }

write_artifact() {
  local f="$AH_OUT_DIR/last-$LAYER.json" e name result secs first=1
  mkdir -p "$AH_OUT_DIR" 2>/dev/null \
    || { echo "  artifact: cannot create $AH_OUT_DIR — not written" >&2; return 0; }
  # Drop the previous run's file first: if writing fails below, a stale artifact
  # left in place would be read as the evidence of THIS run. Missing evidence is
  # honest, outdated evidence is not.
  rm -f "$f"
  {
    printf '{\n'
    printf '  "layer": %s,\n'      "$(json_str "$LAYER")"
    printf '  "strict": %s,\n'     "$([ "$AH_STRICT" = 1 ] && echo true || echo false)"
    printf '  "only": %s,\n'       "$(json_str "$AH_ONLY")"
    printf '  "step": %s,\n'       "$(json_str "$AH_STEP")"
    printf '  "part": %s,\n'       "$(json_str "$AH_PART")"
    printf '  "exclude": %s,\n'    "$(json_str "$AH_EXCLUDE")"
    printf '  "required": %s,\n'   "$(json_str "$AH_REQUIRED")"
    printf '  "head": %s,\n'       "$(json_str "$(evidence_head)")"
    printf '  "tree_hash": %s,\n'  "$(json_str "$(evidence_tree_hash)")"
    printf '  "started": %s,\n'    "$(json_str "$STARTED")"
    printf '  "finished": %s,\n'   "$(json_str "$(date -u +%Y-%m-%dT%H:%M:%SZ)")"
    printf '  "passed": %s,\n'     "$PASS"
    printf '  "failed": %s,\n'     "$FAIL"
    printf '  "skipped": %s,\n'    "$SKIP"
    printf '  "reruns": %s,\n'     "$RERUNS"
    printf '  "steps": ['
    for e in ${STEP_RESULTS+"${STEP_RESULTS[@]}"}; do
      name="${e%%|*}"; result="${e#*|}"; secs="${result#*|}"; result="${result%%|*}"
      [ "$first" = 1 ] && { first=0; printf '\n'; } || printf ',\n'
      printf '    {"name": %s, "result": %s, "seconds": %s}' \
        "$(json_str "$name")" "$(json_str "$result")" "$secs"
    done
    [ "$first" = 1 ] || printf '\n  '
    printf '],\n'
    printf '  "test_skips": %s\n' "$(json_list ${TEST_SKIPS+"${TEST_SKIPS[@]}"})"
    printf '}\n'
  } > "$f" || { echo "  artifact: could not write $f" >&2; return 0; }
  echo "  artifact: $f"
}

have()        { command -v "$1" >/dev/null 2>&1; }
only() {  # only <key…> -> 0 if AH_ONLY is unset or names any of the given keys
  [ -n "${AH_ONLY:-}" ] || return 0
  local k; for k in "$@"; do case " $AH_ONLY " in *" $k "*) return 0 ;; esac; done
  return 1
}
have_docker() { have docker && docker info >/dev/null 2>&1; }
have_compose(){ docker compose version >/dev/null 2>&1; }
have_node()   { have node && have npm; }
have_display(){ have xvfb-run && have WebKitWebDriver && have tauri-driver; }
FRPC_SIDECAR="apps/desktop/src-tauri/binaries/frpc-x86_64-unknown-linux-gnu"

# npm ci wipes node_modules every run, defeating warm-box node_modules survival
# (the sync excludes it from the delete). Install only when node_modules was not
# installed from this very lockfile — deterministic when it matters, fast otherwise (5.26).
# A stamp with the lockfile's hash, not mtimes: a warm box kept the node_modules of
# another tree, newer than this lockfile, and svelte-check missed a module (R-1106).
# tmp + mv: a worktree's node_modules is a hard-linked copy of the main one
# (worktree-setup.sh); writing into the stamp's inode would change both.
npm_ci_if_stale() {
  local want; want=$(sha256sum package-lock.json) || return 1; want=${want%% *}
  [ -d node_modules ] && [ "$(cat node_modules/.ah-lock-sha256 2>/dev/null)" = "$want" ] && return 0
  npm ci --no-audit --no-fund || return 1
  printf '%s\n' "$want" > node_modules/.ah-lock-sha256.tmp && mv -f node_modules/.ah-lock-sha256.tmp node_modules/.ah-lock-sha256
}
export -f npm_ci_if_stale  # the run_step `bash -c` subshells need it in their env

# filtered <cargo|go|vitest|pytest> <cmd…> — a suite narrowed by AH_ARGS. A filter
# that matches nothing runs no test and still exits 0 (cargo: "0 passed; 291 filtered
# out", R-0546; pytest when it skips every chosen test, R-2276), so a typo in a
# Verify: line, or a file whose tests all skip here, proved nothing. With AH_ARGS the
# step is red unless its output shows a test that ran; without, it runs as is.
filtered() {
  local kind="$1" out rc=0; shift
  [ -n "${AH_ARGS:-}" ] || { "$@"; return; }
  # Under AH_OUT_DIR, which is this run's: the shared temp directory is not (R-1819).
  mkdir -p "$AH_OUT_DIR" && out="$(mktemp -p "$AH_OUT_DIR")" || return 1
  "$@" 2>&1 | tee "$out"; rc=${PIPESTATUS[0]}
  if [ "$rc" = 0 ] && ! tests_ran "$kind" "$out"; then
    echo "  the filter '$AH_ARGS' ran no test — a typo, a test that does not exist, or (pytest) every chosen test skipped"
    rc=1
  fi
  rm -f "$out"; return "$rc"
}
tests_ran() {  # tests_ran <kind> <log>: did the log see one test run?
  local clean; clean="$(sed 's/\x1b\[[0-9;]*m//g' "$2")"
  case "$1" in
    cargo)  grep -qE '^test result: .* [1-9][0-9]* (passed|failed)' <<<"$clean" ;;
    go)     grep -E '^ok[[:space:]]' <<<"$clean" | grep -qvF '[no tests to run]' ;;
    vitest) grep -qE '^[[:space:]]*Tests[[:space:]].*[1-9][0-9]* (passed|failed)' <<<"$clean" ;;
    # The summary line ("3 passed, 2 skipped in 0.41s"); a test name in the
    # output above it cannot pass for one.
    pytest) grep -E '^[= ]*([0-9]+ [a-z]+, )*[0-9]+ [a-z]+ in [0-9.]+s' <<<"$clean" \
              | grep -qE '(^|[ =])[1-9][0-9]* (passed|failed|errors?|xfailed|xpassed)([ ,]|$)' ;;
    *) return 1 ;;
  esac
}
export -f filtered tests_ran

require_real() {
  if [ "${AH_ALLOW_REAL:-0}" != "1" ]; then
    echo "REFUSED: layer '$LAYER' runs real docker/GUI suites. Set AH_ALLOW_REAL=1 to proceed"
    echo "         (the /test skill sets it automatically on the leased box)."
    exit 2
  fi
}

# ── lint ─────────────────────────────────────────────────────────────────────
layer_lint() {
  ONLY_APPLIES=1
  # ruff usually lives in a component venv, not on PATH — `have ruff` alone made
  # the whole Python lint gate SKIP while the summary still read "N passed",
  # which reads as "ok" and is exactly what CLAUDE.md warns SKIP does not mean.
  # Fall back to the venvs before giving up. ca-issuer is linted too: CLAUDE.md
  # names all THREE Python components, the step only ever covered two.
  local ruff_bin=""
  if have ruff; then ruff_bin="ruff"
  else
    local c
    for c in apps/server apps/monitoring apps/ca-issuer; do
      if [ -x "$c/.venv/bin/ruff" ]; then ruff_bin="$ROOT/$c/.venv/bin/ruff"; break; fi
    done
  fi
  if ! only server monitoring ca-issuer; then
    skip ruff "ruff check" "AH_ONLY"; skip ruff "ruff format check" "AH_ONLY"
  elif [ -n "$ruff_bin" ]; then
    run_step ruff "ruff check"        -- "$ruff_bin" check apps/server apps/monitoring apps/ca-issuer apps/pycommon
    run_step ruff "ruff format check" -- "$ruff_bin" format --check apps/server apps/monitoring apps/ca-issuer apps/pycommon
  else
    skip ruff "ruff check" "ruff not installed (not on PATH, no component venv)"
    skip ruff "ruff format check" "ruff not installed (not on PATH, no component venv)"
  fi

  # Its own step rather than one more path on the one above: the `scripts`
  # key has to be able to lint its own Python without dragging apps/ along, and
  # `--only server` has no business linting the harness. All of scripts/, not
  # just scripts/vm: the Python beside it (roadmap.py, doc-smoke.py, e2e_api.py
  # and their tests) hung on no gate at all. The id
  # stays `ruff-vm` — it is named in every AH_REQUIRED, the host's .devenv.sh too.
  # Two skips for two runs, like the block above: a box without ruff must offer
  # the same step NAMES as one with it, or `--step` and the candidate count
  # would depend on what happens to be installed.
  if ! only scripts; then
    skip ruff-vm "ruff check (scripts)" "AH_ONLY"
    skip ruff-vm "ruff format check (scripts)" "AH_ONLY"
  elif [ -n "$ruff_bin" ]; then
    run_step ruff-vm "ruff check (scripts)"        -- "$ruff_bin" check scripts
    run_step ruff-vm "ruff format check (scripts)" -- "$ruff_bin" format --check scripts
  else
    skip ruff-vm "ruff check (scripts)" "ruff not installed (not on PATH, no component venv)"
    skip ruff-vm "ruff format check (scripts)" "ruff not installed (not on PATH, no component venv)"
  fi

  if ! only agent; then skip gofmt "gofmt (agent)" "AH_ONLY"
  elif have gofmt; then
    run_step gofmt "gofmt (agent)" -- bash -c 'u=$(cd apps/agent && gofmt -l .) || exit 1; [ -z "$u" ] || { echo "unformatted:"; echo "$u"; exit 1; }'
  else skip gofmt "gofmt (agent)" "go not installed"; fi

  if ! only scripts; then skip shellcheck "shellcheck (ops scripts)" "AH_ONLY"
  elif have shellcheck; then
    # The same paths as the CI job ops-scripts; the frps supervisor runs under the busybox sh
    # of its image and the opnsense scripts under FreeBSD's /bin/sh, so they are checked as
    # POSIX sh there too.
    run_step shellcheck "shellcheck (ops scripts)" -- bash -c 'shellcheck --severity=warning scripts/*.sh scripts/tests/*.sh scripts/dev/*.sh scripts/dev/hooks/*.sh scripts/release/*.sh scripts/vm/*.sh .github/scripts/*.sh apps/*/docker-entrypoint.sh && shellcheck --severity=warning -s sh apps/frps/frps-supervisor.sh apps/frps/frps-supervisor/*.sh scripts/vm/opnsense/*.sh'
  else skip shellcheck "shellcheck (ops scripts)" "shellcheck not installed"; fi
}

# The hermetic shell tests as ONE step. They need nothing but bash and coreutils,
# run in seconds, and cover the ops scripts nothing else touches. As a block
# rather than a dozen steps because a dozen entries would drown the summary; a
# red one does not stop the block, it names every red test at the end — the
# weekly run of 2026-09-25 stopped at the first one and 19 of 31 never ran.
# Overridable so the aggregation logic itself can be tested with fixture scripts
# (run_flags_test.sh) — that logic was wrong once already, and hand-checking it is
# exactly what this stage abolishes. An empty list would make the block trivially
# green, so it is refused.
# ${VAR-…}, not ${VAR:-…}: unset means "use the default", but an explicitly empty
# list is a mistake worth reporting, not a silent full run.
AH_SCRIPT_TESTS_DEFAULT="install_test update_test init-secrets_test uninstall_test
restore_guard_test gateway_mtls_test agent_install_test agent_install_bsd_test agent_install_ps1_test windows_update_set_test release_sign_test third_party_inventory_test pg_restore_test agent_package_license_test diagnostics_test
session_status_test run_flags_test verify_test log_digest_test harness_consistency_test iter_flags_test guard_test ledger_test review_scripts_test review_snap_test overlap_test queue_wait_test merge_watch_test start_session_test task_close_test gitignore_test
desktop_e2e_skip_test check_versions_test image_pins_test toolchain_lockstep_test heavy_test box_scripts_guard_test pipe_guard_test
openapi_breaking_test doc_smoke_test sync_check_test lib_vm_test lib_e2e_stack_test stack_pytest_test vm_wrappers_test
multibox_test worktree_setup_test pg_url_test schemathesis_determinism_test nightly_test dev_vm_helpers_test
build_pkg_tool_test .github/scripts/retry_test .github/scripts/apt_archives_verify_test .github/scripts/tauri_cli_pins_test
.github/scripts/cache_settings_test"
AH_SCRIPT_TESTS="${AH_SCRIPT_TESTS-$AH_SCRIPT_TESTS_DEFAULT}"
# Where the block looks for them. Overridable so a test can keep its fixtures in
# a temp dir instead of littering the checkout — an untracked leftover there would
# shift every later tree_hash, which is the evidence this stage is built on.
AH_SCRIPT_TESTS_DIR="${AH_SCRIPT_TESTS_DIR:-$ROOT/scripts/tests}"
# An entry with a slash is a path from the checkout root (the tests under
# .github/scripts/, R-1352); overridable for the same reason as the directory.
AH_SCRIPT_TESTS_ROOT="${AH_SCRIPT_TESTS_ROOT:-$ROOT}"
# A test that waits for input it never gets (R-2433: a prompt on the terminal of
# tmux) would hold the whole run; one test needs minutes, the limit is generous.
AH_SCRIPT_TEST_TIMEOUT="${AH_SCRIPT_TEST_TIMEOUT:-1200}"
scripts_block() {
  local t rc skipped=0 ran=0 nfail=0 failed=""
  # Two of the block's tests start run.sh themselves. They pin --step or a layer
  # that never reaches this block, but a future one might not — and the whole
  # list per level is a fork bomb, not a test run.
  [ -z "${AH_IN_SCRIPTS_BLOCK:-}" ] || { echo "  refusing to nest the scripts block"; return 1; }
  export AH_IN_SCRIPTS_BLOCK=1
  for t in $AH_SCRIPT_TESTS; do
    ran=$((ran + 1))
    printf '  ── %s\n' "$t"
    case "$t" in
      */*) rc=0; timeout "$AH_SCRIPT_TEST_TIMEOUT" bash "$AH_SCRIPT_TESTS_ROOT/$t.sh" || rc=$? ;;
      *)   rc=0; timeout "$AH_SCRIPT_TEST_TIMEOUT" bash "$AH_SCRIPT_TESTS_DIR/$t.sh" || rc=$? ;;
    esac
    case "$rc" in
      0)  ;;
      75) skipped=$((skipped + 1)); echo "     $t: SKIP (75)" ;;
      124) echo "     $t: FAILED (timed out after ${AH_SCRIPT_TEST_TIMEOUT}s)"; nfail=$((nfail + 1)); failed="$failed $t" ;;
      *)  echo "     $t: FAILED (rc=$rc)"; nfail=$((nfail + 1)); failed="$failed $t" ;;
    esac
  done
  # One block, one result for the whole list: if even one could not run, PASS
  # would bury it. Returning 75 hands the verdict to _skip, which owns the strict
  # policy for every other step too — so the block gets the same `strict-failed`
  # wording, obeys AH_REQUIRED like everything else, and every skip stays visible
  # instead of the run stopping at the first one.
  # Counted, not pattern-matched: any whitespace-only value would slip past a
  # string check and report a green block for zero tests.
  [ "$ran" -gt 0 ] || { echo "  AH_SCRIPT_TESTS is empty — nothing to verify"; return 1; }
  # A failure outranks a skip: the block is red, whatever else could not run.
  if [ "$nfail" -gt 0 ]; then
    echo "  $nfail of $ran failed:$failed"
    return 1
  fi
  if [ "$skipped" -gt 0 ]; then
    echo "  $skipped of the block's tests could not run — block is not verified"
    return 75
  fi
  return 0
}

# ── unit ─────────────────────────────────────────────────────────────────────
layer_unit() {
  ONLY_APPLIES=1
  # All python suites share one venv so pip never mutates system site-packages (6.140).
  # Skip the setup entirely when --step cannot reach a python step: creating a venv
  # for `--step shellcheck` is a side effect nobody asked for.
  if [ "$STEP_PROBE" != "1" ] && only server monitoring ca-issuer && py_step_possible; then
    ensure_venv || true
  fi
  # Monitoring pytest — bulk is pure logic; the migrations-smoke self-skips w/o DATABASE_URL.
  if ! only monitoring; then skip monitoring-pytest "monitoring pytest" "AH_ONLY"
  elif have python3; then
    run_py_step monitoring-pytest "monitoring pytest" -- bash -c 'cd apps/monitoring && pip_dev && filtered pytest python3 -m pytest -q -m "not schemathesis" --junitxml="$AH_OUT_DIR/junit/monitoring-pytest.xml" $AH_PYTEST_RS $AH_ARGS'
  else skip monitoring-pytest "monitoring pytest" "python3 not installed"; fi

  # ca-issuer pytest — PKI logic plus the token-store tests against the test database; the
  # CI job ca-issuer runs the same suite. Only the pins of requirements.txt: a bare install
  # would test other versions than the image ships.
  if ! only ca-issuer; then skip ca-issuer-pytest "ca-issuer pytest" "AH_ONLY"
  elif have python3 && [ -d apps/ca-issuer/tests ]; then
    run_py_step ca-issuer-pytest "ca-issuer pytest" -- bash -c 'cd apps/ca-issuer && pip_dev && filtered pytest python3 -m pytest -q -m "not schemathesis" --junitxml="$AH_OUT_DIR/junit/ca-issuer-pytest.xml" $AH_PYTEST_RS $AH_ARGS'
  else skip ca-issuer-pytest "ca-issuer pytest" "python3 missing or no tests"; fi

  # Server pytest — needs a Postgres: testcontainers (docker) or an injected
  # DATABASE_URL. AH_TEST_DB (from .devenv.sh) IS that injection on the dev box;
  # without the fallback the step skipped there silently, every single run.
  if ! only server; then skip server-pytest "server pytest" "AH_ONLY"
  elif have python3 && { [ -n "${DATABASE_URL:-${AH_TEST_DB:-}}" ] || have_docker; }; then
    run_py_step server-pytest "server pytest" -- bash -c 'cd apps/server && export DATABASE_URL="${DATABASE_URL:-${AH_TEST_DB:-}}" && pip_dev && filtered pytest python3 -m pytest -q -m "not schemathesis" --junitxml="$AH_OUT_DIR/junit/server-pytest.xml" $AH_PYTEST_RS $AH_ARGS'
  else skip server-pytest "server pytest" "needs docker (testcontainers) or DATABASE_URL"; fi

  # Schemathesis — each service's API fuzzed against its OWN OpenAPI schema. A step
  # of its own rather than part of the pytest ones: its own SKIP/FAIL verdict, its
  # own budget, and the three pytest steps deselect the marker — without that the
  # fuzz suite runs twice per layer, once at each step's example count.
  # Its budget (AH_SCHEMATHESIS_EXAMPLES: 0 here and in the PR CI = only the explicit
  # phase, the same cases for the same tree; 100 on the weekly box = every phase), and
  # under --strict it is mandatory like every other suite.
  # Only the services --only asked for: the three suites land one task at a time, and
  # a run for one service must not fail over another's file that does not exist yet.
  # pytest's exit 5 ("no tests collected") is turned into 75 = self-SKIP, never into a
  # pass: a service whose marker file is missing has NOT been verified, and --strict
  # has to say exactly that.
  # Each service's requirements-dev.txt (schemathesis included) is installed right
  # before its suite, so the step no longer lives off the pytest steps having filled
  # the shared venv: part rest of the nightly run excludes server-pytest (R-1338).
  # Hence no `import schemathesis` gate in front: on a fresh venv it would skip the
  # step before it could install anything. A failed install is a FAIL.
  local sth=()
  only server     && sth+=("apps/server")
  only monitoring && sth+=("apps/monitoring")
  only ca-issuer  && sth+=("apps/ca-issuer")
  if [ ${#sth[@]} -eq 0 ]; then skip schemathesis "schemathesis" "AH_ONLY"
  # A targeted run (verify.sh … -- <test>) is a task's quick Verify: the fuzz suite
  # added ~5 min to every one of them, and the PR CI runs it in full (R-0380).
  elif [ -n "$AH_ARGS" ]; then skip schemathesis "schemathesis" "AH_ARGS"
  elif have python3; then
    run_py_step schemathesis "schemathesis" -- bash -c '
      export AH_SCHEMATHESIS_EXAMPLES="${AH_SCHEMATHESIS_EXAMPLES:-0}"
      rc=0
      for d in "$@"; do
        (
          cd "$d" || exit 2
          # Only the server suite gets a Postgres. For the others DATABASE_URL is
          # actively REMOVED, not merely left unset: a caller that exports it — the
          # CI job does, because the server needs it — would otherwise point
          # the monitoring app at that Postgres. Its fuzz suite brings its own SQLite
          # engine, and the value would silently change what the app connects to.
          if [ "$d" = apps/server ]; then
            export DATABASE_URL="${DATABASE_URL:-${AH_TEST_DB:-}}"
          else
            unset DATABASE_URL
          fi
          # Exit 1, whatever pip returned: its code must not pass for pytest 5.
          pip_dev \
            || { echo "  ($d: pip install -r requirements-dev.txt failed)"; exit 1; }
          # No $AH_ARGS: this step selects by marker, and a targeted run never gets
          # here (the elif above skips it), so there is nothing to forward.
          # One XML per service: the loop runs pytest three times, and a single
          # file would keep only the cases of the last service.
          python3 -m pytest -q -m schemathesis \
            --junitxml="$AH_OUT_DIR/junit/schemathesis-${d#apps/}.xml" $AH_PYTEST_RS
        ); c=$?
        # Captured first: inside the case, $? would already be the status of case.
        case "$c" in
          0) ;;
          5) echo "  ($d: no schemathesis tests collected)"; [ "$rc" = 0 ] && rc=75 ;;
          *) rc=$c ;;
        esac
      done
      exit "$rc"
    ' _ "${sth[@]}"
  else skip schemathesis "schemathesis" "python3 not installed"; fi

  # Go agent — fmt + vet + test + cross-compile (matches CI).
  # -race mirrors ci.yml's agent job: the agent is concurrent (monitor, frpc,
  # config) and a data race is the bug class no review sees. The detector needs
  # cgo and therefore a C compiler; a box without one — or one with CGO_ENABLED=0
  # in the environment, where `go test -race` fails hard — runs the suite
  # unchanged and SAYS so. The log line is what tells a green run apart from a
  # green run that checked less.
  AH_RACE=""
  if have gcc && [ "$(go env CGO_ENABLED 2>/dev/null)" = 1 ]; then AH_RACE="-race"; fi
  export AH_RACE
  if ! only agent; then skip go-agent "go agent (vet+test+cross)" "AH_ONLY"
  elif have go; then
    run_step go-agent "go agent (vet+test+cross)" -- bash -c '
      cd apps/agent &&
      go vet ./... &&
      { [ -n "$AH_RACE" ] && echo "race: on (-race)" || echo "race: off (no gcc or CGO_ENABLED=0)"; } &&
      pkgs=./... &&
      case " $AH_ARGS " in *" ./"*) pkgs="" ;; esac &&
      filtered go go test $AH_RACE -cover $pkgs $AH_ARGS &&
      GOOS=linux   GOARCH=amd64 go build -o /dev/null ./cmd/adminhelper-agent &&
      GOOS=windows GOARCH=amd64 go build -o /dev/null ./cmd/adminhelper-agent'
  else skip go-agent "go agent (vet+test+cross)" "go not installed"; fi

  # Rust/Tauri backend — needs tauri system libs + the frpc sidecar (externalBin).
  if ! only desktop desktop-rs; then skip desktop-cargo "cargo test (desktop)" "AH_ONLY"
  elif have cargo && [ -f "$FRPC_SIDECAR" ]; then
    run_step desktop-cargo "cargo test (desktop)" -- bash -c 'cd apps/desktop/src-tauri && cargo fmt --check && cargo clippy --locked --all-targets -- -D warnings && filtered cargo cargo test --locked $AH_ARGS'
  else skip desktop-cargo "cargo test (desktop)" "cargo or frpc sidecar ($FRPC_SIDECAR) missing"; fi

  # Desktop UI (Svelte) — check + lint + vitest.
  if ! only desktop desktop-ui; then skip desktop-ui-vitest "desktop-ui vitest" "AH_ONLY"
  elif have_node; then
    run_step desktop-ui-vitest "desktop-ui vitest" -- bash -c 'cd apps/desktop/ui && npm_ci_if_stale && npm run check && npm run lint && filtered vitest npm run test ${AH_ARGS:+-- $AH_ARGS}'
  else skip desktop-ui-vitest "desktop-ui vitest" "node/npm not installed"; fi

  # Desktop E2E specs — lint only. The suite itself needs a display + Docker (heavy
  # tier), but linting the ~600 lines of wdio JS is cheap and catches spec bugs
  # before a costly build (2.89).
  if ! only desktop desktop-e2e; then skip desktop-e2e-lint "desktop-e2e lint" "AH_ONLY"
  elif have_node; then
    run_step desktop-e2e-lint "desktop-e2e lint" -- bash -c 'cd apps/desktop/e2e && npm_ci_if_stale && npm run lint'
  else skip desktop-e2e-lint "desktop-e2e lint" "node/npm not installed"; fi

  # Ops/harness shell tests — hermetic, no docker, no display (see scripts_block).
  # `verify.sh scripts -- <test…>` names tests of the list, and only those run: a
  # build session runs the one of its task in the foreground, in minutes instead
  # of the whole list (R-0263). A name that is not on the list is an error, so a
  # typo never looks like a narrowed green run.
  if [ -n "$AH_ARGS" ] && only scripts && [ -n "$AH_ONLY" ]; then
    set -f  # names, not globs: `-- '*'` must not expand against the checkout
    # shellcheck disable=SC2086  # the list is words, on several lines
    for st in $AH_ARGS; do
      case " $(printf '%s ' $AH_SCRIPT_TESTS)" in
        *" $st "*) ;;
        *) echo "the 'scripts' step takes names of its tests after --; not on the list: $st"; exit 2 ;;
      esac
    done
    set +f
    # AH_ARGS is exported: the tests call run.sh themselves and would get the names.
    AH_SCRIPT_TESTS="$AH_ARGS"; AH_ARGS=""
  fi
  if ! only scripts; then skip scripts "scripts (hermetic)" "AH_ONLY"
  else
    # Say so when the list was narrowed, for the reason the required set is
    # printed under --strict: a shrunken run must not look like a full one.
    [ "$AH_SCRIPT_TESTS" = "$AH_SCRIPT_TESTS_DEFAULT" ] \
      || echo "  (scripts block: $(printf '%s\n' $AH_SCRIPT_TESTS | grep -c .) tests, not the default list)"
    run_step scripts "scripts (hermetic)" -- scripts_block
  fi

  # vm.py against recorded Proxmox answers — hermetic, no network, no VM. It
  # rides the `scripts` key because that is what owns the ops harness, but it is
  # its own step: the shell block and this one fail for entirely different
  # reasons, and one summary line each says which.
  if ! only scripts; then skip vm-pytest "vm.py pytest" "AH_ONLY"
  elif have python3 && python3 -c 'import pytest' 2>/dev/null; then
    run_py_step vm-pytest "vm.py pytest" -- bash -c \
      'python3 -m pytest scripts/vm/tests -q $AH_PYTEST_RS'
  else
    # A missing pytest is a box that cannot run this, not a red suite: SKIP, so
    # --strict calls it unverified instead of reporting infrastructure as a
    # test failure.
    skip vm-pytest "vm.py pytest" "python3 or pytest not installed"
  fi

  # The Python under scripts/dev (roadmap.py) — stdlib only, hermetic, on
  # fixtures, never the private roadmap. Its own step for vm.py's reason.
  if ! only scripts; then skip dev-pytest "scripts/dev pytest" "AH_ONLY"
  elif have python3 && python3 -c 'import pytest' 2>/dev/null; then
    run_py_step dev-pytest "scripts/dev pytest" -- bash -c \
      'python3 -m pytest scripts/dev/tests -q $AH_PYTEST_RS'
  else
    skip dev-pytest "scripts/dev pytest" "python3 or pytest not installed"
  fi

  # Web frontend — check + lint + vitest unit.
  if ! only web; then skip web-vitest "web vitest" "AH_ONLY"
  elif have_node; then
    run_step web-vitest "web vitest" -- bash -c 'cd apps/web && npm_ci_if_stale && npm run check && npm run lint && filtered vitest npm run test:unit ${AH_ARGS:+-- $AH_ARGS}'
  else skip web-vitest "web vitest" "node/npm not installed"; fi
}

# ── integration (docker) ──────────────────────────────────────────────────────
layer_integration() {
  ONLY_APPLIES=0
  require_real
  if ! have_docker || ! have_compose; then
    skip integration "integration suite" "docker + compose v2 required"; return
  fi
  run_step integration-stack "integration_stack (mTLS gateway)" -- bash scripts/tests/integration_stack_test.sh
  run_step backup-restore "backup_restore (crown-jewel DR)"  -- bash scripts/tests/backup_restore_test.sh
  run_step sse-push "sse_push_e2e (Redis fan-out)"     -- bash scripts/tests/sse_push_e2e.sh
  run_step agent-monitoring "agent_monitoring (push pipeline)" -- bash scripts/tests/agent_monitoring_test.sh
  run_step repo-build "repo_build (apt/rpm + sign)"      -- bash scripts/tests/repo_build_test.sh
  # Without PKG_TOOL_PREFIX the test builds pkg in a container first (a few minutes).
  run_step pkg-repo-build "pkg_repo_build (FreeBSD pkg + sign)" -- bash scripts/tests/pkg_repo_build_test.sh
  # The only step that starts from a PUBLISHED release rather than from scratch:
  # both services migrate on startup, so a migration that only works on an empty
  # database is invisible to every other suite here. Needs the network (ghcr +
  # the GitHub API) and self-skips with 75 without it.
  run_step upgrade-path "upgrade_path (last release -> HEAD)" -- bash scripts/tests/upgrade_path_test.sh
  # The tests that skip wherever their Postgres or Redis is missing, run
  # against the stack's own — here a skip is a failure (see stack_pytest.sh).
  # They need the venv the unit layer creates: an integration run on its own
  # would otherwise meet a python without the components' deps. Not for a
  # --step that cannot reach this one, by layer_unit's rule. A venv that cannot
  # be created says so and leaves the step to fail at its pip install.
  local stack_name="stack_pytest (Postgres/Redis tests)"
  if [ "$STEP_PROBE" != 1 ] && { [ -z "$AH_STEP" ] || [[ "$stack_name" == *"$AH_STEP"* ]]; }; then
    ensure_venv
  fi
  run_step stack-pytest "$stack_name" -- bash scripts/tests/stack_pytest.sh
  # The web panel without mocks: Playwright's `live` project logs in as the seed
  # admin and writes for real. Here and not in e2e: it needs the stack, not a
  # display, and the PR CI keeps the mocked chromium project (see web_live.sh).
  run_step web-live "web_live (Playwright against the stack)" -- bash scripts/tests/web_live.sh
  # update_test/agent_install_test/diagnostics_test used to run here too. They are
  # hermetic, so they belong in the unit layer's scripts block — running them in
  # both meant the heavy layer paid for them twice and the unit layer looked
  # thinner than it was.
}

# ── e2e (docker + display) ─────────────────────────────────────────────────────
layer_e2e() {
  ONLY_APPLIES=0
  require_real
  if have_node; then
    run_step web-playwright "web Playwright E2E" -- bash -c 'cd apps/web && npm_ci_if_stale && npx playwright install --with-deps chromium && npx playwright test'
  else skip web-playwright "web Playwright E2E" "node not installed"; fi

  # Smoke first (cheapest, no backend): tauri-driver->WebKitWebDriver->window+mount.
  # Needs only a display; `npm test` matches the *.e2e.js glob (smoke), not the
  # *.live.js wrappers. Fastest fault localization when all live specs go red (6.141).
  # ui/ is brought up to its lockfile first: `npm test` builds the app (wdio
  # onPrepare -> tauri build -> `npm --prefix ui run build`), and the step that
  # installed ui/ before, desktop-ui vitest, is not in this layer and under --part
  # gui not on this box — the build would take the template's node_modules.
  if have_node && have_display; then
    run_step desktop-e2e-smoke "desktop-e2e smoke" -- bash -c '(cd apps/desktop/ui && npm_ci_if_stale) && cd apps/desktop/e2e && npm_ci_if_stale && npm test'
  else skip desktop-e2e-smoke "desktop-e2e smoke" "node + display required"; fi

  if ! have_docker || ! have_display; then
    skip desktop-e2e-gui "desktop GUI E2E" "docker + xvfb + WebKitWebDriver + tauri-driver required"; return
  fi
  # Globbed, not listed: desktop_e2e_skip_test.sh derives the same set from the
  # directory, and a hand-kept copy here would let an eighth suite be asserted
  # by that test while never actually running in the heavy tier.
  local f s
  for f in "$ROOT"/scripts/tests/desktop_e2e_*.sh; do
    s="$(basename "$f" .sh)"
    [ "$s" = "desktop_e2e_skip_test" ] && continue
    run_step "$s" "$s" -- bash "scripts/tests/$s.sh"
  done
}

# Validate AH_ONLY tokens HARD before anything runs: an unknown key (typo, comma
# separator) would otherwise SKIP every step and still exit 0 — a false green in
# the autonomous chain ("SKIP heißt nicht verifiziert", CLAUDE.md).
# INVARIANT: no key here may ever equal a layer name (lint unit quick integration
# e2e all). --only eats every following non-flag word, so a key named `e2e` would
# make `run.sh --only web e2e` swallow the layer instead of rejecting it.
AH_KEYS="server monitoring ca-issuer agent desktop desktop-rs desktop-ui desktop-e2e web scripts"
if [ -n "${AH_ONLY:-}" ]; then
  # Charset first: the key loop tokenizes on IFS (tab/newline too), but only()
  # matches spaces only — a tab-separated list would pass the key check and then
  # skip everything (false green). Space is the ONLY allowed separator.
  case "$AH_ONLY" in *[!a-z0-9\ -]*)
    echo "invalid AH_ONLY (lowercase keys, SPACE-separated): '$AH_ONLY'"; exit 2 ;;
  esac
  for k in $AH_ONLY; do
    case " $AH_KEYS " in *" $k "*) ;; *)
      echo "unknown AH_ONLY key: '$k' — known (space-separated): $AH_KEYS"; exit 2 ;;
    esac
  done
fi

STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "AdminHelper test aggregator — layer=$LAYER  root=$ROOT"
echo "docker=$(have_docker && echo yes || echo no) node=$(have_node && echo yes || echo no) go=$(have go && echo yes || echo no) cargo=$(have cargo && echo yes || echo no) display=$(have_display && echo yes || echo no)"

run_layer() {
  case "$LAYER" in
    lint)        layer_lint ;;
    unit)        layer_unit ;;
    quick)       layer_lint; layer_unit ;;
    integration) layer_integration ;;
    e2e)         layer_e2e ;;
    all)         require_real; layer_lint; layer_unit; layer_integration; layer_e2e ;;
    *) echo "unknown layer: $LAYER (use lint|unit|quick|integration|e2e|all)"; exit 2 ;;
  esac
}

# --step and --exclude: a dry pass first, so a typo or an ambiguous substring is
# rejected BEFORE a suite has run — otherwise "--step test" would quietly run five
# of them, and a mistyped --exclude would run the very step it meant to leave out.
if [ -n "$AH_STEP" ] || [ -n "$AH_EXCLUDE" ]; then
  STEP_PROBE=1; run_layer; STEP_PROBE=0
  for _ex in $AH_EXCLUDE; do
    case "$STEP_IDS" in *" $_ex "*) ;; *)
      echo "unknown step id: '$_ex' (--exclude; no step of layer '$LAYER' carries it — note that"
      echo "  steps behind an unmet precondition, e.g. a missing docker, are not reached)"
      exit 2 ;;
    esac
  done
  if [ -n "$AH_STEP" ]; then
    case "${#STEP_NAMES[@]}" in
      0) echo "unknown step: '$AH_STEP' (no step of layer '$LAYER'${AH_PART:+, part '$AH_PART',} matches — note that"
         echo "  steps behind an unmet precondition, e.g. a missing docker, are not reached)"
         [ -n "$AH_EXCLUDE" ] && echo "  (--exclude takes out: $AH_EXCLUDE)"
         exit 2 ;;
      1) ;;
      *) # A name that is a prefix of another (desktop_e2e_connect, ..._tunnel) is
         # still addressable: the one step whose whole name it is wins.
         exact=0; for n in "${STEP_NAMES[@]}"; do [ "$n" = "$AH_STEP" ] && exact=$((exact + 1)); done
         if [ "$exact" = 1 ]; then
           STEP_EXACT=1
         else
           echo "ambiguous step: '$AH_STEP' matches ${#STEP_NAMES[@]} steps:"
           printf '  %s\n' "${STEP_NAMES[@]}"; exit 2
         fi ;;
    esac
  fi
  PASS=0 FAIL=0 SKIP=0; FAILED_STEPS=(); STRICT_FAILED=()
fi

# The JUnit directory holds this run's XMLs and nothing older. iter.sh pulls the
# box's whole .ah-out back without deleting, so a file a step left there last
# week would be counted as today's — the rule write_artifact follows for its JSON.
rm -rf "$AH_OUT_DIR/junit"
run_layer

# On failure, collect on-box debug artifacts (container/agent logs, framebuffer
# screenshot) so an iter.sh run leaves them locally without a re-run. Opt-in.
if [ "$FAIL" -gt 0 ] && [ "${AH_CAPTURE:-0}" = 1 ]; then
  bash "$ROOT/scripts/tests/box_debug.sh" 2>/dev/null || true
  echo "  auto-debug captured -> $AH_OUT_DIR"
fi

echo ""
echo "──────────────────────────────────────────────"
# The same lie one level up: no step failed, so a run in which NOTHING executed
# would report green. Under --strict that is a failure — an empty run verifies
# nothing, whatever narrowed it (a typo in --only, an over-trimmed AH_REQUIRED,
# a box without the toolchain, a --part with no step in this layer).
if [ "$AH_STRICT" = "1" ] && [ "$PASS" -eq 0 ] && [ "$FAIL" -eq 0 ]; then
  echo "  strict-failed: no step ran (layer=$LAYER, only=${AH_ONLY:-none}, step=${AH_STEP:-none}, part=${AH_PART:-none}, exclude=${AH_EXCLUDE:-none})"
  STRICT_FAILED+=("no step ran"); FAIL=$((FAIL+1)); FAILED_STEPS+=("no step ran")
fi

echo "  run.sh[$LAYER]: $PASS passed, $FAIL failed, $SKIP skipped, ${#TEST_SKIPS[@]} test-skips, $RERUNS reruns"
# A run with steps left out must not read like a full one.
[ -n "$AH_EXCLUDE" ] && echo "  excluded: $AH_EXCLUDE"
# Under --strict the required set decides what a SKIP costs, so print it: a run
# narrowed to nothing by an over-trimmed AH_REQUIRED must be visible, not implied.
[ "$AH_STRICT" = "1" ] && echo "  required (strict): $AH_REQUIRED"
[ "${#STRICT_FAILED[@]}" -gt 0 ] && printf '  strict-failed: %s\n' "${STRICT_FAILED[*]}"
write_artifact
[ "$FAIL" -gt 0 ] && { printf '  failed: %s\n' "${FAILED_STEPS[*]}"; exit 1; }
exit 0
