<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-10 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-10 · Review: pro Task
Spec: docs/features/kern-deps-10.md (Roadmap R-1915, R-1916)
Heavy: linux-full — die wdio-Kette treibt die Desktop-GUI-E2E; ob die Specs mit ihr laufen, zeigt nur der Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-07: R-1915 und R-1916 angenommen.
- R-1915 über `overrides` (`glob ^14.0.7`, `minimatch ^11.0.10`) statt `npm audit fix --force`: das schlüge einen
  Major-Rückschritt auf `@wdio/mocha-framework` 9 vor; `mocha` 12.0.3 und `readdir-glob` 3.0.0 haben keine Version
  mit behobener Abhängigkeit. Ihre Aufrufe (`glob.sync`, `glob.hasMagic`, `minimatch()`, `Minimatch#match`) ändern
  glob 14 und minimatch 11 laut Changelog nicht.
- R-1916 als Regel in `DEVELOPMENT.md`, ohne Werkzeug (ein Skript oder Hook wäre ein Harness-Pfad); 7 Tage, damit
  ein Wochenlauf und ein Dependency Audit dazwischen liegen.

## Tasks

### T1 — R-1915: wdio-Kette und Overrides in apps/desktop/e2e  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/package.json, apps/desktop/e2e/package-lock.json, changelog.d/kern-deps-10.md
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped @dfba4ce34 2026-12-07T12:07:19+01:00
Review: approve (.ah-out/review/kern-deps-10/T1.verdict.json)
Änderung: `@wdio/*` und `webdriverio` auf 10.2.0 (`@wdio/junit-reporter` exakt, die übrigen `^`), `overrides`
`glob ^14.0.7` und `minimatch ^11.0.10`; Lockfile mit `npm install --package-lock-only --ignore-scripts
--before=2026-12-01`. `npm audit` meldet danach keine Vulnerability. Fragment unter `### Security`.
Beweis: `npm audit` auf einer Kopie von apps/desktop/e2e/package-lock.json@e61f40648: 15 vulnerabilities (14 moderate,
1 high: ws GHSA-37g9-w4hg-h9qr); Probe mit dieser Änderung: 0.
HEAD: e61f40648
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: changelog.d/kern-deps-10.md

### T2 — R-1916: Abklingzeit für Dependency-Bumps  [x]
Komponente: scripts · Dateien: DEVELOPMENT.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @edfefeeff 2026-12-07T12:34:28+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Im Absatz „Dependency-Updates laufen agent-getrieben“ die Regel: eine Version, die ein Bump neu ins
Lockfile bringt, ist mindestens 7 Tage veröffentlicht; npm über `--before=<Datum>`, pip/cargo/go über das
Veröffentlichungsdatum im Registry; Ausnahme Sicherheitsfix, dessen behobene Versionen alle jünger sind (dann die älteste behobene), begründet im Commit-Body.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: DEVELOPMENT.md
Task-Review: am Ende
