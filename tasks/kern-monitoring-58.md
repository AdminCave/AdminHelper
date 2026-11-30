# kern-monitoring-58 — Länge der Objektlisten einer Check-Config — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-58 · Review: pro Task
Spec: docs/features/kern-monitoring-58.md (Roadmap R-1882)
Heavy: none — Monitoring-Schema und eine Lesefunktion; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Grenze der Config-Listen, lineare Deduplizierung (R-1882)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_configs.py, apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_check_configs.py, apps/monitoring/tests/test_exception_scope.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @b9d4b5741 2026-11-30T17:18:26+01:00
Review: approve (.ah-out/review/kern-monitoring-58/T1.verdict.json)
Änderung: `CONFIG_LIST_MAX` = 500 als `max_length` der Listen `ignore_mounts`, `ignore`, `services`, `ignore_devices`, `exclude_vmids`, `ignore_containers`; die Zeichenkettenform von `ignore` höchstens 16384 Zeichen. `list_entries` merkt gesehene hashbare Einträge in einer Menge (nicht hashbare per Vergleich wie bisher), Ergebnis und Reihenfolge gleich. Tests: 500 gehen, 501 abgelehnt mit Feldnamen je Liste; Deduplizierung gleich für gemischte, doppelte und nicht hashbare Einträge.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py tests/test_exception_scope.py
Doku: → T2

### T2 — Doku und Changelog (R-1882)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-58.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @95eadcb29 2026-11-30T17:21:12+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Ein Satz DE+EN im Absatz zur strikten Validierung: die Objektlisten nehmen höchstens 500 Einträge. Changelog-Fragment neutral, umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-58.md
Task-Review: am Ende
Abhängt von: T1

### T3 — Grenze zählt die Einträge der Dienstliste wie der Leser (R-1882, Fund Abschlussprüfung)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_configs.py, apps/monitoring/tests/test_check_configs.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @e78acaa84 2026-11-30T17:30:19+01:00
Review: approve (.ah-out/review/kern-monitoring-58/T3.verdict.json)
Beweis: security branch @36173dc8e (Einzelheiten privat)
Änderung: `ServiceProcessConfig` zählt die Einträge von `ignore` so, wie `list_entries` und der Checker sie lesen (durch Kommas getrennte Teile, Listen- und Textform), und lässt höchstens `CONFIG_LIST_MAX` zu. Tests: 500 Teile gehen, 501 abgelehnt, in einem Listeneintrag und in der Textform (rot vor dem Fix).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py tests/test_exception_scope.py
Doku: keine (die Doku nennt schon höchstens 500 Einträge)

## Entscheidungen
- Session 2026-11-30: Grenze 500 Einträge je Liste, 16384 Zeichen für die CSV-Form von `ignore`; Kevin hat R-1882 („Laenge begrenzen“) angenommen.
