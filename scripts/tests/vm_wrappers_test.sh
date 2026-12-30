#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# vm_wrappers_test.sh — hermetic test for scripts/vm/warm.sh and scripts/vm/reap.sh.
#
# Both are thin: they decide WHEN to call vm.py and WITH WHICH arguments, and
# they parse what comes back. That decision is the whole risk — a warm.sh that
# clones instead of reusing burns ten minutes and a VM per iteration, and a
# reap.sh that names the wrong VMIDs destroys a box somebody is working on. So
# vm.py is replaced by a recorder here: no Proxmox, no network, no VM, and the
# assertions are over the argument list the wrappers produced.
#
# Run: bash scripts/tests/vm_wrappers_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail
# Claude Code exports the `env` block of .claude/settings.local.json into every
# shell, so the real Proxmox values are already here. AH_PVE_URL is set below to
# a value that goes nowhere — vm_load_env returns early on it, and the recorder
# never opens a socket either way.
unset AH_LANE AH_WARM_TTL

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
WARM="$REPO_ROOT/scripts/vm/warm.sh"
REAP="$REPO_ROOT/scripts/vm/reap.sh"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# The wrappers write into AH_VM_STATE_DIR; a temp dir keeps the developer's own
# .vm/ — and with it a running lane — out of this test.
export AH_VM_STATE_DIR="$WORK/state"
export AH_PVE_URL="https://vm-wrappers-test.invalid"
export FAKE_LOG="$WORK/calls.log"
export FAKE_LANE="$WORK/lane.seen"

# The recorder. It answers each verb with the shape vm.py really prints (`clone`
# a "<vmid> <name>" line, `wait` the address, `list --json` the listing), and
# every answer is scriptable from the test through FAKE_*.
export AH_VM_PY="$WORK/vm.py"
cat > "$AH_VM_PY" <<'FAKE'
#!/usr/bin/env bash
set -u
printf '%s\n' "$*" >> "$FAKE_LOG"
printf '%s\n' "${AH_LANE-<unset>}" > "$FAKE_LANE"
case "${1:-}" in
  clone) echo "${FAKE_NEWID:-3001} ${FAKE_NAME-ah-fake-main-0001}" ;;
  wait)  echo "${FAKE_IP:-192.0.2.9}" ;;
  run)   [ -n "${FAKE_RUN_OUT:-}" ] && printf '%s\n' "$FAKE_RUN_OUT"
         exit "${FAKE_RUN_RC:-0}" ;;
  list)  if [ "${2:-}" = "--json" ]; then printf '%s\n' "${FAKE_LIST_JSON:-{\"vms\": []\}}"
         else echo "0 ours, 0 not ours"; exit "${FAKE_LIST_RC:-0}"; fi ;;
  destroy) shift
           # FAKE_DESTROY_FAIL=<vmid> refuses a call that names it, as vm.py does
           # for a VM gone from the listing or of another lane.
           case " $* " in *" ${FAKE_DESTROY_FAIL:-none} "*) echo "vm.py: no VM '$FAKE_DESTROY_FAIL' in pool" >&2; exit 2 ;; esac
           # FAKE_ROLE_OF=<vmid>=<role>: that VM carries <role>, and a call that names
           # it with another --role is refused, as vm.py does. A call without --role
           # is not: vm.py holds a named VM only against the selectors it is given.
           if [ -n "${FAKE_ROLE_OF:-}" ]; then
             prev="" role="" last=""
             for a in "$@"; do [ "$prev" = --role ] && role="$a"; prev="$a"; last="$a"; done
             if [ -n "$role" ] && [ "$last" = "${FAKE_ROLE_OF%%=*}" ] && [ "$role" != "${FAKE_ROLE_OF#*=}" ]; then
               echo "vm.py: $last is not --role $role (it carries role-${FAKE_ROLE_OF#*=}) — refusing" >&2; exit 2
             fi
           fi
           echo "destroyed $*" ;;
  reap)  echo "nothing expired"; exit "${FAKE_REAP_RC:-0}" ;;
esac
exit 0
FAKE
chmod +x "$AH_VM_PY"

reset_state() {  # a fresh warm.env + an empty call log for every case
  rm -rf "$AH_VM_STATE_DIR"; mkdir -p "$AH_VM_STATE_DIR"
  : > "$FAKE_LOG"
  unset FAKE_NEWID FAKE_NAME FAKE_IP FAKE_RUN_OUT FAKE_RUN_RC FAKE_LIST_JSON FAKE_REAP_RC
}
slot() { grep -E "^$1=" "$AH_VM_STATE_DIR/warm.env" 2>/dev/null | tail -1 | cut -d= -f2-; }
# vm.py list --json names each VM's lane, role, scenario and name; warm.sh reuses a
# slot only on its own lane, with its role, without a scenario and under its name.
# running_json <vmid> [lane] [role] [name] [scenario]
running_json() {
  printf '{"vms": [{"vmid": %s, "status": "running", "lane": "%s", "role": "%s", "name": "%s", "scenario": "%s"}], "untagged": 0}' \
    "$1" "${2:-main}" "${3:-desktop}" "${4:-ah-fake-main-0001}" "${5:-}"
}

echo "── warm.sh: reuse ──"
reset_state
echo "desktop=3001" > "$AH_VM_STATE_DIR/warm.env"
# The prefix goes INSIDE the substitution: `FOO=1 OUT=$(...)` is an assignment
# list, so FOO would be set in this shell and never reach the child.
OUT=$(FAKE_LIST_JSON="$(running_json 3001)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "reuse desktop box 3001" <<<"$OUT" \
  && ok "a running recorded box is reused" || bad "reuse: rc=$rc out=$OUT"
grep -q '^clone' "$FAKE_LOG" && bad "reuse still cloned: $(cat "$FAKE_LOG")" \
  || ok "reuse clones nothing"
grep -q '^run' "$FAKE_LOG" && bad "reuse still bootstrapped" || ok "reuse bootstraps nothing"

echo "── warm.sh: a slot whose box carries another lane is not reused ──"
reset_state
echo "desktop=3001" > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_LIST_JSON="$(running_json 3001 pilot)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3001 carries lane pilot, not main — re-warming" <<<"$OUT" \
  && ! grep -q "reuse desktop box" <<<"$OUT" \
  && ok "a running slot of another lane is not reused, and the message says so" || bad "other lane: rc=$rc out=$OUT"
grep -q '^clone' "$FAKE_LOG" && [ "$(slot desktop)" = "3005" ] \
  && ok "... a new box is warmed and takes the slot" || bad "other lane slot: $(slot desktop) log=$(cat "$FAKE_LOG")"
grep -q '^run 3001' "$FAKE_LOG" && bad "the box of the other lane was run on: $(cat "$FAKE_LOG")" \
  || ok "... and nothing runs on the box of the other lane"
reset_state
printf 'server=3002\nserver_ip=192.0.2.42\nserver_ptok=p\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$(running_json 3002 pilot)" bash "$WARM" server 2>&1); rc=$?
grep -q "recorded server VM 3002 carries lane pilot, not main — re-warming" <<<"$OUT" \
  && ! grep -q "reuse server box" <<<"$OUT" && ! grep -q '=p\b' <<<"$OUT" \
  && ok "the server slot of another lane is not reused either, and no credential is printed" \
  || bad "server other lane: rc=$rc out=$OUT"

echo "── warm.sh: a slot is the box clone made, not whatever runs on its VMID now ──"
# The pool hands a freed VMID out again: to a scenario's box, or to another
# checkout's warm box of the same lane and role.
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_NAME=ah-desktop-main-cccc FAKE_LIST_JSON="$(running_json 3001 main server ah-server-main-bbbb mb-4242)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3001 carries role server, not desktop — re-warming" <<<"$OUT" \
  && ! grep -q '^run 3001' "$FAKE_LOG" && [ "$(slot desktop)" = 3005 ] && [ "$(slot desktop_name)" = ah-desktop-main-cccc ] \
  && ok "a scenario's server on the slot's VMID is not the slot's box; a new one takes the slot with its name" \
  || bad "scenario box: rc=$rc out=$OUT slot=$(slot desktop)/$(slot desktop_name) log=$(cat "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_LIST_JSON="$(running_json 3001 main desktop ah-desktop-main-aaaa mb-4242)" bash "$WARM" desktop 2>&1); rc=$?
grep -q "recorded desktop VM 3001 carries scenario mb-4242, not a warm box — re-warming" <<<"$OUT" && ! grep -q '^run 3001' "$FAKE_LOG" \
  && ok "a box with a scenario is no warm slot, whatever its role and name" || bad "scenario tag: rc=$rc out=$OUT"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_LIST_JSON="$(running_json 3001 main desktop ah-desktop-main-bbbb)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3001 is named ah-desktop-main-bbbb, not ah-desktop-main-aaaa — re-warming" <<<"$OUT" \
  && ! grep -q '^run 3001' "$FAKE_LOG" && [ "$(slot desktop)" = 3005 ] \
  && ok "another checkout's desktop box on the slot's VMID is not the slot's" || bad "foreign name: rc=$rc out=$OUT log=$(cat "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$(running_json 3001 main desktop ah-desktop-main-aaaa)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "reuse desktop box 3001" <<<"$OUT" && ! grep -q '^clone' "$FAKE_LOG" \
  && ok "the slot's own box, by lane, role and name, is reused" || bad "own box: rc=$rc out=$OUT"
reset_state
printf 'desktop=3001\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$(running_json 3001 main desktop ah-desktop-main-aaaa)" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3001 has no name yet — taking it as ah-desktop-main-aaaa" <<<"$OUT" \
  && grep -q "reuse desktop box 3001" <<<"$OUT" && [ "$(slot desktop_name)" = ah-desktop-main-aaaa ] && ! grep -q '^clone' "$FAKE_LOG" \
  && ok "a slot recorded without a name is taken over once, and its name is written down" || bad "adopt: rc=$rc out=$OUT name=$(slot desktop_name)"
reset_state
printf 'server=3002\nserver_name=ah-server-main-aaaa\nserver_ip=192.0.2.42\nserver_ptok=p\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$(running_json 3002 main server ah-server-main-dddd mb-4242)" bash "$WARM" server 2>&1); rc=$?
grep -q "recorded server VM 3002 carries scenario mb-4242, not a warm box — re-warming" <<<"$OUT" && ! grep -q "reuse server box" <<<"$OUT" \
  && ok "a scenario's server on the server slot's VMID is not reused, server_ip or not" || bad "server scenario: rc=$rc out=$OUT"

# R-1860: the reaper of the next vm.py call takes an expired box, so it is no slot.
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
expired_json="$(running_json 3001 main desktop ah-desktop-main-aaaa)"
OUT=$(FAKE_NEWID=3005 FAKE_LIST_JSON="${expired_json/\"scenario\"/\"ttl\": \"EXPIRED\", \"scenario\"}" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3001 has an expired lease — re-warming" <<<"$OUT" \
  && ! grep -q '^run 3001' "$FAKE_LOG" && [ "$(slot desktop)" = 3005 ] \
  && ok "a box with an expired lease is not reused" || bad "expired: rc=$rc out=$OUT slot=$(slot desktop)"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="${expired_json/\"scenario\"/\"ttl\": \"0h05m\", \"scenario\"}" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "reuse desktop box 3001" <<<"$OUT" && ok "a lease that still runs is reused" || bad "running lease: rc=$rc out=$OUT"

echo "── warm.sh: the one-time clone ──"
reset_state
OUT=$(bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] || bad "first warm failed: rc=$rc out=$OUT"
grep -q '^clone --profile linux-full --role desktop --ttl 8h$' "$FAKE_LOG" \
  && ok "clone asks for the full profile, the desktop role and the default ttl" \
  || bad "clone args: $(grep '^clone' "$FAKE_LOG")"
grep -q '^wait 3001$' "$FAKE_LOG" && ok "the clone is waited for by VMID" \
  || bad "wait args: $(grep '^wait' "$FAKE_LOG")"
grep -q "^run 3001 --sync --timeout 2700 -- AH_BOOTSTRAP_PROFILE=full bash scripts/vm/bootstrap_linux.sh$" "$FAKE_LOG" \
  && ok "the bootstrap runs on the synced checkout, bounded" \
  || bad "bootstrap args: $(grep '^run' "$FAKE_LOG")"
[ "$(slot desktop)" = "3001" ] && ok "the VMID lands in warm.env" || bad "slot: $(slot desktop)"

echo "── warm.sh: the ttl comes from AH_WARM_TTL ──"
reset_state
AH_WARM_TTL=20m bash "$WARM" desktop >/dev/null 2>&1
grep -q -- '--ttl 20m$' "$FAKE_LOG" && ok "AH_WARM_TTL reaches the clone" \
  || bad "ttl: $(grep '^clone' "$FAKE_LOG")"

echo "── warm.sh: a recorded box that is gone ──"
reset_state
echo "desktop=3999" > "$AH_VM_STATE_DIR/warm.env"
OUT=$(bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded desktop VM 3999 is gone" <<<"$OUT" \
  && ok "a vanished slot is re-warmed, not trusted" || bad "stale slot: rc=$rc out=$OUT"
[ "$(slot desktop)" = "3001" ] && ok "the slot now holds the new VMID" || bad "slot: $(slot desktop)"

echo "── warm.sh: a box that is listed but stopped ──"
reset_state
echo "desktop=3001" > "$AH_VM_STATE_DIR/warm.env"
FAKE_LIST_JSON='{"vms": [{"vmid": 3001, "status": "stopped"}]}' bash "$WARM" desktop >/dev/null 2>&1
grep -q '^clone' "$FAKE_LOG" && ok "a stopped box is not mistaken for a warm one" \
  || bad "stopped box reused: $(cat "$FAKE_LOG")"

echo "── warm.sh: a failed bootstrap claims no slot ──"
reset_state
OUT=$(FAKE_RUN_RC=1 bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 1 ] && ok "a failed bootstrap fails the wrapper" || bad "bootstrap rc: $rc"
[ -z "$(slot desktop)" ] && ok "a half-hydrated box does not become the warm slot" \
  || bad "slot after failure: $(slot desktop)"
grep -q "vm.py ssh 3001" <<<"$OUT" && ok "the kept box is named with the way in" \
  || bad "no inspect hint: $OUT"

echo "── warm.sh: the server role ──"
reset_state
MARKERS="MB_SID=sid-7 MB_PTOK=ptok-7 MB_ADMIN_PW=pw-7 MB_MONITOR_KEY=key7=="
OUT=$(FAKE_NEWID=3002 FAKE_IP=192.0.2.42 FAKE_RUN_OUT="$MARKERS" bash "$WARM" server 2>&1); rc=$?
[ $rc -eq 0 ] || bad "server warm failed: rc=$rc out=$OUT"
grep -q '^clone --profile linux-server --role server --ttl 8h$' "$FAKE_LOG" \
  && ok "the server box comes off the server profile" || bad "server clone: $(grep '^clone' "$FAKE_LOG")"
grep -q "^run 3002 --sync --timeout 2700 -- bash scripts/tests/box_serverbox.sh 192.0.2.42$" "$FAKE_LOG" \
  && ok "the role script gets the box's own address" || bad "serverbox args: $(grep '^run' "$FAKE_LOG")"
[ "$(slot server)" = "3002" ] && [ "$(slot server_ip)" = "192.0.2.42" ] \
  && ok "VMID and address are stashed" || bad "server slots: $(slot server) / $(slot server_ip)"
[ "$(slot server_sid)" = "sid-7" ] && [ "$(slot server_ptok)" = "ptok-7" ] \
  && [ "$(slot server_admin_pw)" = "pw-7" ] \
  && ok "the session, token and password markers are cut out" \
  || bad "markers: sid=$(slot server_sid) ptok=$(slot server_ptok) pw=$(slot server_admin_pw)"
# The padding is the point: a monitor key is base64 and ends in '=', and a marker
# parser that cuts at the first '=' hands the box a key it cannot decode.
[ "$(slot server_monitor_key)" = "key7==" ] && ok "a base64 marker keeps its padding" \
  || bad "monitor key: $(slot server_monitor_key)"
# The creds are in the file but must not be printed — the terminal scrolls into
# a paste buffer, warm.env is gitignored.
grep -q "pw-7" <<<"$OUT" && bad "the admin password was printed" || ok "no credential on stdout"

echo "── warm.sh: a stack that never came up ──"
reset_state
OUT=$(FAKE_RUN_OUT="docker: no such image" bash "$WARM" server 2>&1); rc=$?
[ $rc -eq 1 ] && [ -z "$(slot server)" ] \
  && ok "no markers means no server slot" || bad "missing markers: rc=$rc slot=$(slot server)"

echo "── warm.sh: a box run that fails after printing its markers ──"
# The markers come out before box_serverbox.sh ends: a later step that fails, or
# vm.py run ending 74, must not leave a warm slot behind (R-2384).
reset_state
OUT=$(FAKE_NEWID=3002 FAKE_RUN_RC=74 FAKE_RUN_OUT="MB_SID=s MB_PTOK=p MB_ADMIN_PW=w MB_MONITOR_KEY=k" \
      bash "$WARM" server 2>&1); rc=$?
[ $rc -eq 1 ] && [ -z "$(slot server)" ] && [ -z "$(slot server_sid)" ] \
  && grep -q "stack bring-up failed (exit 74)" <<<"$OUT" \
  && ok "a failed box run means no server slot, markers or not" \
  || bad "run 74 with markers: rc=$rc slot=$(slot server) out=$OUT"

echo "── warm.sh: pond is server then desktop ──"
reset_state
FAKE_RUN_OUT="MB_SID=s MB_PTOK=p MB_ADMIN_PW=w MB_MONITOR_KEY=k" bash "$WARM" pond >/dev/null 2>&1
[ "$(grep -c '^clone' "$FAKE_LOG")" = "2" ] \
  && [ "$(grep '^clone' "$FAKE_LOG" | head -1 | grep -c linux-server)" = "1" ] \
  && ok "pond warms the server first, then the desktop" || bad "pond: $(grep '^clone' "$FAKE_LOG")"

echo "── warm.sh: the gui slot, a second full box of the lane ──"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\ndesktop_ttl=8h\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3002 FAKE_NAME=ah-gui-main-bbbb bash "$WARM" gui 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q '^clone --profile linux-full --role gui --ttl 8h$' "$FAKE_LOG" \
  && grep -q "^run 3002 --sync --timeout 2700 -- AH_BOOTSTRAP_PROFILE=full bash scripts/vm/bootstrap_linux.sh$" "$FAKE_LOG" \
  && ok "warm.sh gui clones the full profile with the gui role and bootstraps it full" \
  || bad "gui clone: rc=$rc out=$OUT log=$(cat "$FAKE_LOG")"
[ "$(slot gui)" = 3002 ] && [ "$(slot gui_name)" = ah-gui-main-bbbb ] && [ "$(slot gui_ttl)" = 8h ] \
  && ok "... and records gui, gui_name and gui_ttl" || bad "gui slot: $(cat "$AH_VM_STATE_DIR/warm.env")"
[ "$(slot desktop)" = 3001 ] && [ "$(slot desktop_name)" = ah-desktop-main-aaaa ] && [ "$(slot desktop_ttl)" = 8h ] \
  && ! grep -q '^run 3001' "$FAKE_LOG" && ! grep -q -- '--role desktop' "$FAKE_LOG" \
  && ok "... and leaves the desktop slot standing" || bad "desktop slot after gui: $(cat "$AH_VM_STATE_DIR/warm.env")"
reset_state
printf 'desktop=3001\ngui=3002\ngui_name=ah-gui-main-bbbb\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$(running_json 3002 main gui ah-gui-main-bbbb)" bash "$WARM" gui 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "reuse gui box 3002 (already warm)" <<<"$OUT" && ! grep -q '^clone' "$FAKE_LOG" && ! grep -q '^run' "$FAKE_LOG" \
  && ok "a running gui slot is reused" || bad "gui reuse: rc=$rc out=$OUT log=$(cat "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ngui=3002\ngui_name=ah-gui-main-bbbb\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_NAME=ah-gui-main-cccc FAKE_LIST_JSON="$(running_json 3002 main desktop ah-gui-main-bbbb)" bash "$WARM" gui 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "recorded gui VM 3002 carries role desktop, not gui — re-warming" <<<"$OUT" \
  && ! grep -q "reuse gui box" <<<"$OUT" && ! grep -q '^run 3002' "$FAKE_LOG" \
  && [ "$(slot gui)" = 3005 ] && [ "$(slot gui_name)" = ah-gui-main-cccc ] && [ "$(slot desktop)" = 3001 ] \
  && ok "a desktop box on the gui slot's VMID is not taken over; a new gui box takes the slot" \
  || bad "gui other role: rc=$rc out=$OUT log=$(cat "$FAKE_LOG") warm=$(cat "$AH_VM_STATE_DIR/warm.env")"

echo "── warm.sh: a warm.env it cannot write is no ready box ──"
# lib.sh's warm_set returns 1 when warm.env.lock is not free within 30 s. A flock
# that gives up at once stands in for that lock, as in lib_vm_test.sh.
BUSY="$WORK/flock-busy"; mkdir -p "$BUSY"
printf '#!/bin/sh\nexit 1\n' > "$BUSY/flock"; chmod +x "$BUSY/flock"
reset_state
OUT=$(PATH="$BUSY:$PATH" FAKE_NEWID=3002 FAKE_NAME=ah-gui-main-bbbb bash "$WARM" gui 2>&1); rc=$?
[ $rc -eq 1 ] && grep -q "warm.env not written on 3002 — box kept for inspection" <<<"$OUT" && grep -q "vm.py destroy 3002" <<<"$OUT" \
  && ! grep -q "warm boxes ready" <<<"$OUT" && [ -z "$(slot gui)" ] \
  && ok "warm_role: a lock that never comes free fails warm.sh, names the box, claims no slot" \
  || bad "gui unwritten: rc=$rc out=$OUT warm=$(cat "$AH_VM_STATE_DIR/warm.env" 2>/dev/null)"
reset_state
OUT=$(PATH="$BUSY:$PATH" FAKE_NEWID=3002 FAKE_RUN_OUT="MB_SID=s MB_PTOK=p MB_ADMIN_PW=w MB_MONITOR_KEY=k" bash "$WARM" server 2>&1); rc=$?
[ $rc -eq 1 ] && grep -q "warm.env not written on 3002 — box kept for inspection" <<<"$OUT" \
  && ! grep -q "warm boxes ready" <<<"$OUT" && ! grep -q "server stack up" <<<"$OUT" && [ -z "$(slot server)" ] \
  && ok "warm_server: the same, no stack reported up" \
  || bad "server unwritten: rc=$rc out=$OUT warm=$(cat "$AH_VM_STATE_DIR/warm.env" 2>/dev/null)"

echo "── warm.sh: an unknown role ──"
reset_state
OUT=$(bash "$WARM" bogus 2>&1); rc=$?
[ $rc -eq 2 ] && grep -q "usage: warm.sh" <<<"$OUT" \
  && ok "an unknown role is a usage error, not a clone" || bad "usage: rc=$rc out=$OUT"
[ -s "$FAKE_LOG" ] && bad "an unknown role still called vm.py" || ok "an unknown role calls nothing"

echo "── reap.sh ──"
reset_state
printf 'desktop=3001\nserver=3002\nserver_ip=192.0.2.42\nserver_ptok=p\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(bash "$REAP" 2>&1); rc=$?
[ $rc -eq 0 ] || bad "reap failed: rc=$rc out=$OUT"
# One call per slot, with the lane: vm.py refuses a slot whose VM carries another
# lane's tag, and that refusal must not keep the other slot standing.
grep -q '^destroy --lane main --role desktop --no-scenario 3001$' "$FAKE_LOG" \
  && grep -q '^destroy --lane main --role server --no-scenario 3002$' "$FAKE_LOG" \
  && [ "$(grep -c '^destroy' "$FAKE_LOG")" = 2 ] \
  && ok "each warm slot is destroyed in a call of its own, with the lane, its role and --no-scenario" \
  || bad "destroy args: $(grep '^destroy' "$FAKE_LOG")"
grep -q '^reap$' "$FAKE_LOG" && ok "the expiry sweep follows" || bad "no plain reap: $(cat "$FAKE_LOG")"
[ -z "$(slot server_ip)" ] && [ -z "$(slot desktop)" ] \
  && ok "warm.env is emptied, credentials included" || bad "warm.env left: $(cat "$AH_VM_STATE_DIR/warm.env")"
[ "$(tail -1 "$FAKE_LOG")" = "list" ] \
  && ok "the sweep ends by listing what is left" || bad "last call: $(tail -1 "$FAKE_LOG")"

echo "── reap.sh: a leak in the closing list is the script's exit ──"
# vm.py list exits 74 when it finds a VM of the lane that nothing claims; lane.sh
# done keeps the worktree when reap.sh does not exit 0.
reset_state
printf 'desktop=3001\nserver=3002\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_RC=74 bash "$REAP" 2>&1); rc=$?
[ "$rc" = 74 ] && [ "$(grep -c '^destroy' "$FAKE_LOG")" = 2 ] && grep -q '^reap$' "$FAKE_LOG" \
  && [ "$(tail -1 "$FAKE_LOG")" = "list" ] && [ -z "$(slot desktop)" ] && [ -z "$(slot server)" ] \
  && ok "list exits 74 on a leak, and reap.sh exits 74 after the full sweep" \
  || bad "list 74: rc=$rc log=$(tr '\n' ' ' < "$FAKE_LOG")"

echo "── reap.sh: a failed expiry sweep is the script's exit ──"
# A clean closing list does not cover for a reap that failed (R-2425); the list
# still runs, and a leak there (74) wins over the sweep's own exit.
reset_state
printf 'desktop=3001\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_REAP_RC=3 bash "$REAP" 2>&1); rc=$?
[ "$rc" = 3 ] && [ "$(tail -1 "$FAKE_LOG")" = "list" ] && [ -z "$(slot desktop)" ] \
  && ok "reap exits 3, and reap.sh exits 3 after the full sweep" \
  || bad "reap 3: rc=$rc log=$(tr '\n' ' ' < "$FAKE_LOG")"
reset_state
OUT=$(FAKE_REAP_RC=3 FAKE_LIST_RC=74 bash "$REAP" 2>&1); rc=$?
[ "$rc" = 74 ] && ok "a leak in the list wins over the failed sweep" || bad "reap 3 + list 74: rc=$rc"
reset_state
OUT=$(FAKE_REAP_RC=3 bash "$REAP" --all 2>&1); rc=$?
[ "$rc" = 3 ] && grep -q '^reap --all$' "$FAKE_LOG" && ok "... and with --all" || bad "reap --all 3: rc=$rc"

echo "── reap.sh: a slot vm.py refuses costs only its own call ──"
reset_state
printf 'desktop=3001\nserver=3002\nserver_ip=192.0.2.42\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_DESTROY_FAIL=3001 bash "$REAP" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q '^destroy --lane main --role server --no-scenario 3002$' "$FAKE_LOG" && grep -q "no VM '3001' in pool" <<<"$OUT" \
  && ok "the slot after a refused one is destroyed all the same, exit 0" || bad "refused slot: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") out=$OUT"
[ -z "$(slot desktop)" ] && [ -z "$(slot server)" ] && [ -z "$(slot server_ip)" ] \
  && ok "... and warm.env is emptied as before" || bad "warm.env left: $(cat "$AH_VM_STATE_DIR/warm.env")"
grep -q '^reap$' "$FAKE_LOG" && ok "... and the expiry sweep follows" || bad "no reap after a refused slot: $(cat "$FAKE_LOG")"

echo "── reap.sh: a slot that holds no VMID is skipped ──"
reset_state
printf 'desktop=--role=desktop\nserver=3002\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(bash "$REAP" 2>&1); rc=$?
[ "$rc" = 0 ] && ! grep -q -- '--role=desktop' "$FAKE_LOG" && [ "$(grep -c '^destroy' "$FAKE_LOG")" = 1 ] \
  && grep -q '^destroy --lane main --role server --no-scenario 3002$' "$FAKE_LOG" \
  && grep -q 'slot desktop holds no VMID — skipped' <<<"$OUT" && ! grep -q -- '--role=desktop' <<<"$OUT" \
  && ok "a slot that holds no VMID never reaches vm.py, the other slot still goes" \
  || bad "non-VMID slot: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") out=$OUT"

echo "── reap.sh: a slot whose VMID a box of another role took is refused ──"
reset_state
printf 'desktop=3001\nserver=3002\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_ROLE_OF=3001=server bash "$REAP" 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q '3001 is not --role desktop (it carries role-server)' <<<"$OUT" \
  && grep -q '^destroy --lane main --role server --no-scenario 3002$' "$FAKE_LOG" \
  && ! grep -q 'destroyed --lane main --role desktop' <<<"$OUT" && [ -z "$(slot desktop)" ] && [ -z "$(slot server)" ] \
  && ok "the slot of another role costs only its own call, the server slot still goes, exit 0" \
  || bad "role slot: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") out=$OUT"
# The fake refuses only what vm.py refuses: another --role, not a call without one.
OUT=$(FAKE_ROLE_OF=3001=server "$AH_VM_PY" destroy --lane main 3001 2>&1); rc=$?
[ "$rc" = 0 ] && grep -qx 'destroyed --lane main 3001' <<<"$OUT" \
  && ok "the fake takes a named VM without --role, as vm.py does" || bad "fake without --role: rc=$rc $OUT"
OUT=$(FAKE_ROLE_OF=3001=server "$AH_VM_PY" destroy --lane main --role desktop 3001 2>&1); rc=$?
[ "$rc" = 2 ] && grep -q '3001 is not --role desktop (it carries role-server)' <<<"$OUT" \
  && ok "the fake refuses a named VM with another --role" || bad "fake other role: rc=$rc $OUT"

echo "── reap.sh --all ──"
reset_state
bash "$REAP" --all >/dev/null 2>&1
grep -q '^reap --all$' "$FAKE_LOG" && ok "--all widens the expiry sweep" \
  || bad "--all: $(grep '^reap' "$FAKE_LOG")"

echo "── reap.sh --lane ──"
reset_state
OUT=$(bash "$REAP" --lane pilot-two 2>&1)
grep -q "lane pilot-two" <<<"$OUT" && ok "--lane names the lane it acts on" || bad "lane header: $OUT"
# vm.py derives the lane from AH_LANE — the wrapper has to hand it over, or the
# sweep runs against `main` while the header claims another lane.
[ "$(cat "$FAKE_LANE")" = "pilot-two" ] && ok "the lane reaches vm.py as AH_LANE" \
  || bad "AH_LANE seen by vm.py: $(cat "$FAKE_LANE")"
reset_state
printf 'desktop=3001\nserver=3002\n' > "$AH_VM_STATE_DIR/warm.env"
bash "$REAP" --lane pilot-two >/dev/null 2>&1
grep -q '^destroy --lane pilot-two --role desktop --no-scenario 3001$' "$FAKE_LOG" \
  && grep -q '^destroy --lane pilot-two --role server --no-scenario 3002$' "$FAKE_LOG" \
  && ok "--lane goes with each warm slot to vm.py" || bad "destroy args: $(grep '^destroy' "$FAKE_LOG")"

reset_state
OUT=$(bash "$REAP" --bogus 2>&1); rc=$?
[ $rc -eq 2 ] && ok "an unknown flag is rejected" || bad "unknown flag: rc=$rc out=$OUT"

echo "── reap.sh: the gui slot, and --role frees exactly one slot ──"
three_slots() {  # a fresh state with a desktop, a server (credentials and all) and a gui slot
  reset_state
  printf '%s\n' desktop=3001 desktop_name=ah-desktop-main-aaaa desktop_ttl=8h \
    server=3002 server_ip=192.0.2.42 server_admin_pw=pw server_ptok=p \
    gui=3003 gui_name=ah-gui-main-cccc gui_ttl=8h > "$AH_VM_STATE_DIR/warm.env"
}
three_slots
OUT=$(bash "$REAP" 2>&1); rc=$?
[ $rc -eq 0 ] && grep -qx 'destroy --lane main --role desktop --no-scenario --expect-name ah-desktop-main-aaaa 3001' "$FAKE_LOG" \
  && grep -qx 'destroy --lane main --role server --no-scenario 3002' "$FAKE_LOG" \
  && grep -qx 'destroy --lane main --role gui --no-scenario --expect-name ah-gui-main-cccc 3003' "$FAKE_LOG" \
  && [ "$(grep -c '^destroy' "$FAKE_LOG")" = 3 ] && ! grep -q . "$AH_VM_STATE_DIR/warm.env" \
  && ok "without --role, the desktop, server and gui slots go in a destroy each, and warm.env is emptied" \
  || bad "three slots: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") warm=$(cat "$AH_VM_STATE_DIR/warm.env")"
three_slots
OUT=$(bash "$REAP" --role gui 2>&1); rc=$?
[ $rc -eq 0 ] && [ "$(grep '^destroy' "$FAKE_LOG")" = 'destroy --lane main --role gui --no-scenario --expect-name ah-gui-main-cccc 3003' ] \
  && ok "--role gui sends exactly the gui slot to vm.py destroy, with lane, role, --no-scenario and its name" \
  || bad "--role gui destroy: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") out=$OUT"
[ -z "$(slot gui)" ] && [ -z "$(slot gui_name)" ] && [ -z "$(slot gui_ttl)" ] \
  && [ "$(slot desktop)" = 3001 ] && [ "$(slot desktop_name)" = ah-desktop-main-aaaa ] && [ "$(slot desktop_ttl)" = 8h ] \
  && [ "$(slot server)" = 3002 ] && [ "$(slot server_ip)" = 192.0.2.42 ] && [ "$(slot server_ptok)" = p ] \
  && ok "... clears gui, gui_name and gui_ttl and leaves the desktop and server slots standing" \
  || bad "--role gui warm.env: $(cat "$AH_VM_STATE_DIR/warm.env")"
grep -q '^reap$' "$FAKE_LOG" && [ "$(tail -1 "$FAKE_LOG")" = list ] \
  && ok "... and the expiry sweep and the closing list run as without it" || bad "--role gui sweep: $(cat "$FAKE_LOG")"
three_slots
OUT=$(bash "$REAP" --role server 2>&1); rc=$?
[ $rc -eq 0 ] && [ "$(grep '^destroy' "$FAKE_LOG")" = 'destroy --lane main --role server --no-scenario 3002' ] \
  && [ -z "$(slot server)" ] && [ -z "$(slot server_ip)" ] && [ -z "$(slot server_admin_pw)" ] && [ -z "$(slot server_ptok)" ] \
  && [ "$(slot desktop)" = 3001 ] && [ "$(slot gui)" = 3003 ] && [ "$(slot gui_name)" = ah-gui-main-cccc ] \
  && ok "--role server takes the server's credentials with its slot, the other slots stay" \
  || bad "--role server: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") warm=$(cat "$AH_VM_STATE_DIR/warm.env")"
role_refused() {  # role_refused <reap.sh args…> — exit 2, vm.py never called, warm.env as it was
  three_slots
  OUT=$(bash "$REAP" "$@" 2>&1); rc=$?
  [ $rc -eq 2 ] && [ ! -s "$FAKE_LOG" ] && [ "$(slot gui)" = 3003 ] && [ "$(slot desktop)" = 3001 ] \
    && ok "reap.sh $*: exit 2 before vm.py is called, warm.env untouched" \
    || bad "reap.sh $*: rc=$rc log=$(cat "$FAKE_LOG") out=$OUT"
}
role_refused --role nope
role_refused --role
role_refused --role --all

# ══ iter.sh renews with the box's own frist (R-0049) ══════════════════════════
# A box warmed for 20 minutes must not become an 8-hour box because a lint ran
# on it. warm.sh records the frist as desktop_ttl; iter.sh renews with that,
# AH_WARM_TTL still wins, and a warm.env from before the key keeps 8h.
ITER="$REPO_ROOT/scripts/vm/iter.sh"
RUNNING='{"vms": [{"vmid": 3001, "status": "running", "lane": "main", "role": "desktop", "name": "ah-fake-main-0001", "scenario": ""}]}'
echo "── iter.sh: --extend uses the frist the box was warmed with ──"
reset_state
AH_WARM_TTL=20m bash "$WARM" desktop >/dev/null 2>&1
[ "$(slot desktop_ttl)" = "20m" ] && ok "warm.sh records the frist as desktop_ttl" || bad "desktop_ttl: $(slot desktop_ttl)"
: > "$FAKE_LOG"
FAKE_LIST_JSON="$RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" lint >/dev/null 2>&1 || true
grep -q -- '--extend 20m ' "$FAKE_LOG" && ok "iter.sh renews with the recorded 20m, not its default" \
  || bad "extend args: $(grep '^run' "$FAKE_LOG")"
: > "$FAKE_LOG"
FAKE_LIST_JSON="$RUNNING" AH_OUT_DIR="$WORK/out" AH_WARM_TTL=8h bash "$ITER" lint >/dev/null 2>&1 || true
grep -q -- '--extend 8h ' "$FAKE_LOG" && ok "an explicit AH_WARM_TTL still wins" \
  || bad "extend args: $(grep '^run' "$FAKE_LOG")"
reset_state
echo "desktop=3001" > "$AH_VM_STATE_DIR/warm.env"
FAKE_LIST_JSON="$RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" lint >/dev/null 2>&1 || true
grep -q -- '--extend 8h ' "$FAKE_LOG" && ok "a warm.env without desktop_ttl keeps the 8h renewal" \
  || bad "extend args: $(grep '^run' "$FAKE_LOG")"

echo "── reap.sh and iter.sh hand the slot's name to vm.py ──"
reset_state
printf 'desktop=3001\ndesktop_name=ah-desktop-main-aaaa\nserver=3002\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(bash "$REAP" 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q '^destroy --lane main --role desktop --no-scenario --expect-name ah-desktop-main-aaaa 3001$' "$FAKE_LOG" \
  && grep -q '^destroy --lane main --role server --no-scenario 3002$' "$FAKE_LOG" \
  && ok "reap.sh names a slot with its recorded name, a slot from before names by VMID only" \
  || bad "reap names: rc=$rc log=$(grep '^destroy' "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ndesktop_name=--role=desktop\nserver=3002\nserver_name=ah-server-main-bbbb\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(bash "$REAP" 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "slot desktop holds no usable name — skipped" <<<"$OUT" && ! grep -q -- '--role=desktop' "$FAKE_LOG" \
  && [ "$(grep -c '^destroy' "$FAKE_LOG")" = 1 ] \
  && grep -q '^destroy --lane main --role server --no-scenario --expect-name ah-server-main-bbbb 3002$' "$FAKE_LOG" \
  && ok "a name that would read as an option is skipped, the next slot is destroyed all the same" \
  || bad "unusable name: rc=$rc log=$(grep '^destroy' "$FAKE_LOG") out=$OUT"
reset_state
printf 'desktop=3001\ndesktop_name=ah-fake-main-0001\n' > "$AH_VM_STATE_DIR/warm.env"
FAKE_LIST_JSON="$RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" lint >/dev/null 2>&1; rc=$?
[ $rc -eq 0 ] && grep -q '^run 3001 --sync .* --extend 8h --expect-name ah-fake-main-0001 -- ' "$FAKE_LOG" \
  && ok "iter.sh runs on the box with the slot's recorded name" || bad "iter name: rc=$rc $(grep '^run' "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ndesktop_name=ah-fake-main-0001\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$RUNNING" FAKE_RUN_RC=2 FAKE_RUN_OUT="vm.py: 3001 is named ah-desktop-main-bbbb, not ah-fake-main-0001 — refusing" \
  AH_OUT_DIR="$WORK/out" bash "$ITER" lint 2>&1); rc=$?
[ $rc -eq 2 ] && grep -q "nothing was synced; next: bash scripts/vm/warm.sh desktop" <<<"$OUT" \
  && ! grep -q "auto-debug captured" <<<"$OUT" && [ "$(grep -c '^run' "$FAKE_LOG")" = 1 ] \
  && ok "a box vm.py refuses by name ends iter.sh with that exit and names warm.sh, not a red run" \
  || bad "iter refused: rc=$rc out=$OUT log=$(grep '^run' "$FAKE_LOG")"
reset_state
printf 'desktop=3001\ndesktop_name=ah-fake-main-0001\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_LIST_JSON="$RUNNING" FAKE_RUN_RC=2 FAKE_RUN_OUT="a suite line that ends — refusing" \
  AH_OUT_DIR="$WORK/out" bash "$ITER" lint 2>&1); rc=$?
[ $rc -eq 2 ] && ! grep -q "nothing was synced" <<<"$OUT" && grep -q "auto-debug captured" <<<"$OUT" \
  && ok "a line of the box's own output is no refusal by vm.py: the run stays a red run" \
  || bad "box output: rc=$rc out=$OUT"

echo "── iter.sh --slot gui: box, name and frist come from the gui slot ──"
# heavy.sh runs the GUI part of `all` on the lane's second full box; a run
# without --slot stays on desktop. Distinct frists show whose one is renewed.
TWO_RUNNING='{"vms": [{"vmid": 3001, "status": "running", "lane": "main", "role": "desktop", "name": "ah-desktop-main-aaaa", "scenario": ""}, {"vmid": 3002, "status": "running", "lane": "main", "role": "gui", "name": "ah-gui-main-bbbb", "scenario": ""}]}'
two_slots() {  # a fresh state with a warm desktop and a warm gui slot, names and frists recorded
  reset_state
  printf '%s\n' desktop=3001 desktop_name=ah-desktop-main-aaaa desktop_ttl=8h \
    gui=3002 gui_name=ah-gui-main-bbbb gui_ttl=3h > "$AH_VM_STATE_DIR/warm.env"
}
two_slots
OUT=$(FAKE_LIST_JSON="$TWO_RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" --slot gui lint 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "^run 3002 --sync --timeout 3000 --out $WORK/out --extend 3h --expect-name ah-gui-main-bbbb -- .*bash scripts/tests/run.sh lint$" "$FAKE_LOG" \
  && [ "$(grep -c '^run' "$FAKE_LOG")" = 1 ] && ! grep -q '^clone' "$FAKE_LOG" \
  && ok "iter.sh --slot gui runs on the gui box, renews with gui_ttl and names gui_name" \
  || bad "--slot gui: rc=$rc out=$OUT log=$(grep '^run' "$FAKE_LOG")"
two_slots
OUT=$(FAKE_LIST_JSON="$TWO_RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" lint 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "^run 3001 --sync --timeout 3000 --out $WORK/out --extend 8h --expect-name ah-desktop-main-aaaa -- .*bash scripts/tests/run.sh lint$" "$FAKE_LOG" \
  && ! grep -q '^run 3002' "$FAKE_LOG" \
  && ok "without --slot the run stays on the desktop box, with its frist and name" \
  || bad "no --slot: rc=$rc out=$OUT log=$(grep '^run' "$FAKE_LOG")"
two_slots
OUT=$(FAKE_LIST_JSON="$TWO_RUNNING" AH_OUT_DIR="$WORK/out" bash "$ITER" --slot gui --cmd true 2>&1); rc=$?
[ $rc -eq 0 ] && grep -q "^run 3002 --sync --timeout 3000 --out $WORK/out --extend 3h --expect-name ah-gui-main-bbbb -- .*true$" "$FAKE_LOG" \
  && ! grep -q '^run 3001' "$FAKE_LOG" \
  && ok "iter.sh --slot gui --cmd runs the command on the gui box" \
  || bad "--slot gui --cmd: rc=$rc out=$OUT log=$(grep '^run' "$FAKE_LOG")"
two_slots
OUT=$(FAKE_LIST_JSON="$TWO_RUNNING" FAKE_RUN_RC=2 FAKE_RUN_OUT="vm.py: 3002 is named ah-gui-main-cccc, not ah-gui-main-bbbb — refusing" \
  AH_OUT_DIR="$WORK/out" bash "$ITER" --slot gui lint 2>&1); rc=$?
[ $rc -eq 2 ] && grep -q "nothing was synced; next: bash scripts/vm/warm.sh gui$" <<<"$OUT" \
  && ok "a gui box vm.py refuses by name points at warm.sh gui" || bad "gui refused: rc=$rc out=$OUT"

echo "── warm.sh: the server slot and the clone's name ──"
reset_state
printf 'server=3002\nserver_name=ah-server-main-aaaa\n' > "$AH_VM_STATE_DIR/warm.env"
OUT=$(FAKE_NEWID=3005 FAKE_LIST_JSON="$(running_json 3002 main server ah-server-main-aaaa)" bash "$WARM" server 2>&1); rc=$?
grep -q "recorded server VM 3002 has no server_ip — re-warming" <<<"$OUT" && ! grep -q "reuse server box" <<<"$OUT" \
  && grep -q '^clone --profile linux-server --role server' "$FAKE_LOG" \
  && ok "the server slot's own box without a server_ip is warmed anew" || bad "no server_ip: rc=$rc out=$OUT"
reset_state
OUT=$(FAKE_NAME="" bash "$WARM" desktop 2>&1); rc=$?
[ $rc -eq 1 ] && grep -q "clone printed no name on 3001 — box kept for inspection" <<<"$OUT" \
  && [ -z "$(slot desktop)" ] && ! grep -q '^run' "$FAKE_LOG" \
  && ok "a clone that prints no name claims no slot, and the box is kept with how to drop it" \
  || bad "no name: rc=$rc out=$OUT slot=$(slot desktop)"

echo ""
echo "vm_wrappers_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
