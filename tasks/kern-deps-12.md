<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-12 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-12 · Review: am Ende
Spec: Roadmap R-2532
Heavy: linux-full — Web-Bundle im Server-Image und Desktop-UI im Binary; kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Semantik: docs/developer/cicd.html:43 — „<code>npm audit</code> (Web, Desktop-UI und die Desktop-E2E-Specs unter <code>apps/desktop/e2e/</code>)“ im wöchentlichen Audit, der bei einem Fund rot ist.

## Entscheidungen
- Kevin 2026-12-23 R-2532: angenommen („Du darfst alles entscheiden“, Empfehlung der Session).
- 2026-12-23: Die Funde in `apps/desktop/e2e` (domutils, parse5, css-what über cheerio aus webdriverio 10.2.0, dem neuesten Release) haben keinen Fix ohne Downgrade auf webdriverio 8 (`npm audit fix --force`); sie fahren nicht mit, eigene Zeile wie R-1554.

## Tasks

### T1 — R-2532: vite, semver und postcss-selector-parser im Web-Panel heben  [x]
Komponente: web · Dateien: apps/web/package-lock.json, changelog.d/kern-deps-12.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @ecc484016 2026-12-23T13:53:18+01:00
Review: am Ende (Branch-Review)
Änderung: `npm audit fix` in `apps/web` (nur der Lockfile; vite 8.3.0–8.3.6 GHSA-p4f5-76q4-ffq7 critical, semver und postcss-selector-parser moderate); danach `npm audit --audit-level=high` rc 0. Fragment `changelog.d/kern-deps-12.md` unter `### Security`.
Beweis: Dependency Audit 2026-12-21 (gh run 50829508308, Job npm audit); lokal `npm audit --package-lock-only` in `apps/web` auf origin/main: 3 vulnerabilities (2 moderate, 1 critical).
Verify: bash scripts/dev/verify.sh web --strict
Doku: changelog.d/kern-deps-12.md

### T2 — R-2532: dieselben Pakete in der Desktop-UI  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/package-lock.json
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @a32a4df08 2026-12-23T14:06:40+01:00
Review: am Ende (Branch-Review)
Änderung: `npm audit fix` in `apps/desktop/ui` (nur der Lockfile); danach `npm audit --audit-level=high` rc 0.
Beweis: wie T1, `apps/desktop/ui`: 3 vulnerabilities (2 moderate, 1 critical).
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (Fragment aus T1 nennt beide)

### T3 — Abschlussprüfung: Changelog-Fragment in der Form von changelog.d/README.md  [x]
Komponente: scripts · Dateien: changelog.d/kern-deps-12.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @2d8dbc32f 2026-12-23T14:17:37+01:00
Review: am Ende (Branch-Review)
Änderung: Nit der Abschlussprüfung: Fragment deutsch, umlautfrei, Eintrag als `- **Bereich: Titel:** Text`, Leerzeile nach der Überschrift.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/kern-deps-12.md
Task-Review: am Ende
