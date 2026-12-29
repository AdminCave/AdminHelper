#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# ledger_test.sh — hermetic test for scripts/dev/ledger.sh.
#
# The ledger is the only truth about progress, so the verbs that write it are
# checked against a FIXTURE ledger in a throwaway checkout: ledger.sh resolves
# its root from its own location, so a copy under $WORK/tree behaves exactly
# like the real one while the developer's tasks/ stays untouched.
#
# Run: bash scripts/tests/ledger_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)

PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }
# Under pipefail `producer | grep -q` reads grep's early exit as the producer's SIGPIPE (141) and
# the match as no match; the negated assertions below would then pass for the wrong reason.
has() { grep -q -- "$1" <<<"$2"; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

TREE="$WORK/tree"
mkdir -p "$TREE/scripts/dev" "$TREE/tasks"
cp "$REPO_ROOT/scripts/dev/ledger.sh" "$TREE/scripts/dev/ledger.sh"
LEDGER_SH="$TREE/scripts/dev/ledger.sh"
FIX="$TREE/tasks/fixture.md"

fresh_fixture() {
  cat > "$FIX" <<'MD'
# Fixture — Task-Ledger
Status: aktiv · Branch: feature/fixture · Commit-Granularität: pro Task · Review: pro Task
Spec: docs/features/fixture.md

## A — ein Abschnitt

### T1 — erste Aufgabe  [ ]
Komponente: scripts · Dateien: scripts/dev/a.sh, scripts/tests/a_test.sh
Änderung: irgendwas Kleines
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine

### T2 — zweite Aufgabe  [ ]
Komponente: server · Dateien: apps/server/app/x.py
Änderung: noch etwas
Verify: DATABASE_URL=postgres:// pytest -q
Doku: keine

### T11 — eine mit Präfix-Kennung  [ ]
Komponente: scripts · Dateien: scripts/dev/eleven.sh
Änderung: darf von T1 nie getroffen werden
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine

### T3 — eine ohne Komponente  [ ]
Änderung: Handarbeit, keine Dateien
Verify: keines

## Abschluss
- nichts weiter
MD
}
fresh_fixture

l() { OUT=$(bash "$LEDGER_SH" "$@" 2>&1); rc=$?; }
head_of() { grep -m1 -E "^###[[:space:]]+$1([[:space:]]|\$)" "$FIX"; }
section_of() { awk -v id="$1" '
  $0 ~ "^###[ \t]+" id "([ \t]|$)" { s = 1 }
  s && NR > 1 && $0 ~ /^###[ \t]/ && $0 !~ "^###[ \t]+" id "([ \t]|$)" { s = 0 }
  s { print }' "$FIX"; }

# ══ argument handling ═════════════════════════════════════════════════════════
echo "── arguments ──"
l
[ $rc -eq 2 ] && grep -q "needs a verb" <<<"$OUT" && ok "no verb -> exit 2" || bad "bare call: rc=$rc"
l fliegen fixture
[ $rc -eq 2 ] && grep -q "unknown verb" <<<"$OUT" && ok "unknown verb -> exit 2" || bad "unknown verb: rc=$rc"
l start nirgends T1
[ $rc -eq 2 ] && grep -q "no such ledger" <<<"$OUT" && ok "unknown ledger -> exit 2" || bad "unknown ledger: rc=$rc"
l start fixture T99
[ $rc -eq 2 ] && grep -q "no task T99" <<<"$OUT" && ok "unknown task -> exit 2" || bad "unknown task: rc=$rc"
l start tasks/fixture.md T1
[ $rc -eq 0 ] && ok "a ledger may be named by path" || bad "path form: rc=$rc out=$OUT"

# ══ start ═════════════════════════════════════════════════════════════════════
echo "── start ──"
l start fixture T1
[ $rc -eq 0 ] && [ -f "$TREE/.vm/active-task" ] && ok "start writes .vm/active-task" || bad "start: rc=$rc"
IFS=$'\t' read -r a_ledger a_id a_komp a_files < "$TREE/.vm/active-task"
[ "$a_ledger" = "tasks/fixture.md" ] && [ "$a_id" = "T1" ] \
  && ok "it records ledger and id" || bad "active-task: $a_ledger/$a_id"
[ "$a_komp" = "scripts" ] && ok "it records the component" || bad "component: '$a_komp'"
[ "$a_files" = "scripts/dev/a.sh, scripts/tests/a_test.sh" ] \
  && ok "it records the task's file list (what the scope check holds paths against)" \
  || bad "files: '$a_files'"

# ══ mark-done ═════════════════════════════════════════════════════════════════
echo "── mark-done ──"
l mark-done fixture T1
[ $rc -eq 2 ] && grep -q "needs --evidence" <<<"$OUT" \
  && ok "mark-done without evidence is refused" || bad "no-evidence: rc=$rc out=$OUT"
grep -q '^### T1 .*\[ \]' "$FIX" && ok "and the box stays open" || bad "box changed: $(head_of T1)"

l mark-done fixture T1 --evidence "run.sh[quick]: 5 passed, 0 failed, 11 skipped" --note "Kill-Switch" --review "approve (sonnet)"
[ $rc -eq 0 ] && ok "mark-done with evidence" || bad "mark-done: rc=$rc out=$OUT"
[ "$(head_of T1)" = "### T1 — erste Aufgabe  [x] (Kill-Switch)" ] \
  && ok "the heading keeps its title and gets [x] + note" || bad "heading: $(head_of T1)"
section_of T1 | grep -q '^Evidenz: run.sh\[quick\]: 5 passed' \
  && ok "the evidence line is written" || bad "no evidence line: $(section_of T1)"
section_of T1 | grep -q '^Review: approve (sonnet)' && ok "the review line is written" || bad "no review line"
[ "$(section_of T1 | sed -n 2p)" = "Komponente: scripts · Dateien: scripts/dev/a.sh, scripts/tests/a_test.sh" ] \
  && ok "Komponente: stays directly under the heading" || bad "order: $(section_of T1 | sed -n 2p)"
has '^Evidenz:' "$(section_of T2)" && bad "the evidence leaked into the next task" || ok "the next task is untouched"

l mark-done fixture T1 --evidence "run.sh[quick]: 6 passed, 0 failed, 0 skipped" --note "zweiter Lauf"
[ "$(grep -c '^Evidenz:' "$FIX")" = 1 ] && ok "a second mark-done replaces the evidence, never stacks it" \
  || bad "evidence lines: $(grep -c '^Evidenz:' "$FIX")"
grep -q '^Review:' "$FIX" && bad "a mark-done without --review kept the old verdict" \
  || ok "a run without --review leaves no stale verdict"
[ "$(head_of T1)" = "### T1 — erste Aufgabe  [x] (zweiter Lauf)" ] \
  && ok "the note is replaced, not appended" || bad "heading: $(head_of T1)"

# T1 and T11 share a prefix; a marker that bleeds from one into the other would
# corrupt a neighbouring task on every close.
fresh_fixture
l mark-done fixture T1 --evidence "run 1" --note "erste"
[ "$(head_of T11)" = "### T11 — eine mit Präfix-Kennung  [ ]" ] \
  && ok "marking T1 leaves T11 untouched" || bad "T11 hit: $(head_of T11)"
has '^Evidenz:' "$(section_of T11)" && bad "the evidence landed in T11" || ok "T11 got no evidence line"
l mark-done fixture T11 --evidence "run 11"
[ "$(head_of T1)" = "### T1 — erste Aufgabe  [x] (erste)" ] \
  && ok "and marking T11 leaves T1 as it was" || bad "T1 changed: $(head_of T1)"

# Free text reaches awk through the environment, not through -v: awk resolves
# backslash escapes in a -v value, which used to tear the heading apart.
fresh_fixture
l mark-question fixture T1 'siehe C:\neu\tmp — welcher Pfad?'
[ "$(head_of T1)" = '### T1 — erste Aufgabe  [?] (siehe C:\neu\tmp — welcher Pfad?)' ] \
  && ok "backslashes in a question survive verbatim" || bad "escapes: $(head_of T1)"
[ "$(grep -c '^### T1 ' "$FIX")" = 1 ] && ok "and the heading stays one line" || bad "heading was torn apart"
l mark-done fixture T2 --evidence 'pass & fail | 0 skipped \o/' --note 'a & b'
section_of T2 | grep -qF 'Evidenz: pass & fail | 0 skipped \o/' \
  && ok "& and | in evidence are text, not syntax" || bad "evidence: $(section_of T2 | grep Evidenz)"

# ══ mark-skip / mark-question ═════════════════════════════════════════════════
echo "── mark-skip / mark-question ──"
fresh_fixture
l mark-skip fixture T1
[ $rc -eq 2 ] && ok "mark-skip needs a reason" || bad "skip without reason: rc=$rc"
l mark-skip fixture T1 "schon erledigt"
[ "$(head_of T1)" = "### T1 — erste Aufgabe  [~] (schon erledigt)" ] \
  && ok "mark-skip writes [~] and the reason" || bad "skip: $(head_of T1)"
l mark-question fixture T2 "welcher Port?"
[ "$(head_of T2)" = "### T2 — zweite Aufgabe  [?] (welcher Port?)" ] \
  && ok "mark-question writes [?] and the question" || bad "question: $(head_of T2)"

# ══ set-files ═════════════════════════════════════════════════════════════════
echo "── set-files ──"
fresh_fixture
l set-files fixture T1 scripts/tests/run.sh
grep -q '^Komponente: scripts · Dateien: scripts/dev/a.sh, scripts/tests/a_test.sh, scripts/tests/run.sh' "$FIX" \
  && ok "set-files extends the list" || bad "set-files: $(section_of T1 | sed -n 2p)"
l set-files fixture T1 scripts/tests/run.sh
[ "$(grep -c 'scripts/tests/run.sh' "$FIX")" = 1 ] \
  && ok "a path already listed is not added twice" || bad "duplicate path"
l set-files fixture T1
[ $rc -eq 2 ] && ok "set-files without a path -> exit 2" || bad "set-files bare: rc=$rc"
l set-files fixture T3 scripts/dev/x.sh
[ $rc -eq 2 ] && grep -q "no 'Komponente:" <<<"$OUT" \
  && ok "a task without a Komponente: line is refused, not silently ignored" || bad "no-komponente: rc=$rc out=$OUT"
grep -q '^Komponente: server · Dateien: apps/server/app/x.py$' "$FIX" \
  && ok "the other task's list is untouched" || bad "T2 list changed"

# ══ status ════════════════════════════════════════════════════════════════════
echo "── status ──"
l status fixture erledigt
grep -q '^Status: erledigt · Branch: feature/fixture' "$FIX" \
  && ok "status sets the value and keeps the rest of the line" || bad "status: $(sed -n 2p "$FIX")"
l status fixture fertig
[ $rc -eq 2 ] && grep -q "unknown status" <<<"$OUT" && ok "an unknown status is refused" || bad "bad status: rc=$rc"
l status
[ $rc -eq 0 ] && grep -q "tasks/fixture.md" <<<"$OUT" && ok "status without arguments lists the ledgers" || bad "overview: $OUT"
grep -qE 'offen 4 · fertig 0' <<<"$OUT" && ok "the overview counts the task states" || bad "counts: $OUT"

# ══ lint ══════════════════════════════════════════════════════════════════════
echo "── lint ──"
fresh_fixture
l lint fixture
[ $rc -eq 1 ] && grep -q "env prefix" <<<"$OUT" \
  && ok "a Verify: line with an env prefix is an error" || bad "lint env: rc=$rc out=$OUT"

# The same ledger without the env prefix and with one box ticked without evidence.
sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
sed -i 's|^### T2 — zweite Aufgabe  \[ \]|### T2 — zweite Aufgabe  [x]|' "$FIX"
l lint fixture
[ $rc -eq 0 ] && grep -q "WARN.*T2: \[x\] without an Evidenz" <<<"$OUT" \
  && ok "a ticked box without evidence warns but does not fail" || bad "lint warn: rc=$rc out=$OUT"

sed -i 's|  \[ \]$|  [x]|' "$FIX"   # every box ticked, none left open
l lint fixture
[ $rc -eq 1 ] && grep -q "no open \[ \] task left" <<<"$OUT" \
  && ok "Status: aktiv without an open task is an error (tasks/README.md invariant)" \
  || bad "lint invariant: rc=$rc out=$OUT"

# The gate's way (CLAUDE.md §4): a plan whose every task waits on a question to
# Kevin stays geplant and lints clean; set aktiv it has no open task left, which
# is why the session does not approve such a row.
cat > "$FIX" <<'MD'
# Fixture — Task-Ledger
Status: geplant · Branch: feature/fixture · Review: pro Task
Spec: docs/features/fixture.md

### T1 — die einzige Aufgabe  [ ]
Komponente: scripts · Dateien: scripts/dev/a.sh
Änderung: hängt an einer Entscheidung aus Kevins Bereich
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine
MD
l mark-question fixture T1 "welche Semantik?"
[ $rc -eq 0 ] && [ "$(head_of T1)" = "### T1 — die einzige Aufgabe  [?] (welche Semantik?)" ] \
  && ok "the gate puts the one task on [?]" || bad "gate question: rc=$rc $(head_of T1)"
l lint fixture
[ $rc -eq 0 ] && grep -q "ok$" <<<"$OUT" && ! grep -q "no open" <<<"$OUT" \
  && ok "Status: geplant with only [?] tasks lints clean" || bad "lint geplant [?]: rc=$rc out=$OUT"
sed -i 's|^Status: geplant|Status: aktiv|' "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "no open \[ \] task left" <<<"$OUT" \
  && ok "the same ledger set aktiv, only [?] and no [ ], is an error" || bad "lint aktiv [?]: rc=$rc out=$OUT"

fresh_fixture
sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
l lint fixture
[ $rc -eq 0 ] && grep -q "ok$" <<<"$OUT" && ok "a clean ledger lints green" || bad "clean lint: rc=$rc out=$OUT"

# R-1646: task-close.sh stages the first word of each element only; a list split
# by spaces would commit without the rest. A note in parentheses stays allowed.
sed -i 's|^Komponente: scripts · Dateien: scripts/dev/a.sh, scripts/tests/a_test.sh$|Komponente: scripts · Dateien: scripts/dev/a.sh scripts/tests/a_test.sh|' "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "T1: Dateien: element 'scripts/dev/a.sh scripts/tests/a_test.sh'.*separate paths with commas" <<<"$OUT" \
  && ok "a Dateien: element with a space is an error" || bad "lint spaces: rc=$rc out=$OUT"
sed -i 's|^Komponente: scripts · Dateien: scripts/dev/a.sh scripts/tests/a_test.sh$|Komponente: scripts · Dateien: scripts/dev/a.sh (neu, mit Notiz), scripts/tests/a_test.sh|' "$FIX"
sed -i 's|^\(### T1 — \)|\1Dateien: im Titel |' "$FIX"
l lint fixture
[ $rc -eq 0 ] && grep -q "ok$" <<<"$OUT" && ok "a note in parentheses and Dateien: in a title lint clean" || bad "lint note: rc=$rc out=$OUT"

# A remnant of a tool call (R-0165). The tags are put together at run time: no file
# of this repo may carry one, and lint runs over every real ledger.
TAG_CLOSE="</""invoke>" TAG_NS="</""ns:content>" TAG_OPEN="<""parameter name=\"x\">"
clean_fixture() {
  fresh_fixture
  sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
  rm -rf "$TREE/docs"
}
clean_fixture
printf 'Notiz: %s\n' "$TAG_CLOSE" >> "$FIX"; n=$(wc -l < "$FIX")
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  tasks/fixture.md:$n: a remnant of a tool call" <<<"$OUT" \
  && ok "a closing tag of a tool call in the ledger is an error with its line" || bad "remnant ledger: rc=$rc out=$OUT"
clean_fixture
printf 'Notiz: %s\n' "$TAG_NS" >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "a remnant of a tool call" <<<"$OUT" && ok "so is one with a namespace prefix" || bad "remnant ns: rc=$rc out=$OUT"
clean_fixture
mkdir -p "$TREE/docs/features"; printf '# Spec\n\n%s\n' "$TAG_OPEN" > "$TREE/docs/features/fixture.md"
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  docs/features/fixture.md:3: a remnant of a tool call" <<<"$OUT" \
  && ok "an opening tag with a name in the spec the ledger names is an error too" || bad "remnant spec: rc=$rc out=$OUT"
# The spec need not be the first word of Spec:, nor stand bare.
sed -i 's|^Spec: docs/features/fixture.md$|Spec: Roadmap R-0001 und `docs/features/fixture.md` (Spec)|' "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  docs/features/fixture.md:3: a remnant of a tool call" <<<"$OUT" \
  && ok "a spec named later in the Spec: line, in backticks, is linted too" || bad "remnant spec later: rc=$rc out=$OUT"
clean_fixture
mkdir -p "$TREE/docs/features"; printf '# Spec\n\n<details>\n<summary>mehr</summary>\n<!-- ein Kommentar -->\n</details>\n' > "$TREE/docs/features/fixture.md"
printf 'Notiz: eine Zeile mit <br> und `<code>`\n' >> "$FIX"
l lint fixture
[ $rc -eq 0 ] && ok "ordinary HTML in ledger and spec stays green" || bad "html: rc=$rc out=$OUT"
# The hull of a tool call and its returned output (R-0195): closing tags only, so an
# opening one alone, as ordinary HTML may carry, stays green.
for tag in "</""function_calls>" "</""result>" "</""output>" "</""ns:function_calls>"; do
  clean_fixture
  printf 'Notiz: %s\n' "$tag" >> "$FIX"; n=$(wc -l < "$FIX")
  l lint fixture
  [ $rc -eq 1 ] && grep -q "ERROR  tasks/fixture.md:$n: a remnant of a tool call" <<<"$OUT" \
    && ok "the closing tag ${tag#</} is an error with its line" || bad "remnant ${tag}: rc=$rc out=$OUT"
done
clean_fixture
printf 'Notiz: %s und %s\n' "<""output>" "<""result>" >> "$FIX"
l lint fixture
[ $rc -eq 0 ] && ok "an opening output or result tag alone stays green" || bad "opening output: rc=$rc out=$OUT"
rm -rf "$TREE/docs"

# Test-Löschung: <file>::<test> — <reason>, the reason not optional.
with_decl() {  # with_decl <field> <value> — the clean fixture, T2 carrying the declaration
  fresh_fixture
  sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
  L_LINE="$1: $2" awk '/^### T2 /{print; print ENVIRON["L_LINE"]; next} {print}' "$FIX" > "$FIX.new" \
    && mv "$FIX.new" "$FIX"
}
with_deletion() { with_decl Test-Löschung "$1"; }
with_deletion "apps/server/tests/test_x.py::test_dead — der Code hat keinen Nutzer mehr; apps/web/src/x.test.ts::adds up — ersetzt durch den genaueren Test"
l lint fixture
[ $rc -eq 0 ] && ok "a well-formed Test-Löschung: line lints clean" || bad "valid deletion: rc=$rc out=$OUT"
# A deletion under a risk path is Kevin's to decide (R-0578): [?] on the task, or
# his dated item under ## Entscheidungen naming the file.
printf 'apps/agent/internal/enroll/\napps/gateway/*\n' > "$TREE/scripts/dev/review-risk.txt"
RISKY="apps/agent/internal/enroll/enroll_test.go::TestRenew — ersetzt durch TestRenewRotates"
with_deletion "$RISKY"
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  T2: Test-Löschung under a risk path (apps/agent/internal/enroll/enroll_test.go)" <<<"$OUT" \
  && ok "a deletion under a risk path without Kevin's decision is an error" || bad "risk deletion: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py::test_dead — kein Nutzer mehr; $RISKY"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path (apps/agent/internal/enroll/enroll_test.go)" <<<"$OUT" \
  && ok "so is one behind another entry of the line" || bad "risk second entry: rc=$rc out=$OUT"
with_deletion "$RISKY"; l mark-question fixture T2 "darf TestRenew gehen?"
l lint fixture
[ $rc -eq 0 ] && ok "the same deletion on a [?] task lints clean" || bad "risk deletion [?]: rc=$rc out=$OUT"
with_deletion "$RISKY"; sed -i 's/^Status: [^ ]*/Status: erledigt/' "$FIX"
l lint fixture
n=$(grep -c "risk path" <<<"$OUT" || true)
[ "$n" -eq 0 ] && ok "a ledger with Status: erledigt is not checked any more" || bad "risk erledigt: rc=$rc out=$OUT"
with_deletion "$RISKY"; printf 'Status: erledigt\n' >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "a stray Status: erledigt below the head does not switch it off" || bad "risk stray status: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py::test_dead — kein Nutzer mehr"
printf '\n## Entscheidungen\nTest-Löschung: apps/agent/internal/enroll/enroll_test.go::* — weg\n' >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  Test-Löschung outside a task" <<<"$OUT" \
  && ok "a Test-Löschung under a ## section after the last task is an error" || bad "risk outside task: rc=$rc out=$OUT"
with_deletion "$RISKY"
printf '\n## Entscheidungen\n- Kevin 2026-11-25: TestRenew geht,\n  apps/agent/internal/enroll/enroll_test.go ist ersetzt\n' >> "$FIX"
l lint fixture
[ $rc -eq 0 ] && ok "a Kevin item under ## Entscheidungen naming the file lints clean" || bad "risk deletion decided: rc=$rc out=$OUT"
with_deletion "$RISKY"
printf '\n## Entscheidungen\n- Session 2026-11-25: apps/agent/internal/enroll/enroll_test.go geht\n' >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "a decision not dated by Kevin does not count" || bad "risk not kevin: rc=$rc out=$OUT"
with_deletion "$RISKY"
printf '\n## Entscheidungen\n- Session 2026-11-25: nach Kevin 2026-11-25: apps/agent/internal/enroll/enroll_test.go geht\n' >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "Kevin's mark counts only at the start of the item" || bad "risk mark mid-item: rc=$rc out=$OUT"
with_deletion "$RISKY"
printf '\n## Entscheidungen\n- Kevin 2026-11-25: apps/gateway/nginx.conf bleibt\n' >> "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "Kevin's word on another file does not count" || bad "risk other file: rc=$rc out=$OUT"
with_deletion "apps/gateway/conf_test.sh::* — der Schritt ist weg"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path (apps/gateway/conf_test.sh)" <<<"$OUT" \
  && ok "a whole file under a glob pattern counts too" || bad "risk glob: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py::test_dead — der Code hat keinen Nutzer mehr"
l lint fixture
[ $rc -eq 0 ] && ok "a deletion outside the risk paths needs no decision" || bad "plain deletion with list: rc=$rc out=$OUT"
# The file as a whole path (R-1808): a word on a neighbour with a longer or a
# prefixed name is none on this one; a full stop or backticks around it are fine.
for near in enroll_test.go.orig enroll_test.gob enroll_test.go/x old/apps/agent/internal/enroll/enroll_test.go; do
  case "$near" in old/*) word="$near" ;; *) word="apps/agent/internal/enroll/$near" ;; esac
  with_deletion "$RISKY"; printf '\n## Entscheidungen\n- Kevin 2026-11-25: %s geht\n' "$word" >> "$FIX"
  l lint fixture
  [ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "a decision on $word is none on the file" || bad "near $word: rc=$rc out=$OUT"
done
for word in 'es geht apps/agent/internal/enroll/enroll_test.go.' 'weg: `apps/agent/internal/enroll/enroll_test.go`'; do
  with_deletion "$RISKY"; printf '\n## Entscheidungen\n- Kevin 2026-11-25: %s\n' "$word" >> "$FIX"
  l lint fixture
  [ $rc -eq 0 ] && ok "the file named as '$word' counts" || bad "named '$word': rc=$rc out=$OUT"
done
# Only the last box of the heading is the state.
with_deletion "$RISKY"; sed -i 's/^### T2 — .*/### T2 — das [?] im Titel lesen  [ ]/' "$FIX"
l lint fixture
[ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "a [?] quoted in the title does not excuse the deletion" || bad "title box: rc=$rc out=$OUT"
# mark-done asks for the decision itself: [?] lets the plan pass, not the tick (R-1809).
with_deletion "$RISKY"; l mark-question fixture T2 "darf TestRenew gehen?"
l mark-done fixture T2 --evidence "run 1"
[ $rc -eq 2 ] && grep -q "without Kevin's word on it: apps/agent/internal/enroll/enroll_test.go" <<<"$OUT" \
  && [[ "$(head_of T2)" == *"[?]"* ]] && ok "mark-done refuses a [?] deletion under a risk path" || bad "mark-done [?]: rc=$rc out=$OUT"
l risk-undecided "$FIX" T2
[ $rc -eq 0 ] && [ "$OUT" = apps/agent/internal/enroll/enroll_test.go ] && ok "risk-undecided names the file" || bad "risk-undecided: rc=$rc out=$OUT"
l mark-done fixture T1 --evidence "run 1"
[ $rc -eq 0 ] && ok "another task of the ledger still closes" || bad "mark-done T1: rc=$rc out=$OUT"
printf '\n## Entscheidungen\n- Kevin 2026-11-25: apps/agent/internal/enroll/enroll_test.go geht\n' >> "$FIX"
l mark-done fixture T2 --evidence "run 1"
[ $rc -eq 0 ] && [[ "$(head_of T2)" == *"[x]" ]] && ok "with Kevin's word it closes" || bad "mark-done decided: rc=$rc out=$OUT"
# A branch that strikes a line from the list does not escape by it (R-1810).
if command -v git >/dev/null 2>&1; then
  tg() { git -C "$TREE" -c user.name=t -c user.email=t@example.invalid "$@"; }
  tg init -q -b main && tg add scripts/dev/review-risk.txt && tg commit -qm base
  tg checkout -q -b feature/x; printf 'apps/gateway/*\n' > "$TREE/scripts/dev/review-risk.txt"
  with_deletion "$RISKY"; l lint fixture
  [ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "the list counts as HEAD has it" || bad "list HEAD: rc=$rc out=$OUT"
  tg commit -qam "shorter list"; l lint fixture
  [ $rc -eq 1 ] && grep -q "risk path" <<<"$OUT" && ok "... and as the branch point has it" || bad "list base: rc=$rc out=$OUT"
  rm -rf "$TREE/.git"
fi
rm -f "$TREE/scripts/dev/review-risk.txt"
with_deletion "apps/server/tests/test_x.py::test_dead"
l lint fixture
[ $rc -eq 1 ] && grep -q "Test-Löschung: 'apps/server/tests/test_x.py::test_dead'" <<<"$OUT" \
  && ok "a deletion without a reason is an error" || bad "no reason: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py::test_dead — "
l lint fixture
[ $rc -eq 1 ] && ok "an empty reason is an error too" || bad "empty reason: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py test_dead — der Code hat keinen Nutzer mehr"
l lint fixture
[ $rc -eq 1 ] && ok "a deletion without :: is an error" || bad "no ::: rc=$rc out=$OUT"
with_deletion "apps/server/tests/test_x.py::test_dead — kein Aufrufer mehr; siehe Ticket #12; apps/web/src/x.test.ts::adds up — ersetzt"
l lint fixture
[ $rc -eq 0 ] && ok "a ; inside a reason does not split the entry" || bad "; in the reason: rc=$rc out=$OUT"
# One line per task (R-0297): the gate reads only the first.
with_lines() {  # with_lines <regex of task heads> <line>… — the clean fixture, the lines under each such head
  local heads="$1"; shift
  fresh_fixture
  sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
  L_HEADS="$heads" L_LINES="$(printf '%s\n' "$@")" awk '$0 ~ ENVIRON["L_HEADS"] {print; print ENVIRON["L_LINES"]; next} {print}' \
    "$FIX" > "$FIX.new" && mv "$FIX.new" "$FIX"
}
DEL1="apps/server/tests/test_x.py::test_dead — kein Nutzer mehr"
DEL2="apps/web/src/x.test.ts::adds up — ersetzt"
with_lines '^### T2 ' "Test-Löschung: $DEL1" "Test-Löschung: $DEL2"
l lint fixture
[ $rc -eq 1 ] && grep -q "ERROR  T2: two Test-Löschung: lines — a task declares them on one line" <<<"$OUT" \
  && ok "two Test-Löschung: lines in one task are an error, with task and field" || bad "two deletion lines: rc=$rc out=$OUT"
with_lines '^### T2 ' "Test-Löschung: $DEL1; $DEL2"
l lint fixture
[ $rc -eq 0 ] && ok "the same two entries in one line with ; lint clean" || bad "one deletion line: rc=$rc out=$OUT"
with_lines '^### T(1|2) ' "Test-Löschung: $DEL1"
l lint fixture
[ $rc -eq 0 ] && ok "one Test-Löschung: line in each of two tasks lints clean" || bad "one line per task: rc=$rc out=$OUT"

# Heavy: none | linux-full | scenario <flags> | windows — the head field that
# replaces Fast-Suite:/Warm-Profil:. A free Heavy: text beside the old fields is
# the form of every ledger before stage 5b, and stays valid.
with_head() {  # with_head <line>… — the clean fixture, these lines under Spec:
  fresh_fixture
  sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
  printf '%s\n' "$@" > "$FIX.head"
  awk -v head="$FIX.head" '{print} /^Spec:/{while ((getline l < head) > 0) print l}' "$FIX" > "$FIX.new" \
    && mv "$FIX.new" "$FIX"
}
for v in "none" "linux-full — Abschluss run.sh integration auf einer Pool-VM" "scenario --agents 3 --desktop" "windows"; do
  with_head "Heavy: $v"
  l lint fixture
  [ $rc -eq 0 ] && ok "Heavy: $v lints clean" || bad "Heavy: $v: rc=$rc out=$OUT"
done
with_head "Heavy: linux"
l lint fixture
[ $rc -eq 1 ] && grep -q "Heavy: 'linux' is not none | linux-full | scenario <flags> | windows" <<<"$OUT" \
  && ok "an unknown Heavy: value is an error" || bad "Heavy: linux: rc=$rc out=$OUT"
with_head "Heavy: scenario"
l lint fixture
[ $rc -eq 1 ] && grep -q "scenario needs its flags" <<<"$OUT" && ok "scenario without flags is an error" \
  || bad "Heavy: scenario: rc=$rc out=$OUT"
with_head "Fast-Suite: lokal · Warm-Profil: desktop" "Heavy: none"
l lint fixture
[ $rc -eq 1 ] && grep -q "beside Fast-Suite:/Warm-Profil:" <<<"$OUT" && ok "both forms at once are an error" \
  || bad "both forms: rc=$rc out=$OUT"
with_head "Fast-Suite: lokal · Warm-Profil: desktop" "Heavy: nein — der Diff berührt nur die Doku"
l lint fixture
[ $rc -eq 0 ] && ok "an old ledger: free Heavy: text beside Fast-Suite: stays green" || bad "old form: rc=$rc out=$OUT"
with_head "Fast-Suite: lokal · Warm-Profil: desktop"
l lint fixture
[ $rc -eq 0 ] && ok "an old ledger without Heavy: stays green" || bad "no Heavy: rc=$rc out=$OUT"
with_head "Hängt ab von: nichts, nur Vorsicht beim Warm-Profil: Umschalten" "Heavy: none"
l lint fixture
[ $rc -eq 0 ] && ok "the word Warm-Profil: inside another line is no old field" || bad "Warm-Profil in text: rc=$rc out=$OUT"
with_head "Heavy: none; kein Pfad berührt"
l lint fixture
[ $rc -eq 0 ] && ok "Heavy: none; … is none" || bad "none;: rc=$rc out=$OUT"
# An old field can also sit behind a · in a combined head line.
for old in "Commit-Granularität: pro Task · Fast-Suite: vm" "Modell: Opus · Warm-Profil: desktop"; do
  with_head "$old" "Heavy: none"
  l lint fixture
  [ $rc -eq 1 ] && grep -q "beside Fast-Suite:/Warm-Profil:" <<<"$OUT" \
    && ok "an old field behind a · beside Heavy: is an error (${old##* · })" || bad "$old: rc=$rc out=$OUT"
done

# The proof fields (tasks/README.md, Beweis-Konvention): optional, but where a
# task carries one, its form is checked.
with_task_line() {  # with_task_line <line> — the clean fixture, T2 carrying this line
  fresh_fixture
  sed -i 's|^Verify: DATABASE_URL=postgres:// pytest -q|Verify: bash scripts/dev/verify.sh server --strict|' "$FIX"
  L_VAL="$1" awk '/^### T2 /{print; print ENVIRON["L_VAL"]; next} {print}' "$FIX" > "$FIX.new" && mv "$FIX.new" "$FIX"
}
for line in "Orakel: property" "Orakel: mutation-sample — zwei Mutanten, beide gefangen" \
            "Dedup-Key: ref:web:src/a.ts:helper" "Dedup-Key: reg:web-vitest" \
            "Dedup-Key: bug:desktop:src/a.rs:tunnel::open" "HEAD: 1a2b3c4" \
            "HEAD: 0123456789abcdef0123456789abcdef01234567" \
            "Beweis: feature/x@1a2b3c4 · bash scripts/dev/verify.sh server --strict → 1 failed"; do
  with_task_line "$line"
  l lint fixture
  [ $rc -eq 0 ] && ok "valid: $line" || bad "$line: rc=$rc out=$OUT"
done
for case in "Orakel: gefühl|Orakel: 'gefühl' is not" "Dedup-Key: web-vitest|Dedup-Key: 'web-vitest' is not" \
            "Dedup-Key: reg:|Dedup-Key: 'reg:' is not" "Dedup-Key: reg: web|Dedup-Key: 'reg:' is not" \
            "Dedup-Key: fix:web:a.ts:f|Dedup-Key: 'fix:web:a.ts:f' is not" \
            "HEAD: main|HEAD: 'main' is not a commit SHA"; do
  with_task_line "${case%%|*}"
  l lint fixture
  [ $rc -eq 1 ] && grep -qF "${case#*|}" <<<"$OUT" && ok "an error: ${case%%|*}" || bad "${case%%|*}: rc=$rc out=$OUT"
done

# `Doku: → T<n>` hands the docs to another task of the ledger (tasks/README.md).
for line in "Doku: → T1" "Doku: → T1 (Abschnitt Betrieb, DE+EN)" "Doku: keine (intern)" "Doku: docs/a.html DE+EN, → T9 im Text"; do
  with_task_line "$line"
  l lint fixture
  [ $rc -eq 0 ] && ok "valid: $line" || bad "$line: rc=$rc out=$OUT"
done
for case in "Doku: → T9|T2: Doku: → 'T9' names no other task" "Doku: → T2|T2: Doku: → 'T2' names no other task" \
            "Doku: →|T2: Doku: → '' names no other task"; do
  with_task_line "${case%%|*}"
  l lint fixture
  [ $rc -eq 1 ] && grep -qF "${case#*|}" <<<"$OUT" && ok "an error: ${case%%|*}" || bad "${case%%|*}: rc=$rc out=$OUT"
done

# ══ the real ledgers ══════════════════════════════════════════════════════════
echo "── the real ledgers ──"
grep -q 'ledger_test' "$REPO_ROOT/scripts/tests/run.sh" \
  && ok "ledger_test is registered in run.sh" || bad "ledger_test missing from AH_SCRIPT_TESTS_DEFAULT"
# lint has to hold against what the project actually writes, or it is a rule for
# fixtures only.
# The lint rules have to hold against what the project actually writes, or they
# are rules for fixtures only.
bad_ledgers=""
for f in "$REPO_ROOT"/tasks/*.md; do
  [ "$(basename "$f")" = "README.md" ] && continue
  bash "$REPO_ROOT/scripts/dev/ledger.sh" lint "$f" >/dev/null 2>&1 \
    || bad_ledgers="$bad_ledgers $(basename "$f")"
done
[ -z "$bad_ledgers" ] && ok "every real ledger lints clean" || bad "lint errors in:$bad_ledgers"

echo ""
echo "ledger_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ] || exit 1
