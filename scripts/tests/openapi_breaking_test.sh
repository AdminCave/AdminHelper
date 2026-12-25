#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# openapi_breaking_test.sh — hermetic test for scripts/dev/openapi-breaking.sh.
#
# A fixture git repo under --root and a fake `oasdiff` in front of PATH: no
# network, no Go toolchain, bash + git + coreutils. The gate's whole value is its
# exit code, so every case asserts that code AND the wording that explains it;
# the fake records its invocation so a case can prove WHICH files were compared —
# "it exited 0" would hold just as well if the script had diffed a file against
# itself. The ERR exception file is the one part a fake cannot judge: those cases
# run the real oasdiff from PATH on fixture specs, and without it the test exits
# 75 (not verified).
#
# Run: bash scripts/tests/openapi_breaking_test.sh

set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CHECK="$HERE/../dev/openapi-breaking.sh"

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }

command -v git >/dev/null 2>&1 || { echo "git not installed — skipping (75)"; exit 75; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# A fake oasdiff that answers from the environment instead of doing real work:
#   FAKE_RC  the exit code it reports   FAKE_LOG  where it records its arguments
FAKE="$WORK/fakebin"; mkdir -p "$FAKE"
cat > "$FAKE/oasdiff" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_LOG"
# Record the CONTENT of the first operand too. Asserting only on the argument
# list would still pass if the script diffed the working tree against itself —
# the exact mistake this test is supposed to rule out.
printf 'base-operand: %s\n' "$(tr -d '\n' < "$2" 2>/dev/null)" >> "$FAKE_LOG"
[ "${FAKE_RC:-0}" = 0 ] || { echo "fake: breaking changes found"; exit "$FAKE_RC"; }
echo "fake: no breaking changes"
EOF
chmod +x "$FAKE/oasdiff"
FAKE_LOG="$WORK/oasdiff.log"; : > "$FAKE_LOG"; export FAKE_LOG

REL="apps/server/tests/openapi.snapshot.json"
SNAP_BASE='{"openapi":"3.1.0","paths":{"/a":{}}}'
SNAP_HEAD='{"openapi":"3.1.0","paths":{"/a":{},"/b":{}}}'

# fixture <dir> <base-has-snapshot: yes|no>
# A git repo whose HEAD may or may not carry the snapshot, with a differing one
# in the working tree — the shape every real invocation sees.
fixture() {
  local d="$1" commit="$2"
  mkdir -p "$d/apps/server/tests"
  git -C "$d" init -q
  git -C "$d" config user.email t@example.com
  git -C "$d" config user.name Test
  if [ "$commit" = yes ]; then printf '%s\n' "$SNAP_BASE" > "$d/$REL"
  else printf 'placeholder\n' > "$d/README"; fi
  git -C "$d" add -A
  git -C "$d" commit -qm base
  printf '%s\n' "$SNAP_HEAD" > "$d/$REL"
}

# run_case <name> <expect-rc> <expect-substring> -- <args...>
# FAKE_RC and PATH come from the caller's environment.
run_case() {
  local name="$1" want_rc="$2" want="$3"; shift 3; [ "$1" = "--" ] && shift
  local out rc=0
  out=$(bash "$CHECK" "$@" 2>&1) || rc=$?
  if [ "$rc" != "$want_rc" ]; then
    bad "$name: rc=$rc (expected $want_rc)"; printf '%s\n' "$out" | sed 's/^/       /'; return
  fi
  if [ -n "$want" ] && ! grep -qF -- "$want" <<<"$out"; then
    bad "$name: output does not mention '$want'"; printf '%s\n' "$out" | sed 's/^/       /'; return
  fi
  ok "$name"
}

# The real binary, found before the fake shadows it: the exception file below is
# only as exact as oasdiff's own matcher, which no fake can stand in for.
REAL_OASDIFF=$(command -v oasdiff 2>/dev/null || true)
export PATH="$FAKE:$PATH"

# ── oasdiff reports a breaking change -> the gate is red and says so ─────────
REPO="$WORK/r1"; fixture "$REPO" yes
FAKE_RC=1 run_case "breaking oasdiff -> exit 1" 1 "::error::" -- server --base HEAD --root "$REPO"

# The comparison must be base-ref against working tree, not tree against tree.
LAST=$(grep -v '^base-operand:' "$FAKE_LOG" | tail -1)
case "$LAST" in
  *"--fail-on ERR"*"--format text"*) ok "oasdiff called with --fail-on ERR --format text" ;;
  *) bad "unexpected oasdiff arguments: $LAST" ;;
esac
case "$LAST" in
  *"--severity-levels"*oasdiff-severity.levels*) ok "the narrowing exception is handed to oasdiff" ;;
  *) bad "no --severity-levels in the call: $LAST" ;;
esac
case "$LAST" in
  *"--err-ignore"*oasdiff-err-ignore.txt*) ok "the named ERR exceptions are handed to oasdiff" ;;
  *) bad "no --err-ignore in the call: $LAST" ;;
esac
case "$LAST" in
  "breaking "*" $REL "*|"breaking "*" $REL") ok "second operand is the working-tree snapshot" ;;
  *) bad "working-tree snapshot is not the second operand: $LAST" ;;
esac
# And the FIRST operand really carries the base ref's content, not the working
# tree's. Without this the case above passes for `oasdiff breaking $REL $REL`.
if grep -qF "base-operand: $SNAP_BASE" "$FAKE_LOG"; then
  ok "first operand carries the base ref's snapshot"
else
  bad "first operand is not the base ref's snapshot: $(grep '^base-operand:' "$FAKE_LOG" | tail -1)"
fi

# ── oasdiff is happy -> green ────────────────────────────────────────────────
REPO="$WORK/r2"; fixture "$REPO" yes
FAKE_RC=0 run_case "compatible oasdiff -> exit 0" 0 "no breaking changes" -- server --base HEAD --root "$REPO"

# ── no oasdiff on PATH -> 75, never a silent pass ────────────────────────────
REPO="$WORK/r3"; fixture "$REPO" yes
EMPTY="$WORK/emptybin"; mkdir -p "$EMPTY"
OLD_PATH="$PATH"; PATH="$EMPTY:/usr/bin:/bin"
run_case "missing oasdiff -> exit 75 (SKIP)" 75 "not installed" -- server --base HEAD --root "$REPO"
PATH="$OLD_PATH"

# ── base ref carries no snapshot yet -> there is no contract to break ────────
REPO="$WORK/r4"; fixture "$REPO" no
FAKE_RC=1 run_case "absent base snapshot -> exit 0" 0 "nothing to compare" -- server --base HEAD --root "$REPO"

# ── a base snapshot that is not an OpenAPI document is a setup error ─────────
# oasdiff answers "no breaking changes" and exits 0 for an unparsable base, even
# when the revision removed a path — the gate would go green on a broken baseline.
REPO="$WORK/r4b"; fixture "$REPO" yes
git -C "$REPO" rm -q --cached "$REL" >/dev/null
printf 'not json at all\n' > "$REPO/$REL"
git -C "$REPO" add "$REL" && git -C "$REPO" commit -qm garbage
printf '%s\n' "$SNAP_HEAD" > "$REPO/$REL"
FAKE_RC=0 run_case "unparsable base snapshot -> exit 2" 2 "not an OpenAPI document" -- server --base HEAD --root "$REPO"

# ── usage errors ─────────────────────────────────────────────────────────────
REPO="$WORK/r5"; fixture "$REPO" yes
run_case "missing component -> exit 2" 2 "needs a component" -- --root "$REPO"
run_case "unknown component -> exit 2" 2 "unknown component" -- gateway --root "$REPO"
run_case "--base without a ref -> exit 2" 2 "needs a ref" -- server --root "$REPO" --base

# A base ref that is not in the checkout must NOT read as "nothing to compare":
# a shallow CI clone would otherwise turn the gate green on every PR.
REPO="$WORK/r7"; fixture "$REPO" yes
run_case "unresolvable base ref -> exit 2" 2 "does not resolve" -- server --base origin/nope --root "$REPO"

# A working tree without a snapshot is a setup error, not a skip: exiting 75 here
# would let a deleted snapshot pass the gate as "not verified" rather than red.
REPO="$WORK/r6"; fixture "$REPO" yes; rm -f "$REPO/$REL"
run_case "missing working-tree snapshot -> exit 2" 2 "--update-openapi-snapshot" -- server --base HEAD --root "$REPO"

# ── without the exception file the gate stays strict ─────────────────────────
# The script reads its two files from its own directory, so a copy next to the
# levels file alone is the checkout that lost oasdiff-err-ignore.txt.
NOIGN="$WORK/noignore"; mkdir -p "$NOIGN"
cp "$CHECK" "$HERE/../dev/oasdiff-severity.levels" "$NOIGN/"
REPO="$WORK/r8"; fixture "$REPO" yes
CHECK_SAVED="$CHECK"; CHECK="$NOIGN/openapi-breaking.sh"
FAKE_RC=0 run_case "missing exception file -> a note, no silent pass" 0 "oasdiff-err-ignore.txt is missing" -- server --base HEAD --root "$REPO"
CHECK="$CHECK_SAVED"
LAST=$(grep -v '^base-operand:' "$FAKE_LOG" | tail -1)
case "$LAST" in
  *"--err-ignore"*) bad "--err-ignore passed without the file: $LAST" ;;
  *"--severity-levels"*) ok "without the file: no --err-ignore, the levels still apply" ;;
  *) bad "unexpected oasdiff arguments: $LAST" ;;
esac

# ── called by a relative path from another directory ─────────────────────────
# The script finds both files next to itself. Resolved only after its cd into
# --root, a relative $0 points nowhere: both files read as missing, and the
# gate reports the named exceptions and the two bound WARN as ERR.
REPO="$WORK/r9"; fixture "$REPO" yes
rc=0; out=$(cd "$HERE" && FAKE_RC=0 bash ../dev/openapi-breaking.sh server --base HEAD --root "$REPO" 2>&1) || rc=$?
LAST=$(grep -v '^base-operand:' "$FAKE_LOG" | tail -1)
if [ "$rc" = 0 ] && ! grep -qF "is missing" <<<"$out" \
   && [[ "$LAST" == *"--severity-levels /"*"--err-ignore /"* ]]; then
  ok "relative call from another directory: both files found, by absolute path"
else
  bad "relative call from another directory: rc=$rc, oasdiff got: $LAST"; printf '%s\n' "$out" | sed 's/^/       /'
fi

# ── the severity file itself ─────────────────────────────────
# oasdiff rejects the whole file over one bad line, and it does so at gate time —
# on a box without oasdiff nobody would notice until CI. Its parser takes exactly
# two whitespace-separated fields per line and allows neither comments nor blank
# lines (checker/level.go:42 @v1.32.0), so the format is checked here.
LEVELS="$HERE/../dev/oasdiff-severity.levels"
if [ -r "$LEVELS" ]; then
  awk 'NF!=2 { bad=1; print "  line " NR ": " $0 } END { exit bad?1:0 }' "$LEVELS" >/dev/null \
    && ok "every line has exactly two fields" || bad "a line is not two fields — oasdiff would refuse the file"
  [ -z "$(awk '$2 != "warn"' "$LEVELS")" ] \
    && ok "every rule is lowered to warn, none to none/info" || bad "a rule is set to something other than warn"
  [ "$(cut -d' ' -f1 "$LEVELS" | sort | uniq -d | wc -l)" -eq 0 ] \
    && ok "no rule id appears twice" || bad "a rule id appears twice"
  # The list is deliberately closed: only "a bound was added" is lowered, so a rule
  # that creeps in here later has to be argued for in the ledger, not just added.
  EXPECTED="request-body-exclusive-max-set request-body-exclusive-min-set request-body-max-set request-body-min-set request-parameter-exclusive-max-set request-parameter-exclusive-min-set request-parameter-max-set request-parameter-min-set request-property-exclusive-max-set request-property-exclusive-min-set request-property-max-set request-property-min-set"
  [ "$(cut -d' ' -f1 "$LEVELS" | sort | tr '\n' ' ')" = "$EXPECTED " ] \
    && ok "exactly the twelve narrowing rules, nothing else" \
    || bad "the rule list drifted: $(cut -d' ' -f1 "$LEVELS" | sort | tr '\n' ' ')"
else
  bad "scripts/dev/oasdiff-severity.levels is missing"
fi

# ── the exception file itself ────────────────────────────────────────────────
# oasdiff matches the WHOLE line, reason included: a finding is dropped when the
# line contains its text (strings.Contains), and the path it compares exactly is
# the line's first field starting with "/" (checker/ignore.go,
# api_change.go:131 @v1.32.0). So this holds two things. The file, byte for byte,
# is the list below — date, roadmap id, reason and finding text of all
# one hundred and twelve lines (Kevin 2026-10-17, 2026-10-21, 2026-11-07, 2026-11-19, 2026-11-28, 2026-11-30,
# 2026-12-07, 2026-12-08, 2026-12-10, 2026-12-18, 2026-12-22, 2026-12-23); a further
# exception is Kevin's call and
# changes the list. And every line, the next one too, has the form <date> <R-id>
# <reason>: <METHOD> <path> <text>, its reason only letters, digits, blanks and
# hyphens: no backtick and no quote, so no finding text can hide in it, and no
# slash, so the path stays the field after the method. The rules:
# docs/developer/cicd.html.
IGNORE="$HERE/../dev/oasdiff-err-ignore.txt"
if [ -r "$IGNORE" ]; then
  # LC_ALL=C: under de_DE a bracket range like [0-9] matches more than ASCII digits.
  BAD_LINES=$(LC_ALL=C grep -nvE '^[0-9]{4}-[0-9]{2}-[0-9]{2} R-[0-9]{4} [A-Za-z0-9 -]+: (GET|PUT|POST|PATCH|DELETE) /[^ ]+ [^ ].*$' "$IGNORE")
  [ -z "$BAD_LINES" ] && ok "every line is <date> <R-id> <reason>: <METHOD> <path> <oasdiff text>, the reason plain" \
    || bad "lines off the format: $BAD_LINES"
  [ -z "$(sort "$IGNORE" | uniq -d)" ] && ok "no line appears twice" || bad "a line appears twice"
  EXPECTED_IGNORE=$(cat <<'EXPECTED_EXCEPTIONS'
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `bind_port` request property's max was decreased to `65535.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `bind_port` request property's min was increased to `1.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `dashboard_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `dashboard_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `vhost_https_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `vhost_https_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-10-17 R-0411 tighter port bounds: POST /api/frp/server-config the `max_ports_per_client/anyOf[subschema #1]/` request property's min was increased to `0.00`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} request property `bind_port` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} the `dashboard_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} the `dashboard_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} the `vhost_https_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} the `vhost_https_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-10-17 R-0411 tighter port bounds: PUT /api/frp/server-config/{config_id} the `max_ports_per_client/anyOf[subschema #1]/` request property's min was increased to `0.00`
2026-10-21 R-0533 tighter visitor port bounds: POST /api/frp/tunnels the `visitor_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-21 R-0533 tighter visitor port bounds: POST /api/frp/tunnels the `visitor_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-10-21 R-0533 tighter visitor port bounds: PUT /api/frp/tunnels/{tunnel_id} the `visitor_port/anyOf[subschema #1]/` request property's max was decreased to `65535.00`
2026-10-21 R-0533 tighter visitor port bounds: PUT /api/frp/tunnels/{tunnel_id} the `visitor_port/anyOf[subschema #1]/` request property's min was increased to `1.00`
2026-11-07 R-1080 new notification channels: GET /api/notifications/incidents/{incident_id} added the new `ntfy` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: GET /api/notifications/incidents/{incident_id} added the new `webhook` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/notes added the new `ntfy` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/notes added the new `webhook` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/reopen added the new `ntfy` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/reopen added the new `webhook` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/resolve added the new `ntfy` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 new notification channels: POST /api/notifications/incidents/{incident_id}/resolve added the new `webhook` enum value to the `channels/items/` response property for the response status `200`
2026-11-07 R-1080 channel matrix replaces the subscription flags: GET /api/users/me/notification-prefs removed the required property `subscriptions/items/channelEmail` from the response with the `200` status
2026-11-07 R-1080 channel matrix replaces the subscription flags: GET /api/users/me/notification-prefs removed the required property `subscriptions/items/channelTelegram` from the response with the `200` status
2026-11-07 R-1080 channel matrix replaces the subscription flags: PUT /api/users/me/notification-prefs removed the required property `subscriptions/items/channelEmail` from the response with the `200` status
2026-11-07 R-1080 channel matrix replaces the subscription flags: PUT /api/users/me/notification-prefs removed the required property `subscriptions/items/channelTelegram` from the response with the `200` status
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers added the new `freebsd` enum value to the `items/osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers added the new `linux` enum value to the `items/osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers added the new `opnsense` enum value to the `items/osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers added the new `other` enum value to the `items/osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers added the new `windows` enum value to the `items/osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers request property `os_type/anyOf[subschema #1]/` was restricted to a list of enum values
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers added the new `freebsd` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `201`
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers added the new `linux` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `201`
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers added the new `opnsense` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `201`
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers added the new `other` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `201`
2026-11-19 R-1594 platform field replaces free text OS type: POST /api/servers added the new `windows` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `201`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers/{server_id} added the new `freebsd` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers/{server_id} added the new `linux` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers/{server_id} added the new `opnsense` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers/{server_id} added the new `other` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: GET /api/servers/{server_id} added the new `windows` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} request property `os_type/anyOf[subschema #1]/` was restricted to a list of enum values
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} added the new `freebsd` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} added the new `linux` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} added the new `opnsense` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} added the new `other` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1594 platform field replaces free text OS type: PUT /api/servers/{server_id} added the new `windows` enum value to the `osType/anyOf[subschema #1]/` response property for the response status `200`
2026-11-19 R-1612 provisioning token over stdin: GET /api/provisioning/platforms added the new `tokenStdin` enum value to the `platforms/items/commands/items/args/items/value` response property for the response status `200`
2026-11-28 R-1792 bounded server id: POST /alerts the `match_server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: PUT /alerts/{rule_id} the `match_server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: POST /checks the `server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: PUT /checks/{check_id} the `server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1827 bounded rule value list and rule texts up to 1024 chars: PUT /checks/{check_id}/rules removed `subschema #4, subschema #5` from the `overrides/additionalProperties/value` request property `anyOf` list
2026-11-28 R-1792 bounded scope value: POST /exceptions the `scope_value/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded scope value: PUT /exceptions/{exception_id} the `scope_value/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: POST /maintenance the `server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: PUT /maintenance/{maintenance_id} the `server_id/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-11-28 R-1792 bounded server id: POST /templates/{template_id}/assign the `server_id` request property's maxLength was set to `255`
2026-11-30 R-1852 bounded host name: POST /templates/{template_id}/assign the `hostname` request property's maxLength was set to `255`
2026-11-30 R-1852 bounded server name: POST /templates/{template_id}/assign the `server_name` request property's maxLength was set to `255`
2026-12-07 R-1908 review reason condition gone: GET /exceptions added the new `condition_gone` enum value to the `items/reviewReason/anyOf[subschema #1]/` response property for the response status `200`
2026-12-07 R-1908 review reason condition gone: POST /exceptions added the new `condition_gone` enum value to the `reviewReason/anyOf[subschema #1]/` response property for the response status `201`
2026-12-07 R-1908 review reason condition gone: PUT /exceptions/{exception_id} added the new `condition_gone` enum value to the `reviewReason/anyOf[subschema #1]/` response property for the response status `200`
2026-12-07 R-1908 review reason condition gone: POST /exceptions/{exception_id}/review added the new `condition_gone` enum value to the `reviewReason/anyOf[subschema #1]/` response property for the response status `200`
2026-12-08 R-1894 bounded check id: GET /objects/history for the `query` request parameter `check_id`, the maxLength was set to `255`
2026-12-08 R-1894 bounded object key: GET /objects/history for the `query` request parameter `key`, the maxLength was set to `200`
2026-12-10 R-1946 bounded email: PUT /api/users/me/notification-prefs the `email/anyOf[subschema #1]/` request property's maxLength was set to `254`
2026-12-10 R-1946 bounded telegram chat: PUT /api/users/me/notification-prefs the `telegram_chat_id/anyOf[subschema #1]/` request property's maxLength was set to `33`
2026-12-10 R-1946 bounded telegram chat: PUT /api/users/me/notification-prefs added the pattern `^(-?[0-9]{1,20}|@[A-Za-z0-9_]{5,32})?$` to the request property `telegram_chat_id/anyOf[subschema #1]/`
2026-12-10 R-1950 bounded rule list: PUT /api/users/me/notification-prefs the `subscriptions` request property's maxItems was set to `50`
2026-12-10 R-1950 bounded rule categories: PUT /api/users/me/notification-prefs the `subscriptions/items/categories/anyOf[subschema #1]/` request property's maxItems was set to `32`
2026-12-10 R-1950 bounded rule categories: PUT /api/users/me/notification-prefs the `subscriptions/items/categories/anyOf[subschema #1]/items/` request property's maxLength was set to `64`
2026-12-10 R-1950 bounded rule categories: PUT /api/users/me/notification-prefs the `subscriptions/items/categories/anyOf[subschema #1]/items/` request property's minLength was set to `1`
2026-12-18 R-2125 bounded hook fields: POST /api/hooks the `description/anyOf[subschema #1]/` request property's maxLength was set to `2000`
2026-12-18 R-2125 bounded hook fields: POST /api/hooks the `name` request property's maxLength was set to `200`
2026-12-18 R-2125 bounded hook fields: POST /api/hooks the `script` request property's maxLength was set to `262144`
2026-12-18 R-2125 bounded hook fields: PUT /api/hooks/{hook_id} the `description/anyOf[subschema #1]/` request property's maxLength was set to `2000`
2026-12-18 R-2125 bounded hook fields: PUT /api/hooks/{hook_id} the `name/anyOf[subschema #1]/` request property's maxLength was set to `200`
2026-12-18 R-2125 bounded hook fields: PUT /api/hooks/{hook_id} the `script/anyOf[subschema #1]/` request property's maxLength was set to `262144`
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/server-config/{config_id} request property `name` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/server-config/{config_id} request property `server_addr` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-12-22 R-1997 null and protocol enum refused: POST /api/frp/tunnels request property `protocol` was restricted to a list of enum values
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/tunnels/{tunnel_id} request property `protocol` was restricted to a list of enum values
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/tunnels/{tunnel_id} request property `tunnel_type` was restricted to a list of enum values
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/tunnels/{tunnel_id} request property `local_ip` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/tunnels/{tunnel_id} request property `protocol` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-12-22 R-1997 null and protocol enum refused: PUT /api/frp/tunnels/{tunnel_id} request property `tunnel_type` list-of-types was narrowed by removing types `null` from media type `application/json`
2026-12-23 R-1991 bounded request fields: POST /api/ansible/playbooks the `content` request property's maxLength was set to `1000000`
2026-12-23 R-1991 bounded request fields: POST /api/ansible/playbooks the `description/anyOf[subschema #1]/` request property's maxLength was set to `2000`
2026-12-23 R-1991 bounded request fields: POST /api/ansible/playbooks the `name` request property's maxLength was set to `255`
2026-12-23 R-1991 bounded request fields: POST /api/api-keys the `name` request property's maxLength was set to `100`
2026-12-23 R-1991 bounded request fields: POST /api/api-keys the `name` request property's minLength was set to `1`
2026-12-23 R-1991 bounded connection fields: POST /api/connections/import the `connections` request property's maxItems was set to `5000`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `domain/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `host/anyOf[subschema #1]/` request property's maxLength was set to `253`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `notes/anyOf[subschema #1]/` request property's maxLength was set to `10000`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `tags/anyOf[subschema #1]/items/` request property's maxLength was set to `50`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `tags/anyOf[subschema #1]/` request property's maxItems was set to `50`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `url/anyOf[subschema #1]/` request property's maxLength was set to `2048`
2026-12-23 R-1991 bounded connection fields: POST /api/connections the `username/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-12-23 R-1991 bounded request fields: POST /api/servers the `notes/anyOf[subschema #1]/` request property's maxLength was set to `10000`
2026-12-23 R-1991 bounded request fields: POST /api/users the `server_ids/items/` request property's maxLength was set to `64`
2026-12-23 R-1991 bounded request fields: POST /api/users the `server_ids` request property's maxItems was set to `10000`
2026-12-23 R-1991 bounded request fields: PUT /api/ansible/playbooks/{playbook_id} the `content/anyOf[subschema #1]/` request property's maxLength was set to `1000000`
2026-12-23 R-1991 bounded request fields: PUT /api/ansible/playbooks/{playbook_id} the `description/anyOf[subschema #1]/` request property's maxLength was set to `2000`
2026-12-23 R-1991 bounded request fields: PUT /api/ansible/playbooks/{playbook_id} the `name/anyOf[subschema #1]/` request property's maxLength was set to `255`
2026-12-23 R-1991 bounded request fields: PUT /api/users/{user_id} the `server_ids/anyOf[subschema #1]/items/` request property's maxLength was set to `64`
2026-12-23 R-1991 bounded request fields: PUT /api/users/{user_id} the `server_ids/anyOf[subschema #1]/` request property's maxItems was set to `10000`
EXPECTED_EXCEPTIONS
)
  # diff against the file itself, not a $(…) copy of it: that would drop
  # trailing blank lines, and the comparison must see every byte. Its exit code
  # decides, not an empty output: a diff that could not run prints nothing too.
  DRIFT_RC=0; DRIFT=$(diff <(printf '%s\n' "$EXPECTED_IGNORE") "$IGNORE" 2>&1) || DRIFT_RC=$?
  [ "$DRIFT_RC" = 0 ] && ok "the file is exactly the one hundred and twelve expected lines, reasons included" \
    || bad "the exception file drifted from the expected lines (diff rc=$DRIFT_RC): $DRIFT"
  # oasdiff checks no path for a component or a security change: a line with the
  # word "components" or "security" could match one of those by its text alone.
  WORDS=$(grep -niE 'components|security' "$IGNORE")
  [ -z "$WORDS" ] && ok "no line names components or security" || bad "a line names components or security: $WORDS"
else
  bad "scripts/dev/oasdiff-err-ignore.txt is missing"
fi

# ── the exceptions against the real oasdiff ──────────────────────────────────
# A line drops an ERR finding when its first "/" field equals the finding's path,
# it contains "<method> <path>", and it contains the finding's whole text, value
# included — all case-insensitive (checker/api_change.go:131 @v1.32.0). The base
# carries the FRP request bodies with the INTEGER bounds IntColumn published, the
# head the narrowed ones, as in the server snapshot: the same seventeen texts.
# Base and head also carry one more port field and one more endpoint, so a case
# can narrow those too.
int_schema() { printf '{"type":"integer","minimum":%s,"maximum":%s}' "$1" "$2"; }
or_null()    { printf '{"anyOf":[%s,{"type":"null"}]}' "$1"; }
# props <name> <schema> [<name> <schema> ...] — the members of a properties object
props() { local sep=""; while [ $# -gt 1 ]; do printf '%s"%s":%s' "$sep" "$1" "$2"; sep=","; shift 2; done; }
body()  { printf '{"requestBody":{"content":{"application/json":{"schema":{"type":"object","properties":{%s}}}}},"responses":{"200":{"description":"ok"}}}' "$1"; }
# frp_spec <post-props> <put-props> <other-endpoint-props> <tunnel-props>
# /api/frp/server is a prefix of /api/frp/server-config: "post /api/frp/server"
# is a substring of every POST line, so only the exact path rule keeps it out.
# The tunnel props go to POST /api/frp/tunnels and PUT /api/frp/tunnels/{tunnel_id}
# alike: both bodies carry the same visitor_port schema in the server snapshot.
frp_spec() {
  printf '{"openapi":"3.1.0","info":{"title":"t","version":"1"},"paths":{'
  printf '"/api/frp/server-config":{"post":%s},' "$(body "$1")"
  printf '"/api/frp/server-config/{config_id}":{"parameters":[{"name":"config_id","in":"path","required":true,"schema":{"type":"string"}}],"put":%s},' "$(body "$2")"
  printf '"/api/frp/server":{"post":%s},' "$(body "$3")"
  printf '"/api/frp/tunnels":{"post":%s},' "$(body "$4")"
  printf '"/api/frp/tunnels/{tunnel_id}":{"parameters":[{"name":"tunnel_id","in":"path","required":true,"schema":{"type":"string"}}],"put":%s}}}\n' "$(body "$4")"
}
WIDE=$(int_schema -2147483648 2147483647)
PORT=$(int_schema 1 65535)
COUNT=$(int_schema 0 2147483647)
BASE_PROPS=$(props bind_port "$WIDE" vhost_http_port "$(or_null "$WIDE")" vhost_https_port "$(or_null "$WIDE")" \
  dashboard_port "$(or_null "$WIDE")" max_ports_per_client "$(or_null "$WIDE")")
BASE_PUT=$(props bind_port "$(or_null "$WIDE")" vhost_http_port "$(or_null "$WIDE")" vhost_https_port "$(or_null "$WIDE")" \
  dashboard_port "$(or_null "$WIDE")" max_ports_per_client "$(or_null "$WIDE")")
OTHER_WIDE=$(props bind_port "$WIDE")
# head_props <bind_port schema> <vhost_http_port schema>
head_props() {
  props bind_port "$1" vhost_http_port "$2" vhost_https_port "$(or_null "$PORT")" \
    dashboard_port "$(or_null "$PORT")" max_ports_per_client "$(or_null "$COUNT")"
}
TUNNEL_WIDE=$(props visitor_port "$(or_null "$WIDE")")
TUNNEL_PORT=$(props visitor_port "$(or_null "$PORT")")
FRP_BASE=$(frp_spec "$BASE_PROPS" "$BASE_PUT" "$OTHER_WIDE" "$TUNNEL_WIDE")
FRP_HEAD=$(frp_spec "$(head_props "$PORT" "$(or_null "$WIDE")")" "$(head_props "$PORT" "$(or_null "$WIDE")")" "$OTHER_WIDE" "$TUNNEL_PORT")

# notify_spec <channel enum> <required of a subscription> <its properties> — the
# routes of the R-1080 findings: an incident's channels (GET and three POST) and
# the subscriptions in the prefs response (GET and PUT); JSON arguments.
IID='"parameters":[{"name":"incident_id","in":"path","required":true,"schema":{"type":"integer"}}]'
ok200() { printf '{"responses":{"200":{"description":"ok","content":{"application/json":{"schema":%s}}}}}' "$1"; }
notify_spec() {
  local inc prefs
  inc=$(ok200 "$(printf '{"type":"object","properties":{"channels":{"type":"array","items":{"type":"string","enum":%s}}}}' "$1")")
  prefs=$(ok200 "$(printf '{"type":"object","properties":{"subscriptions":{"type":"array","items":{"type":"object","required":%s,"properties":%s}}}}' "$2" "$3")")
  printf '{"openapi":"3.1.0","info":{"title":"t","version":"1"},"paths":{'
  printf '"/api/notifications/incidents/{incident_id}":{%s,"get":%s},' "$IID" "$inc"
  local action
  for action in notes reopen resolve; do
    printf '"/api/notifications/incidents/{incident_id}/%s":{%s,"post":%s},' "$action" "$IID" "$inc"
  done
  printf '"/api/users/me/notification-prefs":{"get":%s,"put":%s}}}\n' "$prefs" "$prefs"
}
PREFS_HEAD_REQUIRED='["severity"]'
PREFS_HEAD_PROPS='{"severity":{"type":"string"}}'
NOTIFY_BASE=$(notify_spec '["email","telegram"]' '["severity","channelEmail","channelTelegram"]' \
  '{"severity":{"type":"string"},"channelEmail":{"type":"boolean"},"channelTelegram":{"type":"boolean"}}')
NOTIFY_HEAD=$(notify_spec '["email","telegram","ntfy","webhook"]' "$PREFS_HEAD_REQUIRED" "$PREFS_HEAD_PROPS")

# servers_spec <osType schema> <more properties of GET /api/servers/{server_id}>
# — the routes of the R-1594 findings: osType in the responses of the list, the
# create, the read and the update, os_type in the bodies of create and update.
SRV_ID='"parameters":[{"name":"server_id","in":"path","required":true,"schema":{"type":"string"}}]'
srv_req()  { printf '"requestBody":{"content":{"application/json":{"schema":{"type":"object","properties":{"os_type":%s}}}}}' "$1"; }
srv_resp() { printf '"responses":{"%s":{"description":"ok","content":{"application/json":{"schema":%s}}}}' "$1" "$2"; }
servers_spec() {
  local one many read
  one=$(printf '{"type":"object","properties":{"osType":%s}}' "$1")
  read=$(printf '{"type":"object","properties":{"osType":%s%s}}' "$1" "$2")
  many=$(printf '{"type":"array","items":%s}' "$one")
  printf '{"openapi":"3.1.0","info":{"title":"t","version":"1"},"paths":{'
  printf '"/api/servers":{"get":{%s},"post":{%s,%s}},' "$(srv_resp 200 "$many")" "$(srv_req "$1")" "$(srv_resp 201 "$one")"
  printf '"/api/servers/{server_id}":{%s,"get":{%s},"put":{%s,%s}}}}\n' "$SRV_ID" "$(srv_resp 200 "$read")" "$(srv_req "$1")" "$(srv_resp 200 "$one")"
}
# platform <enum JSON or empty> — a nullable string, with the values when given
platform() { printf '{"anyOf":[{"type":"string"%s},{"type":"null"}]}' "${1:+,\"enum\":$1}"; }
PLATFORMS='["linux","windows","freebsd","opnsense","other"]'
SERVERS_BASE=$(servers_spec "$(platform '')" ",\"osFamily\":$(platform '')")

# provisioning_spec <value enum> <more properties of an argument> — the route of
# the R-1612 finding: the value type of a command argument in the catalog.
provisioning_spec() {
  local arg
  arg=$(printf '{"type":"object","properties":{"value":{"type":"string","enum":%s}%s}}' "$1" "$2")
  printf '{"openapi":"3.1.0","info":{"title":"t","version":"1"},"paths":{'
  printf '"/api/provisioning/platforms":{"get":%s}}}\n' "$(ok200 "$(printf '{"type":"object","properties":{"platforms":{"type":"array","items":{"type":"object","properties":{"commands":{"type":"array","items":{"type":"object","properties":{"args":{"type":"array","items":%s}}}}}}}}}' "$arg")")"
}
ARG_VALUES='"serverUrl","serverId","caFp","token","flag","insecure"'
PROVISIONING_BASE=$(provisioning_spec "[$ARG_VALUES]" ',"kind":{"type":"string","enum":["a"]}')

# frp_fixture <dir> <head-spec> — fixture() with the FRP base and this head
# (bash locals are visible to the functions this one calls)
frp_fixture() { local SNAP_BASE="$FRP_BASE" SNAP_HEAD="$2"; fixture "$1" yes; }
# notify_fixture <dir> <head-spec> — the same with the R-1080 base
notify_fixture() { local SNAP_BASE="$NOTIFY_BASE" SNAP_HEAD="$2"; fixture "$1" yes; }
# servers_fixture <dir> <head-spec> — the same with the R-1594 base
servers_fixture() { local SNAP_BASE="$SERVERS_BASE" SNAP_HEAD="$2"; fixture "$1" yes; }
# provisioning_fixture <dir> <head-spec> — the same with the R-1612 base
provisioning_fixture() { local SNAP_BASE="$PROVISIONING_BASE" SNAP_HEAD="$2"; fixture "$1" yes; }

# The ERR findings of a gate run, one per line: "in API <METHOD> <path> | <text>".
errs_of() {
  awk '/^error\t/ { n = 2; next }
       n == 2 { api = $0; n = 1; next }
       n == 1 { sub(/^\t+/, "", api); sub(/^\t+/, ""); print api " | " $0; n = 0 }' <<<"$1"
}

# real_case <name> <expect-rc> <expect-errors> <every-error-mentions> -- <script> <args...>
# RUN_DIR (optional) is the directory the script is started from.
real_case() {
  local name="$1" want_rc="$2" want_n="$3" want="$4"; shift 4; [ "$1" = "--" ] && shift
  local out rc=0 errs n stray
  out=$(cd "${RUN_DIR:-.}" && PATH="$REALBIN:$PATH" bash "$@" 2>&1) || rc=$?
  errs=$(errs_of "$out"); n=$(grep -c . <<<"$errs")
  stray=$(grep -vF -- "$want" <<<"$errs")
  if [ "$rc" != "$want_rc" ] || [ "$n" != "$want_n" ] || [ -n "$stray" ]; then
    bad "$name: rc=$rc errors=$n (expected rc=$want_rc errors=$want_n, each naming '$want')"
    printf '%s\n' "$out" | sed 's/^/       /'; return
  fi
  ok "$name"
}

REAL_SKIPPED=0
if [ -n "$REAL_OASDIFF" ]; then
  REALBIN="$WORK/realbin"; mkdir -p "$REALBIN"; ln -s "$REAL_OASDIFF" "$REALBIN/oasdiff"
  echo "  (real $("$REAL_OASDIFF" --version 2>&1 | head -1))"

  REPO="$WORK/f1"; frp_fixture "$REPO" "$FRP_HEAD"
  real_case "no exception file: all seventeen are ERR" 1 17 "/api/frp/" \
    -- "$NOIGN/openapi-breaking.sh" server --base HEAD --root "$REPO"
  real_case "with the file: the seventeen pass" 0 0 "" \
    -- "$CHECK" server --base HEAD --root "$REPO"
  # The same by a relative path from another directory: none, not nineteen.
  RUN_DIR="$HERE" real_case "relative call from another directory: the seventeen pass" 0 0 "" \
    -- ../dev/openapi-breaking.sh server --base HEAD --root "$REPO"

  # Same endpoint, another port field, the very same bounds: the field name binds.
  REPO="$WORK/f2"
  frp_fixture "$REPO" "$(frp_spec "$(head_props "$PORT" "$(or_null "$PORT")")" "$(head_props "$PORT" "$(or_null "$WIDE")")" "$OTHER_WIDE" "$TUNNEL_PORT")"
  real_case "another field at POST /api/frp/server-config stays ERR" 1 2 "in API POST /api/frp/server-config | the \`vhost_http_port/anyOf[subschema #1]/\`" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # Another endpoint, the same field and bounds, so the very same text.
  REPO="$WORK/f3"
  frp_fixture "$REPO" "$(frp_spec "$(head_props "$PORT" "$(or_null "$WIDE")")" "$(head_props "$PORT" "$(or_null "$WIDE")")" "$(props bind_port "$PORT")" "$TUNNEL_PORT")"
  real_case "the same change at another endpoint stays ERR" 1 2 "in API POST /api/frp/server | the \`bind_port\`" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # The same field, narrowed further: the value is part of the text.
  REPO="$WORK/f4"
  frp_fixture "$REPO" "$(frp_spec "$(head_props "$(int_schema 1 1024)" "$(or_null "$WIDE")")" "$(head_props "$PORT" "$(or_null "$WIDE")")" "$OTHER_WIDE" "$TUNNEL_PORT")"
  real_case "a tighter bound on the same field stays ERR" 1 1 "the \`bind_port\` request property's max was decreased to \`1024.00\`" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # visitor_port with the minimum 0, not 1: the two min findings stay ERR, at
  # both tunnel endpoints; the max to 65535 is still the named one.
  REPO="$WORK/f5"
  frp_fixture "$REPO" "$(frp_spec "$(head_props "$PORT" "$(or_null "$WIDE")")" "$(head_props "$PORT" "$(or_null "$WIDE")")" "$OTHER_WIDE" "$(props visitor_port "$(or_null "$(int_schema 0 65535)")")")"
  real_case "visitor_port with the minimum 0 stays ERR" 1 2 "the \`visitor_port/anyOf[subschema #1]/\` request property's min was increased to \`0.00\`" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # The channel contract of R-1080: ntfy and webhook join the channels of an
  # incident (four routes), and the matrix takes the place of the subscription
  # flags channelEmail and channelTelegram (GET and PUT of the prefs). Base and
  # head as in the server snapshot before and after: the same twelve texts.
  REPO="$WORK/n1"; notify_fixture "$REPO" "$NOTIFY_HEAD"
  real_case "no exception file: the twelve of R-1080 are ERR" 1 12 "/api/" \
    -- "$NOIGN/openapi-breaking.sh" server --base HEAD --root "$REPO"
  real_case "with the file: the twelve of R-1080 pass" 0 0 "" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # A further channel is a new change: its value stays ERR at every route.
  REPO="$WORK/n2"
  notify_fixture "$REPO" "$(notify_spec '["email","telegram","ntfy","webhook","sms"]' "$PREFS_HEAD_REQUIRED" "$PREFS_HEAD_PROPS")"
  real_case "a further channel value stays ERR" 1 4 "added the new \`sms\` enum value" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # The platform field of R-1594: os_type takes only the five platforms, and
  # osType answers with them, at four routes. The same twenty-two texts.
  REPO="$WORK/s1"
  servers_fixture "$REPO" "$(servers_spec "$(platform "$PLATFORMS")" ",\"osFamily\":$(platform '')")"
  real_case "no exception file: the twenty-two of R-1594 are ERR" 1 22 "/api/servers" \
    -- "$NOIGN/openapi-breaking.sh" server --base HEAD --root "$REPO"
  real_case "with the file: the twenty-two of R-1594 pass" 0 0 "" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # A sixth platform is a new change: its value stays ERR at every response.
  REPO="$WORK/s2"
  servers_fixture "$REPO" "$(servers_spec "$(platform '["linux","windows","freebsd","opnsense","other","plan9"]')" ",\"osFamily\":$(platform '')")"
  real_case "a further platform value stays ERR" 1 4 "added the new \`plan9\` enum value" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # The same values on another field of the same route: the field name binds.
  REPO="$WORK/s3"
  servers_fixture "$REPO" "$(servers_spec "$(platform "$PLATFORMS")" ",\"osFamily\":$(platform "$PLATFORMS")")"
  real_case "the platform values on another field stay ERR" 1 5 "in API GET /api/servers/{server_id} | added the new" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # The token over stdin of R-1612: the value type tokenStdin joins the
  # arguments of a catalog command. The same text as in the server snapshot.
  REPO="$WORK/p1"
  provisioning_fixture "$REPO" "$(provisioning_spec "[$ARG_VALUES,\"tokenStdin\"]" ',"kind":{"type":"string","enum":["a"]}')"
  real_case "no exception file: the one of R-1612 is ERR" 1 1 "added the new \`tokenStdin\` enum value" \
    -- "$NOIGN/openapi-breaking.sh" server --base HEAD --root "$REPO"
  real_case "with the file: the one of R-1612 passes" 0 0 "" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # A further value type is a new change and stays ERR.
  REPO="$WORK/p2"
  provisioning_fixture "$REPO" "$(provisioning_spec "[$ARG_VALUES,\"tokenStdin\",\"tokenFile\"]" ',"kind":{"type":"string","enum":["a"]}')"
  real_case "a further value type stays ERR" 1 1 "added the new \`tokenFile\` enum value" \
    -- "$CHECK" server --base HEAD --root "$REPO"

  # tokenStdin on another field of the argument: the field name binds.
  REPO="$WORK/p3"
  provisioning_fixture "$REPO" "$(provisioning_spec "[$ARG_VALUES]" ',"kind":{"type":"string","enum":["a","tokenStdin"]}')"
  real_case "tokenStdin on another field stays ERR" 1 1 "added the new \`tokenStdin\` enum value to the \`platforms/items/commands/items/args/items/kind\`" \
    -- "$CHECK" server --base HEAD --root "$REPO"
else
  echo "  SKIP: oasdiff not installed — the exceptions are not checked against its matcher"
  REAL_SKIPPED=1
fi

echo "openapi_breaking_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ] || exit 1
# Not run against the real matcher is not verified.
[ "$REAL_SKIPPED" = 0 ] || exit 75
