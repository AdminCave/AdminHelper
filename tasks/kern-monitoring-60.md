# kern-monitoring-60 — Ausnahmen: Kosten, Wertvergleich, Prüfgrund, Schublade — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-60 · Review: pro Task
Spec: docs/features/kern-monitoring-60.md (Roadmap R-1897, R-1898, R-1899, R-1907, R-1908, R-1909, R-1910)
Heavy: none — Monitoring-Logik, Schema und Desktop-UI; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Lineare Kosten in composed_config und split_list (R-1897, R-1898)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/check_configs.py, apps/monitoring/tests/test_exception_scope.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @5740f029d 2026-12-07T14:20:49+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T1.verdict.json)
Änderung: `composed_config` dedupliziert die Einträge aus Config und Ausnahmen über `list_entries` (Menge) statt Listensuche; `split_list` ordnet die stehenden Ausnahmen einmal nach `list_entry` in ein Dict. Ergebnis und Reihenfolge gleich. Kommentar an `CONFIG_LIST_MAX` nennt die Leser genau. Tests: gleiche Ergebnisse für doppelte und nicht hashbare Einträge; gezählte Vergleiche bei 400 Einträgen und 400 Ausnahmen (statt einer Zeitgrenze).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py
Doku: keine (Kosten, kein sichtbares Verhalten)

### T2 — Längengrenze je Eintrag der Objektlisten (R-1899)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_configs.py, apps/monitoring/tests/test_check_configs.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @6d2018a67 2026-12-07T14:23:11+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T2.verdict.json)
Änderung: `CONFIG_ENTRY_MAX` = 4096 als Längengrenze jedes Eintrags von `ignore_mounts`, `ignore` (Liste; Text bleibt bei `IGNORE_TEXT_MAX`), `services`, `ignore_devices`, `exclude_vmids` (Text), `ignore_containers`. Tests: 4096 geht, 4097 wird mit Feldnamen abgelehnt, je Liste.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py
Doku: → T7

### T3 — value_text schreibt Zahlen wie JavaScript (R-1907)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_exception_scope.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @8ff98c4ed 2026-12-07T14:25:14+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T3.verdict.json)
Änderung: Floats nach den Regeln von `Number.prototype.toString` (kürzeste Ziffern wie `repr`, Dezimalschreibweise für Exponenten von -6 bis 20, sonst `1.5e-7`/`1e+21`). Test: Tabelle mit 1e-5, 1.5e-7, 1e-6, 0.000123, 123.456, -2.5e-8, 1e21, 1.5e22, 1e20, ganze Zahlen; dazu eine Bedingung auf einen Wert 1e-5, die greift.
Beweis: apps/monitoring/app/exception_scope.py:222 `repr(value)`; python repr(1e-05)='1e-05', node String(1e-5)='0.00001' (feature/arch-monitoring-neu-p2b@54550602c) · Dedup-Key: BUG:monitoring:exception_scope.py:value_text
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py
Doku: → T7

### T4 — Prüfgrund condition_gone im Server (R-1908)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @285604380 2026-12-07T14:29:32+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T4.verdict.json)
Änderung: Eine Ausnahme mit Bedingung, deren Bedingungs-Check fehlt oder deren Bedingungs-Objekt nicht mehr da ist (keine Zeile ohne `gone_at`), bekommt `reviewReason` `condition_gone`; Bestätigen stellt sie wie die übrigen Gründe für 90 Tage zurück. Eine Abfrage für alle Ausnahmen der Liste. Tests: Objekt weg, Check gelöscht, Objekt nur veraltet (kein Grund), bestätigt.
Beweis: apps/monitoring/app/exception_scope.py:521 review_reason ohne Bedingungs-Fall (feature/arch-monitoring-neu-p2b@54550602c) · Dedup-Key: BUG:monitoring:exception_scope.py:review_reason
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_exceptions_api.py tests/test_openapi_snapshot.py
Doku: → T7

### T5 — Desktop: Prüfgrund condition_gone, Regel-Ausnahme in der Schublade (R-1908, R-1909)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @fd511cbf7 2026-12-07T14:44:48+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T5.verdict.json)
Änderung: `MonitorExceptionReviewReason` um `condition_gone` mit Text DE+EN. Der Abschnitt Ausnahme der Schublade nennt ohne `object.exception` die aktiven Regel-Ausnahmen des Checks (`exceptedRules`) statt „Keine Ausnahme.“. Tests: Prüfgrund-Text; Schublade mit aktiver Regel-Ausnahme, mit ruhender (weiter „Keine Ausnahme.“).
Beweis: apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte:493 noException bei object.exception null (feature/arch-monitoring-neu-p2b@54550602c) · Dedup-Key: BUG:desktop-ui:ObjectDrawer.svelte:exception-section
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/models/monitorExceptions.test.ts src/lib/i18n
Doku: → T7
Abhängt von: T4

### T6 — Nachlese Risikopfad agent.py (R-1910)  [~] (verschoben in kern-monitoring-62: haengt an feature/kern-monitoring-61 (agent.py), dessen Merge die Sperre des Sammellaufs haelt)
Komponente: monitoring · Dateien: apps/monitoring/app/routers/agent.py, apps/monitoring/tests/test_agent_report.py
Änderung: Nachlese eines Prüfer-Nits (Einzelheiten privat, tasks/private/sec-arch-monitoring-neu-p2b-notes.md); mit Test.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py
Doku: keine (interne Korrektur)
Abhängt von: Merge von feature/kern-monitoring-61 und feature/web-domain-proxy (beide ändern agent.py); davor origin/main hineinmergen

### T7 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-60.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @3bb8ad932 2026-12-07T14:51:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Gruppe „Zur Prüfung“ um den Grund „Bedingung weg“; Bedingungswerte schreiben Zahlen wie der Desktop; Längengrenze der Listeneinträge; Changelog-Fragment umlautfrei, R-1897 neutral.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html DE+EN · changelog.d/kern-monitoring-60.md
Task-Review: am Ende

### T8 — Entwickler-Doku zu condition_gone (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @ac6493cf1 2026-12-07T14:58:48+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: reviewReason nennt condition_gone und seinen Vorrang (API-Referenz, Entwickler-Monitoring); der Satz zur Schublade wandert in den Absatz zu Regel-Ausnahmen (Funde reviewer branch 2026-12-07).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien selbst
Task-Review: am Ende

### T9 — oasdiff: condition_gone als angenommene Antwort-Erweiterung (R-1908)  [x]
Komponente: scripts · Dateien: scripts/dev/oasdiff-err-ignore.txt, scripts/tests/openapi_breaking_test.sh, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @b19b1b706 2026-12-07T15:17:06+01:00
Review: approve (.ah-out/review/kern-monitoring-60/T9.verdict.json)
Änderung: die vier oasdiff-Befunde (neuer Enum-Wert condition_gone in reviewReason der Antworten unter /exceptions) je als eigene Zeile in oasdiff-err-ignore.txt; die geschlossene Liste im Test und der Satz in cicd.html DE+EN ziehen nach (Kevin 2026-12-07; PR-CI #760 rot im Check oasdiff).
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

## Entscheidungen
- Keine Obergrenze der Ausnahmen je Check: lineare Kosten reichen, jede Ausnahme braucht einen eigenen Request (R-1897).
- `CONFIG_ENTRY_MAX` = 4096 (Linux PATH_MAX), damit kein gültiger Mount-Pfad abgelehnt wird (R-1899, Kevin 2026-12-07: 422).
- R-1909 nur im Desktop: `object.exception` bleibt, was das Objekt herausnimmt; die Regel-Ausnahmen kennt die Schublade schon.
- T6 überlappt feature/kern-monitoring-61 und feature/web-domain-proxy (agent.py); beide stehen vor dem Merge, T6 baut danach.
- T4: `condition_gone` geht vor `no_object`, `migrated` und `permanent_old`: es erklärt, warum die Ausnahme für immer ruht; eine Bestätigung stellt ihn wie die übrigen 90 Tage zurück. Ein Check, der nicht läuft, oder ein zu alter Wert zählen nicht als weg (das ruht nur auf Zeit).
- Kevin 2026-12-07: die vier oasdiff-Befunde zu condition_gone werden einzeln in scripts/dev/oasdiff-err-ignore.txt angenommen (Harness-Pfad, wie R-1792).
