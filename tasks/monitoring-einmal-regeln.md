# Monitoring: Dämpfung je Katalog-Check, Einmal-Regeln der Backups wieder wirksam — Task-Ledger
Status: erledigt · Branch: feature/monitoring-einmal-regeln · Review: am Ende
Spec: docs/features/monitoring-einmal-regeln.md (Roadmap R-1957)
Heavy: none — nur Katalog, Modul-Sync und Check-API des Monitoring-Dienstes, kein Stack-, Gateway-, PKI- oder Install-Pfad; Unit- und DB-Tests
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Dämpfung je Katalog-Check, Backup-Checks mit 1 (R-1957)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/catalog/model.py, apps/monitoring/app/catalog/modules/gitlab_backup.py, apps/monitoring/app/catalog/modules/gitlab_backup_docker.py, apps/monitoring/app/catalog/modules/threecx_backup.py, apps/monitoring/app/module_sync.py, apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_catalog_backup.py, apps/monitoring/tests/test_module_sync.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @141b45563 2026-12-10T15:46:30+01:00
Review: am Ende (Branch-Review)
Beweis: Projekt-Audit 2026-12-09 MOE-02, main@970875b74: check_engine.py:334-336 (same_run), checkers/probe.py:175-178, module_sync._create ohne consecutive_fails, models.py:130 · Dedup-Key: reg:monitoring:check_engine.py:audit-2026-12-09-moe-02
Semantik: docs/admin/monitoring.html:720 „nur halb so groß wie beim letzten Lauf oder kleiner warning, für ein Intervall“
Änderung:
- Zuerst der rote Test: Ende-zu-Ende über `ProbeChecker` und `apply_result` je Backup-Check, mit der Berichtsfolge aus dem Audit. Erwartet: Wirksam `warning` nach der schrumpfenden Messung, wiederholte Berichte desselben Laufs halten sie, der nächste Lauf gibt Entwarnung.
- `Check.fails` (Standard 3, 1–10), beim Standard nicht im Dump (Hash und Version der übrigen Checks bleiben).
- Die drei Backup-Checks bekommen `fails: 1`.
- `_create` und `_update` übernehmen den Wert, außer `consecutive_fails` ist markiert.
- `PUT /checks/{id}` markiert eine geänderte Dämpfung eines Modul-Checks (`mark_module_overrides`).
- Katalogtest: Jede `drop_pct_gt`-Regel sitzt in einem Check mit `fails == 1`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_catalog_backup.py tests/test_module_sync.py tests/test_check_when.py
Doku: → T2

### T2 — Doku und Changelog (R-1957)  [x]
Komponente: scripts · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/monitoring-einmal-regeln.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @7f8512b3e 2026-12-10T15:52:07+01:00
Review: am Ende (Branch-Review)
Änderung: Entwickler-Doku DE und EN: `fails` im Modul-Modell; Übernehmen und Update setzen die Dämpfung, außer der Admin hat sie geändert. Admin-Doku: die Warnung bei Schrumpfen des Backups gilt sofort für ein Intervall. Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien dieser Task
Task-Review: am Ende
Abhängt von: T1

## Entscheidungen
- `delta_gt`-Regeln bleiben bei Dämpfung 3, siehe Spec, Abschnitt Nicht-Ziele. Eine Änderung wäre sichtbares Verhalten und geht als eigene Frage an Kevin.
- Ein alter, nicht markierter Admin-Wert der drei Backup-Checks wird beim Übernehmen 1, siehe Spec, Abschnitt Trade-offs.
