#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# ledger.sh — the one way a task's state changes in tasks/<slug>.md.
#
#   bash scripts/dev/ledger.sh start <ledger> <id>
#   bash scripts/dev/ledger.sh mark-done <ledger> <id> --evidence "<summary>" [--note "…"] [--review "…"]
#   bash scripts/dev/ledger.sh mark-skip <ledger> <id> "<reason>"
#   bash scripts/dev/ledger.sh mark-question <ledger> <id> "<question>"
#   bash scripts/dev/ledger.sh set-files <ledger> <id> <path…>
#   bash scripts/dev/ledger.sh status [<ledger> <value>]
#   bash scripts/dev/ledger.sh lint <ledger>
#
# The ledger is the only truth about progress (CLAUDE.md §2), which is why the
# writing happens here and not in a model's editor: `mark-done` refuses to tick a
# box without the summary line of the run that proves it, and from stage 4 on
# `task-close.sh` is the only caller that has one.
#
# <ledger> is a path (tasks/foo.md) or just the slug (foo). <id> is the task id
# as it stands in its heading (`### T3 — …` -> T3). grep/sed/awk only: this runs
# on the runner user's box, which has no toolchain beyond python, git and shell.
#
# Free text (notes, reasons, evidence) reaches awk through the
# ENVIRONMENT, never through `-v` or a sed pattern: awk resolves backslash
# escapes in a -v value, so a Windows path in a question would have torn the
# heading into two lines, and a `&` or `|` in a note would have been read as
# sed syntax.
#
# Exit: 0 ok · 1 lint found an error · 2 usage, unknown ledger or unknown task

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)" || exit 2
cd "$ROOT" || exit 2

STATES="geplant freigegeben aktiv bereit erledigt blockiert"

usage() { sed -n '/^#   bash scripts\/dev\/ledger.sh start/,/^# The ledger is/p' "$0" \
  | sed '$d; s/^# \{0,1\}//'; }
die() { echo "ledger.sh: $*" >&2; exit 2; }

ledger_path() {
  local l="${1:-}"
  [ -n "$l" ] || die "which ledger?"
  case "$l" in */*) ;; *) l="tasks/$l" ;; esac
  case "$l" in *.md) ;; *) l="$l.md" ;; esac
  [ -f "$l" ] || die "no such ledger: $l"
  printf '%s\n' "$l"
}

check_id() {
  case "$1" in
    *[!A-Za-z0-9._-]*|"") die "not a task id: $1" ;;
  esac
}

have_task() { grep -qE "^###[[:space:]]+$2([[:space:]]|\$)" "$1"; }

# Rewrite through a temp file: a half-written ledger is the one file this project
# cannot reconstruct from anywhere else. The temp copy is removed only after the
# content is safely in place, and an empty result is refused outright — a ledger
# emptied by a failed awk would look like a finished one.
apply() {  # apply <file> <awk-program>   (values come from the environment)
  local f="$1" prog="$2" tmp
  tmp="$(mktemp)" || die "mktemp failed"
  if ! awk "$prog" "$f" > "$tmp" || [ ! -s "$tmp" ]; then
    rm -f "$tmp"; return 1
  fi
  if ! cat "$tmp" > "$f"; then
    echo "ledger.sh: could not write $f — the new content is kept at $tmp" >&2
    return 1
  fi
  rm -f "$tmp"
}

# ── the marker in the heading ────────────────────────────────────────────────
MARK_PROG='
BEGIN { id = ENVIRON["L_ID"]; mark = ENVIRON["L_MARK"]; note = ENVIRON["L_NOTE"]; done = 0 }
{
  if (!done && $0 ~ "^###[ \t]+" id "([ \t]|$)") {
    line = $0
    # Everything from the state box on is replaced, so re-marking a task does
    # not leave the previous note standing next to the new one.
    sub(/[ \t]*\[[ x~?]\].*$/, "", line)
    line = line "  " mark
    if (note != "") line = line " (" note ")"
    print line; done = 1; next
  }
  print
}
END { if (!done) exit 3 }'

mark() {  # mark <file> <id> <marker> <note>
  L_ID="$2" L_MARK="$3" L_NOTE="$4" apply "$1" "$MARK_PROG" \
    || die "no task $2 in $1"
}

# ── the Evidenz:/Review: lines under the heading ─────────────────────────────
EVIDENCE_PROG='
function emit() {
  if (ev != "") print "Evidenz: " ev
  if (rv != "") print "Review: " rv
}
BEGIN { id = ENVIRON["L_ID"]; ev = ENVIRON["L_EV"]; rv = ENVIRON["L_RV"] }
{
  if (pending) {
    pending = 0
    # Right under Komponente:/Dateien: when there is one, directly under the
    # heading when there is not.
    if ($0 ~ /^Komponente:/) { print; emit(); next }
    emit()
  }
  if ($0 ~ "^###[ \t]+" id "([ \t]|$)") { insec = 1; pending = 1; print; next }
  if (insec && ($0 ~ /^Evidenz:/ || $0 ~ /^Review:/)) next   # replace, never stack
  if (insec && ($0 ~ /^###[ \t]/ || $0 ~ /^## /)) insec = 0
  print
}
END { if (pending) emit() }'

# ── a test deleted under a risk path (R-0578) ────────────────────────────────
# The list as the worktree, HEAD and the branch point have it, all together: a
# branch that strikes a line must not escape by it (review.sh risk, R-1810).
# Without a list (a fixture tree) there is nothing to match.
risk_patterns() {
  local f=scripts/dev/review-risk.txt b
  cat "$f" 2>/dev/null
  git show "HEAD:$f" 2>/dev/null
  for b in origin/main main; do
    b="$(git merge-base "$b" HEAD 2>/dev/null)" || continue
    git show "$b:$f" 2>/dev/null; break
  done
}

# risk_undecided <file> [<id>] -> "<id>\t<deleted file>" per Test-Löschung: under
# a risk path without Kevin's word on that very file. With an <id> only this
# task, and [?] is no excuse: it lets a plan pass, not a tick (R-1809).
# A declaration under a ## section belongs to no task and has the id "-".
risk_undecided() {
  local file="$1" only="${2-}" patterns decided id asked f pat
  patterns="$(risk_patterns | grep -v '^[[:space:]]*#' | grep -v '^[[:space:]]*$' | sort -u)"
  [ -n "$patterns" ] || return 0
  decided="$(awk '
    /^## / { on = ($0 ~ /^## Entscheidungen/); if (item != "") print item; item = ""; next }
    /^###/ { if (item != "") print item; item = ""; on = 0; next }
    on && /^- / { if (item != "") print item; item = $0; next }
    on && /^[ \t]+[^ \t]/ && item != "" { item = item " " $0 }
    END { if (item != "") print item }' "$file" \
    | grep -E '^- Kevin [0123456789]{4}-[0123456789]{2}-[0123456789]{2}:' || true)"
  while IFS=$'\t' read -r id asked f; do
    [ -n "$f" ] || continue
    if [ -n "$only" ]; then
      [ "$id" = "$only" ] || continue
    elif [ "$id" = - ]; then
      printf '%s\t%s\n' "$id" "$f"; continue
    elif [ "$asked" = 1 ]; then
      continue
    fi
    while IFS= read -r pat; do
      case "$pat" in */) pat="$pat*" ;; esac
      # shellcheck disable=SC2254  # the list IS patterns
      case "$f" in
        $pat) names_file "$f" <<<"$decided" || printf '%s\t%s\n' "$id" "$f"; break ;;
      esac
    done <<<"$patterns"
  done < <(awk '
    BEGIN { id = "-" }
    # The state is the last box of the heading: a title may quote one (R-1808).
    /^###[ \t]/ {
      id = $2; asked = 0; t = $0
      while (match(t, /\[[ x~?]\]/)) { asked = (substr(t, RSTART, 3) == "[?]"); t = substr(t, RSTART + 3) }
      next
    }
    /^## / { id = "-"; asked = 0 }
    sub(/^Test-Löschung:[[:space:]]*/, "") {
      n = split($0, part, /;[ \t]*/)
      for (i = 1; i <= n; i++) if ((j = index(part[i], "::")) > 1) {
        f = substr(part[i], 1, j - 1); sub(/^[[:space:]]+/, "", f); print id "\t" asked "\t" f
      }
    }' "$file")
}

# names_file <path> < text -> 0 if the text names exactly this path: a word on
# `x_test.go.orig` or `old/x_test.go` is none on `x_test.go` (R-1808). A full
# stop may follow, as at the end of a sentence.
names_file() {
  L_PATH="$1" awk '
    BEGIN { path = ENVIRON["L_PATH"]; hit = 0 }
    {
      line = $0
      while ((i = index(line, path)) > 0) {
        before = (i > 1) ? substr(line, i - 1, 1) : " "
        after = substr(line, i + length(path))
        if (before !~ /[A-Za-z0-9_.~\/-]/ && after !~ /^\.?[A-Za-z0-9_~\/-]/) hit = 1
        line = substr(line, i + 1)
      }
    }
    END { exit !hit }'
}

# ── verbs ────────────────────────────────────────────────────────────────────
CMD="${1-}"; [ $# -gt 0 ] && shift

case "$CMD" in
  start)
    LEDGER="$(ledger_path "${1-}")" || exit 2
    ID="${2-}"; [ -n "$ID" ] || die "start needs a task id"; check_id "$ID"
    have_task "$LEDGER" "$ID" || die "no task $ID in $LEDGER"
    # The component and file list of the task, as the ledger states them: what
    # the scope check (review.sh) later holds the staged paths against.
    LINE="$(L_ID="$ID" awk '
      BEGIN { id = ENVIRON["L_ID"] }
      $0 ~ "^###[ \t]+" id "([ \t]|$)" { insec = 1; next }
      insec && /^Komponente:/ { print; exit }
      insec && (/^###[ \t]/ || /^## /) { exit }' "$LEDGER")"
    KOMP="$(sed -n 's/^Komponente:[[:space:]]*\([^·]*\).*/\1/p' <<<"$LINE" | sed 's/[[:space:]]*$//')"
    FILES="$(sed -n 's/.*Dateien:[[:space:]]*//p' <<<"$LINE")"
    mkdir -p "$ROOT/.vm" || die "cannot create .vm"
    printf '%s\t%s\t%s\t%s\n' "$LEDGER" "$ID" "$KOMP" "$FILES" > "$ROOT/.vm/active-task"
    echo "active task: $ID ($LEDGER) · component: ${KOMP:-?} · files: ${FILES:-?}"
    ;;

  mark-done)
    LEDGER="$(ledger_path "${1-}")" || exit 2
    ID="${2-}"; [ -n "$ID" ] || die "mark-done needs a task id"; check_id "$ID"
    shift 2
    NOTE="" EVIDENCE="" REVIEW=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --note)     shift; NOTE="${1-}" ;;
        --evidence) shift; EVIDENCE="${1-}" ;;
        --review)   shift; REVIEW="${1-}" ;;
        *) die "unknown flag for mark-done: $1" ;;
      esac
      shift 2>/dev/null || break
    done
    # The whole point of this verb: a green box without the run that made it
    # green is the failure mode this stage exists to end.
    [ -n "$EVIDENCE" ] || die "mark-done needs --evidence \"<summary line of the run>\""
    have_task "$LEDGER" "$ID" || die "no task $ID in $LEDGER"
    UNDECIDED="$(risk_undecided "$LEDGER" "$ID" | cut -f2 | paste -sd' ' -)"
    [ -z "$UNDECIDED" ] \
      || die "$ID deletes a test under a risk path without Kevin's word on it: $UNDECIDED (a Kevin JJJJ-MM-TT: item under ## Entscheidungen naming the file)"
    mark "$LEDGER" "$ID" "[x]" "$NOTE"
    L_ID="$ID" L_EV="$EVIDENCE" L_RV="$REVIEW" apply "$LEDGER" "$EVIDENCE_PROG" \
      || die "could not write the evidence lines"
    echo "$ID: [x] in $LEDGER"
    ;;

  # For task-close.sh, which hands in the committed ledger: what mark-done refuses.
  risk-undecided)
    [ -f "${1-}" ] || die "risk-undecided needs a file"
    ID="${2-}"; [ -n "$ID" ] || die "risk-undecided needs a task id"; check_id "$ID"
    risk_undecided "$1" "$ID" | cut -f2
    ;;

  mark-skip|mark-question)
    LEDGER="$(ledger_path "${1-}")" || exit 2
    ID="${2-}"; REASON="${3-}"
    [ -n "$ID" ] || die "$CMD needs a task id"; check_id "$ID"
    [ -n "$REASON" ] || die "$CMD needs a reason in quotes"
    have_task "$LEDGER" "$ID" || die "no task $ID in $LEDGER"
    if [ "$CMD" = mark-skip ]; then M="[~]"; else M="[?]"; fi
    mark "$LEDGER" "$ID" "$M" "$REASON"
    echo "$ID: $M in $LEDGER"
    ;;

  set-files)
    LEDGER="$(ledger_path "${1-}")" || exit 2
    ID="${2-}"; [ -n "$ID" ] || die "set-files needs a task id"; check_id "$ID"
    shift 2
    [ $# -gt 0 ] || die "set-files needs at least one path"
    have_task "$LEDGER" "$ID" || die "no task $ID in $LEDGER"
    L_ID="$ID" L_ADD="$*" apply "$LEDGER" '
      BEGIN { id = ENVIRON["L_ID"]; add = ENVIRON["L_ADD"] }
      {
        if ($0 ~ "^###[ \t]+" id "([ \t]|$)") { insec = 1; print; next }
        if (insec && $0 ~ /^Komponente:/) {
          n = split(add, want, " ")
          line = $0
          if (line !~ /Dateien:/) line = line " · Dateien:"
          for (i = 1; i <= n; i++)
            # Substring check on purpose: the list carries notes like
            # "scripts/tests/run.sh (Registrierung)", and a path already there
            # in any shape must not be added a second time.
            if (index(line, want[i]) == 0) line = line ", " want[i]
          sub(/Dateien:[ \t]*,[ \t]*/, "Dateien: ", line)
          print line; insec = 0; hit = 1; next
        }
        if (insec && ($0 ~ /^###[ \t]/ || $0 ~ /^## /)) insec = 0
        print
      }
      # A task without a Komponente: line has nowhere to put the paths, and a
      # silent no-op here would look exactly like a successful extension.
      END { if (!hit) exit 3 }' \
      || die "task $ID has no 'Komponente: … · Dateien: …' line to extend"
    grep -A1 -E "^###[[:space:]]+$ID([[:space:]]|\$)" "$LEDGER" | sed -n 2p
    ;;

  status)
    if [ $# -eq 0 ]; then
      # The overview every session starts from: one line per ledger, the state
      # first, then how much of it is still open.
      for f in tasks/*.md; do
        [ -f "$f" ] || continue
        [ "$f" = "tasks/README.md" ] && continue   # the conventions, not a ledger
        st="$(sed -n 's/^Status:[[:space:]]*\([a-zä]*\).*/\1/p' "$f" | head -n1)"
        printf '%-34s %-12s %s\n' "$f" "${st:-?}" \
          "$(awk '
             /^###[ \t]/ {
               if ($0 ~ /\[x\]/) x++; else if ($0 ~ /\[~\]/) s++
               else if ($0 ~ /\[\?\]/) q++; else if ($0 ~ /\[ \]/) o++
             }
             END { printf "offen %d · fertig %d · übersprungen %d · Frage %d", o, x, s, q }' "$f")"
      done
      exit 0
    fi
    LEDGER="$(ledger_path "${1-}")" || exit 2
    VALUE="${2-}"; [ -n "$VALUE" ] || die "status needs a value ($STATES)"
    case " $STATES " in *" $VALUE "*) ;; *) die "unknown status: $VALUE (of $STATES)" ;; esac
    grep -qE '^Status:' "$LEDGER" || die "$LEDGER has no Status: line"
    L_VALUE="$VALUE" apply "$LEDGER" '
      BEGIN { value = ENVIRON["L_VALUE"] }
      !done && /^Status:/ { sub(/^Status:[ \t]*[^ \t·]*/, "Status: " value); done = 1 }
      { print }' || die "could not set the status"
    sed -n '/^Status:/{p;q}' "$LEDGER"
    ;;

  lint)
    LEDGER="$(ledger_path "${1-}")" || exit 2
    RC=0 WARNINGS=0
    # An env prefix in a Verify: line cannot be covered by a Bash allow-rule
    # (CLAUDE.md §7) — the run would prompt, and in an autonomous run it would
    # simply stop. Also after a `&&` and behind `env`, where it hides just as well.
    while IFS= read -r line; do
      echo "ERROR  Verify: line with an env prefix (an allow-rule never matches one): $line" >&2
      RC=1
    done < <(grep -E '^Verify:([[:space:]]+|.*(&&|;)[[:space:]]*)([A-Z_][A-Z0-9_]*=|source |\. )|^Verify:.*[[:space:]]env[[:space:]]+[A-Z_]+=' "$LEDGER")

    # task-close.sh stages one path per comma element, read like it reads them
    # (the first Komponente:/Dateien: field line of a task, notes in parentheses dropped): an
    # element with a space would commit its first path without the rest (R-1646).
    while IFS= read -r msg; do
      echo "ERROR  $msg" >&2
      RC=1
    done < <(awk '
      /^###[ \t]/ { id = $2; seen = 0; next }
      /^## / { id = "" }
      id != "" && !seen && /^(Komponente:.*)?Dateien:/ {
        seen = 1; line = $0
        sub(/.*Dateien:[ \t]*/, "", line); gsub(/\([^)]*\)/, "", line)
        n = split(line, el, ",")
        for (i = 1; i <= n; i++) {
          e = el[i]; gsub(/^[ \t]+|[ \t]+$/, "", e)
          if (e ~ /[ \t]/) print id ": Dateien: element \x27" e "\x27 has a space - separate paths with commas, notes go in parentheses"
        }
      }' "$LEDGER")

    # A ticked box whose run left no summary line is exactly the claim this
    # stage stopped accepting.
    while IFS= read -r warn; do
      echo "WARN   $warn" >&2
      WARNINGS=$((WARNINGS + 1))
    done < <(awk '
      function flush() { if (open && !ev) print id ": [x] without an Evidenz: line" }
      /^###[ \t]/ { flush(); open = ($0 ~ /\[x\]/); id = $2; ev = 0; next }
      open && /^Evidenz:/ { ev = 1 }
      /^## / { flush(); open = 0 }
      END { flush() }' "$LEDGER")

    # A declared test deletion (R-0206) needs the test and a reason: task-close.sh
    # lets a test go only for the <file>::<test> named in a committed
    # Test-Löschung: line, and a deletion nobody can explain is the one thing it
    # exists to stop.
    while IFS= read -r entry; do
      echo "ERROR  Test-Löschung: '$entry' is not <file>::<test> — <reason>" >&2
      RC=1
    done < <(sed -n "s/^Test-Löschung:[[:space:]]*//p" "$LEDGER" \
      | sed -E 's/;[[:space:]]*([^[:space:];:]+::)/\n\1/g' \
      | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v '^$' \
      | grep -vE '^[^[:space:]:]+::[^—]*[^[:space:]—][[:space:]]+—[[:space:]]+[^[:space:]]')
    # A test deleted under a risk path (scripts/dev/review-risk.txt) is Kevin's
    # to decide, not a line in the gate report (R-0578): the task waits on [?],
    # or a `Kevin JJJJ-MM-TT:` item under ## Entscheidungen names the file.
    # A ledger that is erledigt is history, decided under the rule of its day.
    if [ "$(sed -n '/^Status:/{s/^Status:[ \t]*//;s/[ \t·].*//;p;q}' "$LEDGER")" != erledigt ]; then
      while IFS=$'\t' read -r id file; do
        if [ "$id" = - ]; then
          echo "ERROR  Test-Löschung outside a task (under a ## section): $file" >&2
        else
          echo "ERROR  $id: Test-Löschung under a risk path ($file): [?] on the task, or a Kevin JJJJ-MM-TT: item under ## Entscheidungen naming it" >&2
        fi
        RC=1
      done < <(risk_undecided "$LEDGER")
    fi

    # One line per task: the gate reads only the first (review.sh
    # task_field), so a second one would announce nothing (R-0297).
    while IFS= read -r msg; do
      echo "ERROR  $msg" >&2
      RC=1
    done < <(awk '
      /^###[ \t]/ { id = $2; next }
      /^## / { id = "" }
      id != "" && match($0, /^Test-Löschung:/) {
        f = substr($0, 1, RLENGTH - 1)
        if (++n[id, f] == 2) print id ": two " f ": lines — a task declares them on one line; join the entries with ; (tasks/README.md)"
      }' "$LEDGER")

    # Heavy: none | linux-full | scenario <flags> | windows replaces Fast-Suite: and
    # Warm-Profil: (tasks/README.md). A free Heavy: text beside the old fields is
    # how every ledger before stage 5b noted it, and stays valid; the new value
    # beside them is two answers to one question.
    while IFS= read -r msg; do
      echo "ERROR  $msg" >&2
      RC=1
    done < <(awk '
      /^###[ \t]/ { exit }
      /^Heavy:/ && !seen { seen = 1; heavy = $0; sub(/^Heavy:[ \t]*/, "", heavy) }
      # The old fields as fields: at the start of a line, or after the · of a
      # combined head line — not the word inside some other line.
      /^Fast-Suite:/ || /^Warm-Profil:/ || /·[ \t]*(Fast-Suite|Warm-Profil):/ { old = 1 }
      END {
        if (!seen) exit
        n = split(heavy, w, /[ \t]+/); kw = (n > 0) ? w[1] : ""
        sub(/[;,.]+$/, "", kw)  # `none; …` means none
        if (kw ~ /^(none|linux-full|scenario|windows)$/) {
          if (kw == "scenario" && w[2] !~ /^-/) print "Heavy: scenario needs its flags (scenario --agents N …)"
          if (old) print "Heavy: " kw " beside Fast-Suite:/Warm-Profil: — the new field replaces them"
        } else if (!old) print "Heavy: \047" heavy "\047 is not none | linux-full | scenario <flags> | windows"
      }' "$LEDGER")

    # The proof fields (tasks/README.md, "Beweis-Konvention") are optional; where a
    # task carries one, the part a script will read has to have its form.
    while IFS= read -r msg; do
      echo "ERROR  $msg" >&2
      RC=1
    done < <(awk '
      function value(f,   v) { v = $0; sub("^" f ":[ \t]*", "", v); split(v, w, /[ \t]+/); return w[1] }
      /^Orakel:/ {
        v = value("Orakel")
        if (v !~ /^(crash|contract|property|differential|mutation-sample|coverage|analyzer|metric)$/)
          printf "line %d: Orakel: \047%s\047 is not crash|contract|property|differential|mutation-sample|coverage|analyzer|metric\n", NR, v
      }
      /^Dedup-Key:/ {
        v = value("Dedup-Key")
        # The keys of the roadmap: the full <klasse>:<komponente>:<datei>:<symbol>, and
        # the short ones heavy.sh files (reg:<step>, rel:deps-audit) that --kurz copies.
        if (v !~ /^(sec|reg|rel|bug|feat|ref|idee):.+$/)
          printf "line %d: Dedup-Key: \047%s\047 is not <klasse>:<rest> (klasse sec|reg|rel|bug|feat|ref|idee)\n", NR, v
      }
      /^HEAD:/ {
        v = value("HEAD")
        if (v !~ /^[0-9a-f]+$/ || length(v) < 7 || length(v) > 40)
          printf "line %d: HEAD: \047%s\047 is not a commit SHA\n", NR, v
      }' "$LEDGER")

    # `Doku: → T<n>` hands a task's documentation to the docs task of the same
    # ledger (tasks/README.md); a reference to no task there would leave it open
    # nowhere, and the docs would never be due.
    while IFS= read -r msg; do
      echo "ERROR  $msg" >&2
      RC=1
    done < <(awk '
      /^###[ \t]/ { have[$2] = 1; id = $2; next }
      /^## / { id = "" }
      id != "" && /^Doku:[ \t]*→/ {
        rest = $0; sub(/^Doku:[ \t]*→[ \t]*/, "", rest); split(rest, w, /[^A-Za-z0-9]+/)
        ref[id] = w[1]; line[id] = NR
      }
      END { for (t in ref) if (!(ref[t] in have) || ref[t] == t)
              printf "line %d: %s: Doku: → \047%s\047 names no other task of this ledger\n", line[t], t, ref[t] }' "$LEDGER")

    # What a planning agent wrapped around its output and left in the plan (R-0165):
    # the closing tag of content, invoke or parameter, the closing tag of the hull of
    # a tool call or of its returned output (function_calls, result, output; R-0195),
    # or an opening invoke or parameter tag with a name. In the ledger and in the spec its Spec: line names
    # under docs/features/, the two files the gate commits.
    LINTED=("$LEDGER")
    # The first docs/features/ path anywhere in the head's Spec: line, in backticks too.
    SPEC="$(sed -n '/^###[[:space:]]/q; /^Spec:/p' "$LEDGER" | head -n 1 | grep -oE 'docs/features/[A-Za-z0-9._/-]+\.md' | head -n 1)"
    if [ -n "$SPEC" ]; then
      # The checkout the ledger lies in; named as the gate names it when that is this one.
      SBASE="$(cd "$(dirname "$LEDGER")/.." && pwd)"
      [ "$SBASE" = "$ROOT" ] || SPEC="$SBASE/$SPEC"
      [ ! -f "$SPEC" ] || LINTED+=("$SPEC")
    fi
    for f in "${LINTED[@]}"; do
      while IFS= read -r n; do
        echo "ERROR  $f:$n: a remnant of a tool call (R-0165) — text a planning agent wrapped around the plan" >&2
        RC=1
      done < <(awk '/<\/([A-Za-z_]+:)?(content|invoke|parameter|function_calls|result|output)>|<([A-Za-z_]+:)?(invoke|parameter)[ \t]+name=/ { print NR }' "$f")
    done

    if grep -qE '^Status:[[:space:]]*aktiv' "$LEDGER" && ! grep -qE '^###.*\[ \]' "$LEDGER"; then
      echo "ERROR  Status: aktiv, but no open [ ] task left (tasks/README.md: the invariant)" >&2
      RC=1
    fi
    if [ "$RC" -eq 0 ]; then
      if [ "$WARNINGS" -gt 0 ]; then echo "lint: $LEDGER ok ($WARNINGS warning(s))"
      else echo "lint: $LEDGER ok"; fi
    fi
    exit "$RC"
    ;;

  -h|--help) usage ;;
  "") echo "ledger.sh needs a verb" >&2; usage >&2; exit 2 ;;
  *)  echo "unknown verb: $CMD" >&2; usage >&2; exit 2 ;;
esac
