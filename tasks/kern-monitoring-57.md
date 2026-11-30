# kern-monitoring-57 — Teardown der Unit-DB, Längengrenzen, Listenform der Check-Config — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-57 · Review: am Ende
Spec: docs/features/kern-monitoring-57.md (Roadmap R-1850, R-1852, R-1848)
Heavy: none — Monitoring-Schemas, eine Lesefunktion und eine Test-Fixture; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Teardown der Unit-DB wiederholt den DROP bei einem fremden Backend (R-1850)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/conftest.py, apps/monitoring/tests/test_conftest_teardown.py, apps/monitoring/tests/_helpers.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @ff2be4976 2026-11-30T01:27:07+01:00
Review: am Ende (Branch-Review)
Änderung: Der DROP der Unit-Datenbank steckt in einem Helfer, der bei `InsufficientPrivilege` oder `ObjectInUse` kurz wartet und es einige Male erneut versucht, danach den Fehler wirft. Test: Ein Stub-Verbindung scheitert einmal mit `InsufficientPrivilege` und gelingt danach; eine, die immer scheitert, endet mit dem Fehler. Neue Datei mit SPDX-Header.
Beweis: kern 2026-11-27 kern-monitoring-56 T1 verify: Teardown-Fehler InsufficientPrivilege, Rerun grün
Dedup-Key: bug:monitoring-tests:teardown-drop-force
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_conftest_teardown.py
Doku: keine (Test-Harness)

### T2 — TemplateAssign: hostname und server_name höchstens 255 Zeichen (R-1852)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/schemas.py, apps/monitoring/tests/test_templates_router.py, apps/monitoring/tests/openapi.snapshot.json, changelog.d/kern-monitoring-57.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @68e00585d 2026-11-30T01:28:50+01:00
Review: am Ende (Branch-Review)
Änderung: Beide Felder bekommen `max_length=255` wie `ServerId` (scope_value hat die Grenze seit R-1792). Test: 255 Zeichen gehen, 256 geben 422; der OpenAPI-Snapshot zeigt die Grenze.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_templates_router.py tests/test_openapi_snapshot.py
Doku: changelog.d/kern-monitoring-57.md

### T3 — composed_config liefert die Liste eines Checks immer als Liste (R-1848)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_response_shapes.py, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-57.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @79724c0ff 2026-11-30T01:33:39+01:00
Review: am Ende (Branch-Review)
Änderung: Hat der Check-Typ eine Objektart und die Config den Listenschlüssel, gibt `composed_config` ihn als Liste der Einträge zurück (`list_entries`), mit oder ohne Ausnahmen; ohne Schlüssel und ohne Ausnahme bleibt die Config unverändert. Test: Dienste-Check mit CSV-`ignore` ohne Ausnahme liest sich als Liste; mit Ausnahme wie bisher.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_checks_crud.py tests/test_response_shapes.py
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html (ein Satz zur Listenform beim Lesen), changelog.d/kern-monitoring-57.md

### T4 — Teardown wartet bis zu 30 s, Dauerlauf (R-1850, aus der Branch-Prüfung)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/_helpers.py, apps/monitoring/tests/test_conftest_teardown.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @56dc20728 2026-11-30T01:50:48+01:00
Review: am Ende (Branch-Review)
Änderung: `drop_database` wiederholt standardmäßig bis zu 60 Mal im Abstand von 0,5 s, also bis zu 30 s (`testing.md`, Fristen); ein Test hält die Obergrenze fest. Der Dauerlauf (50 Läufe einer Postgres-Suite mit Teardown) steht im Commit-Body.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_conftest_teardown.py tests/test_exception_scope.py
Doku: keine (Test-Fixture)
Abhängt von: T1

### T5 — R-1852: die neuen Grenzen als benannte oasdiff-Ausnahmen (PR-CI)  [x]
Komponente: scripts · Dateien: scripts/dev/oasdiff-err-ignore.txt, scripts/tests/openapi_breaking_test.sh, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @27c071391 2026-11-30T02:03:49+01:00
Review: am Ende (Branch-Review)
Änderung: Harness-Task auf Kevins Wort: die zwei ERR-Funde von oasdiff am Monitoring-Snapshot (maxLength 255 an hostname und server_name von POST /templates/{template_id}/assign) je eine Zeile in oasdiff-err-ignore.txt, die geschlossene Liste im Test und der Absatz in cicd.html DE+EN nachgezogen.
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html
Abhängt von: T2

## Entscheidungen
- Kevin 2026-11-30: oasdiff-Funde von R-1852 wie bei kern-monitoring-56 je Änderung als Zeile in scripts/dev/oasdiff-err-ignore.txt (Harness-Pfad, eigene Task T5).
- Kevin 2026-11-30: R-1848 — die API liefert die Liste beim Lesen immer als Liste; Schreiben nimmt weiter CSV und Liste.
