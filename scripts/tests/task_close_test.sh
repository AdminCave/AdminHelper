#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# task_close_test.sh — hermetic test for scripts/dev/task-close.sh.
#
# task-close.sh commits, so it runs in a real git repository in a temp dir: the
# real ledger.sh, review.sh and tree-hash.sh, a FAKE verify.sh whose exit code
# and artifact each case dictates, and the reviewer's verdict as a file the case
# writes. Nothing here runs a suite or touches the developer's checkout.
#
# Run: bash scripts/tests/task_close_test.sh

# ok()/bad() never fail; `cond && ok || bad` assertions are deliberate.
# shellcheck disable=SC2015
set -uo pipefail
# run.sh exports AH_OUT_DIR for the REAL checkout; verify.sh and task-close.sh
# honour it, so the fixture would read the developer's artifact as its own.
unset AH_OUT_DIR AH_ARGS AH_ONLY AH_STRICT AH_REQUIRED AH_DEVENV AH_TEST_DB \
      AH_HEAD AH_TREE_HASH

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$HERE/../.." && pwd)
PASS=0; FAIL=0
ok()  { echo "  ok   $*"; PASS=$((PASS + 1)); }
bad() { echo "  FAIL $*"; FAIL=$((FAIL + 1)); }
command -v git >/dev/null 2>&1 || { echo "SKIP: git not available"; exit 75; }
command -v python3 >/dev/null 2>&1 || { echo "SKIP: python3 not available"; exit 75; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
FIX="$WORK/repo"
mkdir -p "$FIX/scripts/dev" "$FIX/scripts/tests" "$FIX/tasks" "$WORK/nohooks" "$WORK/redhook"
for f in task-close.sh ledger.sh review.sh review-snap.sh tree-hash.sh; do cp "$REPO_ROOT/scripts/dev/$f" "$FIX/scripts/dev/$f"; done
# The fake suite: records its arguments, writes the artifact the closer reads.
# FIXTURE_VRC decides the run, FIXTURE_TOUCH writes into the tree while it runs,
# FIXTURE_STAGE stages a file meanwhile (the worktree, and its hash, stay),
# FIXTURE_SKIPS is the JSON list of tests the suite skipped inside its steps.
# Like run.sh, it stamps a client's AH_TREE_HASH instead of measuring the tree.
cat > "$FIX/scripts/dev/verify.sh" <<'FAKE'
#!/usr/bin/env bash
root="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$root/.ah-out"; echo "$*" > "$root/.ah-out/verify-called.txt"
[ -z "${FIXTURE_TOUCH:-}" ] || echo x > "$root/$FIXTURE_TOUCH"
[ -z "${FIXTURE_STAGE:-}" ] || git -C "$root" add -- "$FIXTURE_STAGE"
[ -z "${FIXTURE_NOART:-}" ] || exit "${FIXTURE_VRC:-0}"
th="${AH_TREE_HASH:-$(bash "$root/scripts/dev/tree-hash.sh")}" args="$*"
printf '{"layer": "quick", "passed": 7, "failed": 0, "skipped": 2, "tree_hash": "%s", "component": "%s", "test_skips": %s}\n' \
  "$th" "${args%% --strict*}" "${FIXTURE_SKIPS:-[]}" > "$root/.ah-out/last-verify.json"
exit "${FIXTURE_VRC:-0}"
FAKE
cat > "$FIX/tasks/fix.md" <<'MD'
# Fixture — Task-Ledger
Status: aktiv · Branch: feature/fixture · Review: pro Task

### T1 — eine Aufgabe  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh scripts --strict

### T2 — eine mit engem Verify  [ ]
Komponente: server · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_thing.py

### T3 — toter Code samt Test  [ ]
Komponente: scripts · Dateien: scripts/tests/old_test.sh
Test-Löschung: scripts/tests/old_test.sh::* — toter Code
Verify: bash scripts/dev/verify.sh scripts --strict

### T4 — Handarbeit  [ ]
Verify: keines

### T5 — löscht einen Test ohne Ankündigung  [ ]
Komponente: scripts · Dateien: scripts/tests/keep_test.sh
Verify: bash scripts/dev/verify.sh scripts --strict

### T6 — Verify für eine andere Komponente  [ ]
Komponente: web · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh server --strict

### T8 — eine Desktop-Spec  [ ]
Komponente: scripts · Dateien: apps/desktop/e2e/test/specs/login.live.js
Verify: bash scripts/dev/verify.sh scripts --strict

### T7 — fasst ein anderes Ledger an  [ ]
Komponente: scripts · Dateien: tasks/other.md
Verify: bash scripts/dev/verify.sh scripts --strict

### T11 — nur Doku  [ ]
Komponente: scripts · Dateien: docs/guide.html, README.md, docs/admin/note.md
Task-Review: am Ende
Verify: bash scripts/dev/verify.sh scripts --strict

### T12 — als Doku markiert, aber Code  [ ]
Komponente: scripts · Dateien: docs/guide.html, scripts/dev/tool.sh
Task-Review: am Ende
Verify: bash scripts/dev/verify.sh scripts --strict

### T13 — als Doku markiert, aber Harness-Text  [ ]
Komponente: scripts · Dateien: .claude/rules/x.md
Task-Review: am Ende
Verify: bash scripts/dev/verify.sh scripts --strict

### T14 — als Doku markiert, aber Laufzeit, Code unter docs/ oder ein verschachtelter Harness-Text  [ ]
Komponente: scripts · Dateien: .env.example, docs/app.js, apps/x/CLAUDE.md, docs/moved.md, CLAUDE.md, docs/link.md
Task-Review: am Ende
Verify: bash scripts/dev/verify.sh scripts --strict

### T15 — Pfade mit Leerzeichen statt Komma getrennt  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh scripts/dev/other.sh
Verify: bash scripts/dev/verify.sh scripts --strict

### T16 — Dateien: eine Notiz in Klammern  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh (neu, mit Notiz), scripts/dev/other.sh
Verify: bash scripts/dev/verify.sh scripts --strict

### T17 — zwei Komponenten  [ ]
Komponente: desktop-rs desktop-ui · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh desktop-rs desktop-ui --strict

### T18 — zwei Komponenten, das Verify nur fuer eine  [ ]
Komponente: desktop-rs desktop-ui · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh desktop-ui --strict

### T20 — Komponente: mit einer Option  [ ]
Komponente: scripts --tree ../other · Dateien: scripts/dev/tool.sh
Verify: keines

### T19 — Dateien: mit Glob  [ ]
Komponente: scripts · Dateien: scripts/dev/*.sh
Verify: bash scripts/dev/verify.sh scripts --strict

### T21 — run.sh mit schwerer Ebene  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/tests/run.sh full --strict --only scripts

### T22 — run.sh in der quick-Ebene  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/tests/run.sh quick --strict --only scripts

### T23 — ein zweites Kommando und Prosa  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh scripts --strict plus Handprobe  und bash scripts/dev/other.sh

### T24 — run.sh ohne Ebene, --step vor --only  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/tests/run.sh --step lint --strict --only scripts

### T25 — run.sh mit der Ebene hinter --only  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/tests/run.sh --only scripts --strict full

### T26 — run.sh mit --exclude vor --only  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/tests/run.sh --exclude lint --strict --only scripts

### T27 — Anführungszeichen in den Argumenten  [ ]
Komponente: scripts · Dateien: scripts/dev/tool.sh
Verify: bash scripts/dev/verify.sh scripts --strict -- -run 'TestA|TestB'

### T28 — löscht einen Test unter einem Risikopfad  [?] (darf er gehen?)
Komponente: scripts · Dateien: scripts/tests/gate_test.sh
Test-Löschung: scripts/tests/gate_test.sh::* — ersetzt
Verify: bash scripts/dev/verify.sh scripts --strict
MD
sed 's/^Status: aktiv · Branch: feature\/fixture · Review: pro Task$/Status: aktiv · Review: am Ende/' "$FIX/tasks/fix.md" \
  | sed -n '1,7p' > "$FIX/tasks/late.md"
printf '# Other\nStatus: erledigt\n\n### T1 — alt  [x]\nTest-Löschung: scripts/tests/x_test.sh::* — alt\n' > "$FIX/tasks/other.md"
printf '.ah-out/\n' > "$FIX/.gitignore"
printf 'echo hello\n' > "$FIX/scripts/dev/tool.sh"
printf 'echo old\n' > "$FIX/scripts/tests/old_test.sh"
printf 'echo keep\n' > "$FIX/scripts/tests/keep_test.sh"
printf 'echo gate\n' > "$FIX/scripts/tests/gate_test.sh"; printf 'scripts/tests/gate_*\n' > "$FIX/scripts/dev/review-risk.txt"
mkdir -p "$FIX/apps/desktop/e2e/test/specs"; printf 'it("x")\n' > "$FIX/apps/desktop/e2e/test/specs/login.live.js"
printf 'echo other\n' > "$FIX/scripts/dev/other.sh"
mkdir -p "$FIX/docs" "$FIX/.claude/rules"; printf '<p>a</p>\n' > "$FIX/docs/guide.html"
printf '# R\n' > "$FIX/README.md"; printf 'A=1\n' > "$FIX/.env.example"; printf '# x\n' > "$FIX/.claude/rules/x.md"
mkdir -p "$FIX/docs/admin" "$FIX/apps/x"; printf '# n\n' > "$FIX/docs/admin/note.md"; printf 'x()\n' > "$FIX/docs/app.js"
printf '# h\n' > "$FIX/apps/x/CLAUDE.md"; printf '# Regeln\n' > "$FIX/CLAUDE.md"
printf '#!/bin/sh\nexit 1\n' > "$WORK/redhook/pre-commit"; chmod +x "$WORK/redhook/pre-commit"
git -C "$FIX" init -q -b feature/fixture
git -C "$FIX" config user.email test@example.invalid
git -C "$FIX" config user.name Fixture
git -C "$FIX" config core.hooksPath "$WORK/nohooks"
git -C "$FIX" add -A && git -C "$FIX" commit -qm fixture
BASE=$(git -C "$FIX" rev-parse HEAD)

c() { OUT=$(cd "$FIX" && bash scripts/dev/task-close.sh "$@" 2>&1); rc=$?; }
reset_repo() {
  git -C "$FIX" checkout -q feature/fixture 2>/dev/null; git -C "$FIX" reset -q --hard "$BASE"
  git -C "$FIX" clean -qfdx; mkdir -p "$FIX/scripts/tests"
  unset FIXTURE_VRC FIXTURE_TOUCH FIXTURE_STAGE FIXTURE_NOART
}
heads() { git -C "$FIX" rev-list --count HEAD; }
edit() { echo "echo $RANDOM" >> "$FIX/$1"; }
# verdict <ledger-slug> <id> <verdict> [<touch -d offset>] — the reviewer's file,
# with the tree a reviewer snaps: review-snap.sh over every changed path but the
# ledger and .ah-out/, or over VERDICT_PATHS (space-separated) — the task's paths
# a session hands its reviewer. VERDICT_TREE overrides the tree, =none leaves it out.
verdict() {
  local f="$FIX/.ah-out/review/$1/$2.verdict.json" tree p paths=()
  while IFS= read -r p; do
    case "$p" in "tasks/$1.md"|.ah-out/*) ;; *) paths+=("$p") ;; esac
  done < <(if [ -n "${VERDICT_PATHS:-}" ]; then tr ' ' '\n' <<<"$VERDICT_PATHS"
           else git -C "$FIX" diff HEAD --name-only --no-renames; git -C "$FIX" ls-files -o --exclude-standard; fi)
  if [ "${#paths[@]}" -gt 0 ]; then
    tree="$(bash "$FIX/scripts/dev/review-snap.sh" "$FIX" "${paths[@]}")"
  else
    tree="$(git -C "$FIX" rev-parse 'HEAD^{tree}')"
  fi
  tree="${VERDICT_TREE:-$tree}"
  mkdir -p "${f%/*}"
  if [ "$tree" = none ]; then
    printf '{"verdict": "%s", "findings": [], "checked": ["1"]}\n' "$3" > "$f"
  else
    printf '{"verdict": "%s", "tree": "%s", "findings": [], "checked": ["1"]}\n' "$3" "$tree" > "$f"
  fi
  touch -d "${4:-now + 5 seconds}" "$f"
}

echo "── input ──"
c; [ $rc -eq 2 ] && ok "no arguments -> 2" || bad "bare: rc=$rc"
c tasks/README.md T1 -m "test: x"; [ $rc -eq 2 ] && grep -q 'not a ledger' <<<"$OUT" && ok "the README is no ledger -> 2" || bad "README: rc=$rc $OUT"
c CHANGELOG.md T1 -m "test: x"; [ $rc -eq 2 ] && ok "a file outside tasks/ -> 2" || bad "outside: rc=$rc $OUT"
c fix T9 -m "test: x"; [ $rc -eq 2 ] && grep -q 'no task T9' <<<"$OUT" && ok "an unknown task -> 2" || bad "T9: rc=$rc $OUT"
c fix T1; [ $rc -eq 2 ] && grep -q 'needs a message' <<<"$OUT" && ok "no message -> 2" || bad "message: rc=$rc $OUT"
# R-1359: the subject is checked before the Verify; FIXTURE_VRC=1 would make a run suite 3.
edit scripts/dev/tool.sh; verdict fix T1 approve
for m in "a free subject" "Task: kern-x T1 (R-1)"; do
  FIXTURE_VRC=1 c fix T1 --stage -m "$m"
  [ $rc -eq 2 ] && grep -q 'no Conventional Commit' <<<"$OUT" && ! grep -qF -- "$m" <<<"$OUT" && [ "$(heads)" = 1 ] \
    && ok "subject '$m' -> 2 before the Verify, not echoed" || bad "subject '$m': rc=$rc $OUT"
done
printf '\n\nTask: kern-x T1\n' > "$WORK/msg"; FIXTURE_VRC=1 c fix T1 --stage --message-file "$WORK/msg"
[ $rc -eq 2 ] && grep -q 'no Conventional Commit' <<<"$OUT" && ok "a message file's subject below empty lines is checked -> 2" \
  || bad "subject file: rc=$rc $OUT"
# git commits -m/-F without an editor and keeps a # line: it is the subject.
printf '# c\n\nfeat: x\n' > "$WORK/msg"; FIXTURE_VRC=1 c fix T1 --stage --message-file "$WORK/msg"
[ $rc -eq 2 ] && grep -q 'no Conventional Commit' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "a # line on top of a message file is the subject -> 2" || bad "comment file: rc=$rc $OUT"
FIXTURE_VRC=1 c fix T1 --stage -m "# c"$'\n\n'"feat: x"
[ $rc -eq 2 ] && grep -q 'no Conventional Commit' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "a # line on top of -m is the subject -> 2" || bad "comment -m: rc=$rc $OUT"
reset_repo
git -C "$FIX" checkout -q -b main; edit scripts/dev/tool.sh
c fix T1 --stage -m "test: x"; [ $rc -eq 2 ] && grep -q 'default branch' <<<"$OUT" && ok "on main -> 2" || bad "main: rc=$rc $OUT"
reset_repo; git -C "$FIX" branch -q -D main
c fix T4 -m "test: x"; [ $rc -eq 74 ] && grep -q 'manual task' <<<"$OUT" && ok "a task without a component -> 74" || bad "T4: rc=$rc $OUT"

echo "── staging ──"
reset_repo; c fix T1 -m "test: x"
[ $rc -eq 2 ] && grep -q 'nothing staged' <<<"$OUT" && ok "nothing staged -> 2" || bad "nothing: rc=$rc $OUT"
edit scripts/dev/other.sh; git -C "$FIX" add scripts/dev/other.sh; edit scripts/dev/tool.sh; c fix T1 -m "test: x"
[ $rc -eq 2 ] && grep -q 'not (fully) staged: scripts/dev/tool.sh' <<<"$OUT" && ok "a declared file left unstaged -> 2" || bad "unstaged: rc=$rc $OUT"
git -C "$FIX" add scripts/dev/tool.sh; edit scripts/dev/tool.sh; c fix T1 -m "test: x"
[ $rc -eq 2 ] && grep -q 'half staged' <<<"$OUT" && ok "a half staged file -> 2" || bad "half: rc=$rc $OUT"
# R-1646: a list split by spaces staged only its first path and committed without the rest.
reset_repo; edit scripts/dev/tool.sh; edit scripts/dev/other.sh; verdict fix T15 approve; c fix T15 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q 'separate paths with commas' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "a Dateien: element with a space -> 2, no commit" || bad "T15: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; edit scripts/dev/other.sh; verdict fix T16 approve; c fix T16 --stage -m "test: x"
[ $rc -eq 0 ] && [ "$(git -C "$FIX" diff --name-only HEAD~1 HEAD -- scripts/dev | wc -l)" = 2 ] \
  && ok "a note in parentheses and Dateien: in the title stay allowed, both paths commit" || bad "T16: rc=$rc $OUT"
# R-1654: an element is a path, not a pathspec — a glob staged every file it matched.
reset_repo; edit scripts/dev/tool.sh; edit scripts/dev/other.sh; verdict fix T19 approve; c fix T19 --stage -m "test: x"
staged="$(git -C "$FIX" diff --staged --name-only)"
[ $rc -eq 2 ] && grep -q 'nothing staged' <<<"$OUT" && [ -z "$staged" ] && [ "$(heads)" = 1 ] \
  && ok "a glob in Dateien: stages nothing -> 2" || bad "T19: rc=$rc staged=[$staged] $OUT"
# Counter-check: a file that is named like the glob is staged, and only it.
reset_repo; printf 'echo star\n' > "$FIX/scripts/dev/*.sh"; edit scripts/dev/tool.sh
VERDICT_PATHS='scripts/dev/*.sh' verdict fix T19 approve
c fix T19 --stage -m "test: x"
files="$(git -C "$FIX" show --name-only --format= HEAD | sort | tr '\n' ' ')"
[ $rc -eq 0 ] && [ "$files" = "scripts/dev/*.sh tasks/fix.md " ] \
  && ok "the file literally named '*.sh' commits alone" || bad "T19 literal: rc=$rc files=[$files] $OUT"

echo "── test files ──"
reset_repo; rm "$FIX/scripts/tests/keep_test.sh"; verdict fix T5 approve; c fix T5 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'keep_test.sh is a test file' <<<"$OUT" && [ "$(heads)" = 1 ] && ok "a test file deleted without a declaration -> 3" || bad "T5: rc=$rc $OUT"
# A move to a name no runner collects is a deletion as well.
reset_repo; git -C "$FIX" mv scripts/tests/keep_test.sh scripts/tests/keep.txt; verdict fix T5 approve
c fix T5 -m "test: x"; [ $rc -eq 3 ] && grep -q 'keep_test.sh is a test file' <<<"$OUT" && ok "a test file renamed away -> 3" || bad "rename: rc=$rc $OUT"
reset_repo; rm "$FIX/apps/desktop/e2e/test/specs/login.live.js"; verdict fix T8 approve; c fix T8 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'login.live.js is a test file' <<<"$OUT" && ok "a desktop spec under test/ deleted -> 3" || bad "spec: rc=$rc $OUT"
reset_repo; rm "$FIX/scripts/tests/keep_test.sh"
printf 'Test-Löschung: scripts/tests/keep_test.sh::* — selbst erteilt\n' >> "$FIX/tasks/fix.md"; c fix T5 --stage -m "test: x"
[ $rc -eq 4 ] && grep -q 'differ from the committed ones' <<<"$OUT" && ok "a declaration that is not committed -> 4" || bad "uncommitted decl: rc=$rc $OUT"
reset_repo; rm "$FIX/scripts/tests/old_test.sh"; verdict fix T3 approve; c fix T3 --stage -m "chore: drop old"
[ $rc -eq 0 ] && ! git -C "$FIX" cat-file -e HEAD:scripts/tests/old_test.sh 2>/dev/null && ok "a declared deletion commits" || bad "T3: rc=$rc $OUT"
# R-1809: under a risk path the declaration is not enough, and [?] is no answer.
reset_repo; rm "$FIX/scripts/tests/gate_test.sh"; verdict fix T28 approve; c fix T28 --stage -m "chore: drop gate"
[ $rc -eq 3 ] && grep -q "names it: scripts/tests/gate_test.sh" <<<"$OUT" && [ "$(heads)" = 1 ] && [ ! -e "$FIX/.ah-out/verify-called.txt" ] \
  && ok "a deletion under a risk path without Kevin's item -> 3, before the Verify" || bad "T28: rc=$rc $OUT"
printf '\n## Entscheidungen\n- Kevin 2026-12-01: scripts/tests/gate_test.sh geht\n' >> "$FIX/tasks/fix.md"
c fix T28 --stage -m "chore: drop gate"
[ $rc -eq 3 ] && [ "$(heads)" = 1 ] && ok "an item that is not committed does not count -> 3" || bad "T28 uncommitted: rc=$rc $OUT"
git -C "$FIX" reset -q; git -C "$FIX" commit -qm "decision" -- tasks/fix.md
verdict fix T28 approve; c fix T28 --stage -m "chore: drop gate"
[ $rc -eq 0 ] && grep -q '^### T28 — .*  \[x\]$' "$FIX/tasks/fix.md" \
  && ok "with the committed item it closes" || bad "T28 decided: rc=$rc $OUT"

# A declaration under a ## section behind the last task belongs to no task, here T28's.
reset_repo; sed -i 's/^Test-Löschung: scripts\/tests\/gate_test/## Notizen\n&/' "$FIX/tasks/fix.md"
git -C "$FIX" commit -qm "moved" -- tasks/fix.md
rm "$FIX/scripts/tests/gate_test.sh"; sed -i '/^## Notizen/i Verify: bash scripts/dev/verify.sh scripts --strict' "$FIX/tasks/fix.md"
git -C "$FIX" commit -qm "verify" -- tasks/fix.md; verdict fix T28 approve; c fix T28 --stage -m "chore: drop gate"
[ $rc -eq 3 ] && grep -q "gate_test.sh is a test file and the commit deletes it" <<<"$OUT" \
  && ok "a declaration under a ## section declares nothing -> 3" || bad "T28 section: rc=$rc $OUT"

echo "── sec and verify ──"
reset_repo; printf 'tok=ghp_%s\n' "$(printf 'A1b2C3d4%.0s' 1 2 3 4 5)" >> "$FIX/scripts/dev/tool.sh"; verdict fix T1 approve
c fix T1 --stage -m "test: x"; [ $rc -eq 4 ] && grep -q 'a token pattern' <<<"$OUT" && [ "$(heads)" = 1 ] && ok "a token in the diff -> 4" || bad "token: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve
FIXTURE_VRC=1 c fix T1 --stage -m "test: x"; [ $rc -eq 3 ] && grep -q 'verify-red' <<<"$OUT" && [ "$(heads)" = 1 ] && ok "a red suite -> 3, no commit" || bad "red: rc=$rc $OUT"
FIXTURE_VRC=74 c fix T1 --stage -m "test: x"; [ $rc -eq 74 ] && ok "a suite that cannot run -> 74" || bad "74: rc=$rc $OUT"
FIXTURE_TOUCH=scripts/dev/new.txt c fix T1 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q 'tree changed while the suite ran' <<<"$OUT" && ok "the tree changed under the suite -> 2" || bad "tree: rc=$rc $OUT"
# An artifact left by an earlier run, of this very tree, is no evidence for a
# verify.sh that ends green without writing one (R-1819).
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve
mkdir -p "$FIX/.ah-out"
printf '{"layer": "quick", "passed": 7, "failed": 0, "skipped": 2, "tree_hash": "%s", "component": "scripts"}\n' \
  "$(cd "$FIX" && bash scripts/dev/tree-hash.sh)" > "$FIX/.ah-out/last-verify.json"
FIXTURE_NOART=1 c fix T1 --stage -m "test: x"
[ $rc -eq 74 ] && grep -q 'no run artifact' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "an old artifact does not stand in for a run that wrote none -> 74" || bad "stale artifact: rc=$rc heads=$(heads) $OUT"
# The check needs the hash the suite measures over this checkout. Client values
# left in the environment (iter.sh passes them to a box) would be stamped
# instead: set to the hash from before the run, they must not let a tree that
# changed under the suite pass as unchanged.
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve
before=$(cd "$FIX" && bash scripts/dev/tree-hash.sh)
AH_TREE_HASH="$before" AH_HEAD=1111111111111111111111111111111111111111 FIXTURE_TOUCH=scripts/dev/new.txt \
  c fix T1 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q 'tree changed while the suite ran' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "AH_TREE_HASH/AH_HEAD in the environment stay out of the suite — the changed tree still -> 2" \
  || bad "client values from the environment: rc=$rc heads=$(heads) $OUT"
reset_repo; edit scripts/dev/tool.sh; c fix T6 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q "does not name the task's component 'web'" <<<"$OUT" && ok "a Verify: line for another component -> 2" || bad "T6: rc=$rc $OUT"
# R-1631: several components are a set, each one in the Verify: line.
reset_repo; edit scripts/dev/tool.sh; verdict fix T17 approve; c fix T17 --stage -m "test: two"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "desktop-rs desktop-ui --strict" ] \
  && ok "two components in Komponente: and Verify: -> committed" || bad "T17: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T18 approve; c fix T18 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q "does not name the task's component 'desktop-rs'" <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "a Verify: line without one of the components -> 2" || bad "T18: rc=$rc $OUT"
# The words reach verify.sh unquoted when the Verify: line is prose: no options.
reset_repo; edit scripts/dev/tool.sh; verdict fix T20 approve; c fix T20 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q "has '--tree' — component names only" <<<"$OUT" && [ ! -e "$FIX/.ah-out/verify-called.txt" ] \
  && ok "an option in Komponente: -> 2 before any suite" || bad "T20: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh
verdict fix T2 approve; c fix T2 --stage -m "fix: narrow"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "server --strict -- tests/test_thing.py" ] \
  && ok "the Verify: line runs as it stands, with its test" || bad "T2: rc=$rc $(cat "$FIX/.ah-out/verify-called.txt") $OUT"
# R-2381: a narrow run says so in its evidence.
grep -qE '^Evidenz: run.sh\[quick\] server: 7 passed, 0 failed, 2 skipped, 0 test-skips \(-- tests/test_thing.py\) @[0-9a-f]+ ' \
  "$FIX/tasks/fix.md" && ok "the evidence of a narrow run names its arguments" \
  || bad "T2 evidence: $(grep '^Evidenz:' "$FIX/tasks/fix.md")"
# R-2383: the layer a run.sh line names is the layer it promises; the close runs quick.
reset_repo; edit scripts/dev/tool.sh; verdict fix T21 approve; c fix T21 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q "runs run.sh 'full' — task-close runs the quick layer only" <<<"$OUT" \
  && [ ! -e "$FIX/.ah-out/verify-called.txt" ] && [ "$(heads)" = 1 ] \
  && ok "a run.sh line with a heavier layer -> 2 before any suite" || bad "T21: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T22 approve; c fix T22 --stage -m "test: quick"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "scripts --strict" ] \
  && ok "a run.sh line in the quick layer runs its components" || bad "T22: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T24 approve; c fix T24 --stage -m "test: no layer"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "scripts --strict" ] \
  && ok "a run.sh line without a layer is quick, a --step value is no layer" || bad "T24: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T25 approve; c fix T25 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q "runs run.sh 'full'" <<<"$OUT" && [ ! -e "$FIX/.ah-out/verify-called.txt" ] \
  && [ "$(heads)" = 1 ] && ok "a layer after --only is still the layer -> 2" || bad "T25: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T26 approve; c fix T26 --stage -m "test: exclude"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "scripts --strict" ] \
  && ok "the step ids of --exclude are no layer and no component" || bad "T26: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T27 approve; c fix T27 --stage -m "test: quoted"
[ $rc -eq 2 ] && grep -q "with quotes" <<<"$OUT" && grep -q -- "-run TestA|TestB" <<<"$OUT" \
  && [ ! -e "$FIX/.ah-out/verify-called.txt" ] && [ "$(heads)" = 1 ] \
  && grep -q '^### T27 .*\[ \]$' "$FIX/tasks/fix.md" \
  && ok "quotes in the Verify: arguments -> 2 before the run, no box" || bad "T27: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T23 approve; c fix T23 --stage -m "test: rest"
[ $rc -eq 0 ] && [ "$(cat "$FIX/.ah-out/verify-called.txt")" = "scripts --strict" ] \
  && grep -qF '(not run: plus Handprobe  und bash scripts/dev/other.sh)' <<<"$OUT" \
  && ok "prose and a second command are named as not run" || bad "T23: rc=$rc $OUT"

echo "── the verdict ──"
reset_repo; edit scripts/dev/tool.sh; c fix T1 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'no verdict at .ah-out/review/fix/T1.verdict.json' <<<"$OUT" && ok "no verdict -> 3" || bad "none: rc=$rc $OUT"
verdict fix T1 approve 'now - 60 seconds'; c fix T1 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'older than scripts/dev/tool.sh' <<<"$OUT" && ok "a verdict older than a staged file -> 3" || bad "old: rc=$rc $OUT"
verdict fix T1 request_changes; c fix T1 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q "is 'request_changes', not approve" <<<"$OUT" && [ "$(heads)" = 1 ] && ok "request_changes -> 3" || bad "rc: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; VERDICT_TREE=none verdict fix T1 approve; c fix T1 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'carries no tree' <<<"$OUT" && [ "$(heads)" = 1 ] && ok "a verdict without tree -> 3" || bad "no tree: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve; edit scripts/dev/tool.sh
touch -d 'now + 10 seconds' "$FIX/.ah-out/review/fix/T1.verdict.json"; c fix T1 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'is not the one the reviewer judged' <<<"$OUT" && [ "$(heads)" = 1 ] \
  && ok "content changed after the verdict, mtime still newer -> 3" || bad "tree: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve; c fix T1 --stage -m "test: x"
[ $rc -eq 0 ] && [ "$(heads)" = 2 ] && ok "the judged tree closes" || bad "same tree: rc=$rc $OUT"
reset_repo; edit scripts/dev/tool.sh; c late T1 --stage -m "feat: late"
[ $rc -eq 0 ] && grep -q '^Review: am Ende' "$FIX/tasks/late.md" && ok "Review: am Ende commits without a verdict file" || bad "late: rc=$rc $OUT"
reset_repo; edit docs/guide.html; edit README.md; edit docs/admin/note.md; c fix T11 --stage -m "docs: guide"
[ $rc -eq 0 ] && grep -qF 'Review: am Ende (nur Doku, Branch-Review)' "$FIX/tasks/fix.md" \
  && ok "Task-Review: am Ende commits a docs-only task without a verdict file" || bad "T11: rc=$rc $OUT"
reset_repo; edit docs/guide.html; edit scripts/dev/tool.sh; c fix T12 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'and scripts/dev/tool.sh is not' <<<"$OUT" && grep -q 'no verdict at' <<<"$OUT" \
  && [ "$(heads)" = 1 ] && ok "Task-Review: am Ende on a task that stages code still needs a verdict -> 3" || bad "T12: rc=$rc $OUT"
verdict fix T12 approve; c fix T12 --stage -m "fix: with code"
[ $rc -eq 0 ] && ok "the same task commits with the reviewer's approve" || bad "T12 verdict: rc=$rc $OUT"
reset_repo; edit .claude/rules/x.md; c fix T13 --stage -m "test: x"
[ $rc -eq 3 ] && grep -q 'and .claude/rules/x.md is not' <<<"$OUT" && grep -q 'no verdict at' <<<"$OUT" \
  && ok "Task-Review: am Ende on a harness text -> 3" || bad "T13: rc=$rc $OUT"
# Each of these alone, staged by hand: the mark must not carry any of them.
t14() {  # t14 <label> <expected path in the message> — after the caller staged one change
  c fix T14 -m "test: x"
  [ $rc -eq 3 ] && grep -q "and $2 is not" <<<"$OUT" && grep -q 'no verdict at' <<<"$OUT" && [ "$(heads)" = 1 ] \
    && ok "Task-Review: am Ende on $1 still needs a verdict -> 3" || bad "T14 $1: rc=$rc $OUT"
}
reset_repo; edit .env.example; git -C "$FIX" add .env.example; t14 ".env.example (runtime defaults)" .env.example
reset_repo; edit docs/app.js; git -C "$FIX" add docs/app.js; t14 "code under docs/" docs/app.js
reset_repo; edit apps/x/CLAUDE.md; git -C "$FIX" add apps/x/CLAUDE.md; t14 "a nested CLAUDE.md" apps/x/CLAUDE.md
reset_repo; git -C "$FIX" mv CLAUDE.md docs/moved.md; t14 "a CLAUDE.md moved under docs/" CLAUDE.md
reset_repo; ln -s ../scripts/dev/tool.sh "$FIX/docs/link.md"; git -C "$FIX" add docs/link.md; t14 "a symlink named .md" docs/link.md

echo "── the commit ──"
reset_repo; edit scripts/dev/tool.sh; edit scripts/dev/other.sh
VERDICT_PATHS=scripts/dev/tool.sh verdict fix T1 approve
FIXTURE_STAGE=scripts/dev/other.sh c fix T1 --stage -m "test: x"
[ $rc -eq 2 ] && grep -q 'index changed under the run' <<<"$OUT" && ! grep -q '\[x\]' "$FIX/tasks/fix.md" \
  && ok "the index changed during the run -> 2, no box ticked" || bad "index: rc=$rc $OUT"
git -C "$FIX" reset -q -- scripts/dev/other.sh; VERDICT_PATHS=scripts/dev/tool.sh verdict fix T1 approve
FIXTURE_SKIPS='["tests/test_a.py::test_x", "tests/test_b.py::test_y"]' c fix T1 --stage -m "feat: one"
files="$(git -C "$FIX" show --name-only --format= HEAD | sort | tr '\n' ' ')"
[ $rc -eq 0 ] && [ "$(heads)" = 2 ] && [ "$files" = "scripts/dev/tool.sh tasks/fix.md " ] \
  && ok "one commit: the task's file and the ledger, nothing else" || bad "commit: rc=$rc files=[$files] $OUT"
grep -q '^### T1 — eine Aufgabe  \[x\]' "$FIX/tasks/fix.md" \
  && grep -qE '^Evidenz: run.sh\[quick\] scripts: 7 passed, 0 failed, 2 skipped, 2 test-skips @[0-9a-f]+ ' "$FIX/tasks/fix.md" \
  && grep -qF 'Review: approve (.ah-out/review/fix/T1.verdict.json)' "$FIX/tasks/fix.md" \
  && ok "the box, the summary line as evidence, the review line" || bad "ledger: $(sed -n '/T1 —/,/T2 —/p' "$FIX/tasks/fix.md")"
git -C "$FIX" diff --quiet -- scripts/dev/other.sh && bad "an unrelated edit went missing" || ok "an unrelated edit stays in the worktree"
reset_repo; edit scripts/dev/tool.sh; c late T1 --stage -m "feat: last"
grep -q '^Status: bereit' "$FIX/tasks/late.md" && ok "the last open task moves aktiv to bereit" || bad "bereit: $(head -2 "$FIX/tasks/late.md")"
reset_repo; sed -i 's/::\* — alt/::* — neu/' "$FIX/tasks/other.md"; verdict fix T7 approve; c fix T7 --stage -m "test: x"
[ $rc -eq 4 ] && [ "$(heads)" = 1 ] && grep -q 'taken back' <<<"$OUT" && ok "a commit that changes a Test-Löschung: line is taken back -> 4" || bad "T7: rc=$rc $OUT"

echo "── repeatable ──"
reset_repo; edit scripts/dev/tool.sh; verdict fix T1 approve
git -C "$FIX" config core.hooksPath "$WORK/redhook"; c fix T1 --stage -m "feat: again"
[ $rc -eq 74 ] && grep -q 'git commit failed' <<<"$OUT" && [ "$(heads)" = 1 ] && ok "a failing commit -> 74, nothing committed" || bad "hook: rc=$rc $OUT"
git -C "$FIX" config core.hooksPath "$WORK/nohooks"; printf 'feat: from a file\n' > "$WORK/msg"
c fix T1 --stage --message-file "$WORK/msg"
[ $rc -eq 0 ] && [ "$(heads)" = 2 ] && [ "$(grep -c '^Evidenz:' "$FIX/tasks/fix.md")" = 1 ] \
  && [ "$(git -C "$FIX" log -1 --format=%s)" = "feat: from a file" ] \
  && ok "the second run commits once, with one evidence line and the message file" || bad "again: rc=$rc $OUT"

echo "── registration ──"
# In a variable first: under pipefail, grep -q may end the pipe before sed has written.
LIST="$(sed -n '/^AH_SCRIPT_TESTS_DEFAULT=/,/"$/p' "$REPO_ROOT/scripts/tests/run.sh")"
grep -qw 'task_close_test' <<<"$LIST" && ok "task_close_test is registered in AH_SCRIPT_TESTS_DEFAULT" || bad "not registered"

echo "task_close_test: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
