# kern-upgrade-2 — upgrade_path: Vorgänger-Release mit schon migrierten Ausnahmen — Task-Ledger
Status: erledigt · Branch: feature/kern-upgrade-2 · Review: am Ende
Spec: Roadmap R-1942
Heavy: linux-full — Upgrade-Pfad über den Stack; Beweis per --step upgrade_path vor dem Merge (Fix des roten Sammellauf-Schritts)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — upgrade_exceptions.py prüft bedingt nach dem Stand des Vorgänger-Release (R-1942)  [x]
Komponente: scripts · Dateien: scripts/tests/upgrade_exceptions.py, scripts/tests/lib_e2e_stack_test.sh, scripts/tests/upgrade_path_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @1cd094d3d 2026-12-08T08:29:37+01:00
Review: am Ende (Branch-Review)
Änderung: seed erkennt an GET /exceptions, ob das Release die Ausnahmen schon selbst führt (state premigrated). Dann erwartet es auf dem Release die Ausnahmen mit origin api statt der Listen-Markierungen, der Trockenlauf muss migrated=true ohne Checks melden, und nach dem Upgrade müssen dieselben Ausnahmen (gleiche IDs und Felder) da sein. Für ein Release vor der Migration bleibt jede Prüfung wie bisher; die Unit-Tests in lib_e2e_stack_test.sh decken beide Zweige von dry-run und after ab.
Beweis: Sammellauf 2026-12-08-0130 (extern, Basis 3536a9f9 ebenso rot), retry-upgrade_path…-1.log: Vorgänger v0.48.2, FAIL dry run: the release is not yet migrated, FAIL exceptions of <rolle> after the upgrade (origin api …), upgrade_path_test: 56 passed, 22 failed
Dedup-Key: bug:scripts-tests:upgrade_exceptions.py:previous-release-premigration
HEAD: 08eac34a6
Semantik: docs/admin/betrieb.html, Abschnitt „Vor dem Update: Trockenlauf der Ausnahmen“: „Das Update auf die Version mit den Ausnahmen … verschiebt beim ersten Start des Monitoring-Dienstes ausgeschaltete Checks und Einträge der Ignorier-Listen in Ausnahmen“ — die Verschiebung gilt nur für das Update auf diese Version; ein Release, das sie schon enthält, hat nichts mehr zu verschieben.
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (nur Testcode)

### T2 — upgrade_path_test.sh liest nur die IDs aus dem Zustand (R-1942)  [x]
Komponente: scripts · Dateien: scripts/tests/upgrade_path_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @3b15130a1 2026-12-08T08:36:32+01:00
Review: am Ende (Branch-Review)
Änderung: Die Prüfung, ob der Dump alle Seeds enthält, nimmt aus dem Zustand nur die Zeichenketten-Werte (die IDs); seit T1 trägt er auch premigrated und die Ausnahmen des Release, und das join brach ab.
Beweis: --step upgrade_path mit T1 (3b15130a1): TypeError: sequence item 3: expected str instance, dict found, FAIL the dump lacks 0 of 0 seeded ids (want 9)
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (nur Testcode)

## Entscheidungen
- Kevin 2026-12-08: bedingt prüfen; ist das Vorgänger-Release schon migriert, überstehen die Ausnahmen das Upgrade unverändert. Die Migration selbst beweisen die Migrationstests in monitoring pytest.
