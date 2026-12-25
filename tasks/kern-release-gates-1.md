<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-release-gates-1 — Rote Prüfungen vor dem Release — Task-Ledger
Status: erledigt · Branch: feature/kern-release-gates-1 · Review: am Ende
Spec: docs/features/kern-release-gates-1.md (Roadmap R-2514, R-2527, R-2569)
Heavy: linux-full — Lockfile der Desktop-Journeys und iter.sh; behebt zwei rote Schritte des Sammellaufs
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Desktop-E2E ohne cheerio  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/package.json, apps/desktop/e2e/package-lock.json, apps/desktop/e2e/stubs/cheerio/package.json, apps/desktop/e2e/stubs/cheerio/index.js, apps/desktop/e2e/test/unit/cheerio-stub.test.js, apps/desktop/e2e/README.md, tasks/kern-release-gates-1.md
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @60c458735 2026-12-25T09:10:30+01:00
Review: am Ende (Branch-Review)
Änderung: R-2514: `cheerio` wird per `overrides` durch einen lokalen Platzhalter ersetzt, `semver` 6 auf 6.3.2. Ein
Unit-Test löst `cheerio` von `webdriverio` aus auf und belegt den Platzhalter und seinen Fehlertext.
Beweis: R-2514, audit.yml-Lauf 51341899241 vom 2026-12-23; `npm audit --audit-level=high` in `apps/desktop/e2e` vorher
Exit 1, nachher `found 0 vulnerabilities`.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: apps/desktop/e2e/README.md

### T2 — Log-Prüfung zählt nur die eigenen Einträge  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_agent_report.py, tasks/kern-release-gates-1.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_agent_report.py) @1844d1be6 2026-12-25T09:10:53+01:00
Review: am Ende (Branch-Review)
Änderung: R-2527: die Prüfungen auf `caplog.records` in den beiden Tests der Serien-Namen lesen nur Einträge des
Loggers `app.routers.agent`.
Beweis: R-2527, Sammelläufe 2026-12-17, -18, -20 bis -22 und -25 (`assert 2 == 1`); mit dem HTTP-Client-Logger auf INFO
vorher rot, nachher grün.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py
Doku: keine (nur Test)

### T3 — Warme Box schafft Platz, pkg-Test zeigt dpkg  [x]
Komponente: scripts · Dateien: scripts/vm/box_space.sh, scripts/vm/iter.sh, scripts/tests/iter_flags_test.sh, scripts/tests/pkg_repo_build_test.sh, DEVELOPMENT.md, tasks/kern-release-gates-1.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- iter_flags_test) @06a939dfd 2026-12-25T09:13:23+01:00
Review: am Ende (Branch-Review)
Änderung: R-2569: `iter.sh` fährt auf der Box vor `run.sh` das neue `box_space.sh`: unter 5 GiB frei löscht es das
cargo-`target` des Desktops und sagt es. `pkg_repo_build_test.sh` zeigt bei einem Fehler die Ausgabe von apt und dpkg.
Beweis: R-2569, Sammelläufe 2026-12-20 bis -22 und -25; auf der warmen Box nachgestellt: `No space left on device`,
757 MiB von 30 GiB frei, `target` 14 GiB.
Verify: bash scripts/dev/verify.sh scripts --strict -- iter_flags_test
Doku: DEVELOPMENT.md

## Entscheidungen
- Kevin 2026-12-25: alle drei Zeilen angenommen, auch der Harness-Pfad `scripts/tests/pkg_repo_build_test.sh`; T3 fasst dazu `scripts/vm/iter.sh` an, weil dort die Ursache des roten Sammellaufs liegt (CLAUDE.md §4).
