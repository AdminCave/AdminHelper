# Monitoring: Abfragen, Ping-Ziel, Metriknamen, Fehlertexte, Entwarnung, Stopp, Erkennung — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-65 · Review: pro Task
Spec: docs/features/kern-monitoring-65.md (Roadmap R-2138, R-2139, R-2140, R-2141, R-2142, R-2143, R-2144)
Heavy: none — Logik des Monitoring-Dienstes (Sammelalarm, Checker, Sync, Lifespan, Erkennung); kein Stack-, Gateway-, PKI- oder Install-Pfad, keine Migration
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2138: Sammelalarm und Template-Sync ohne Abfrage je Zeile  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/alert_bundle.py, apps/monitoring/app/template_sync.py, apps/monitoring/tests/test_alert_bundle.py, apps/monitoring/tests/test_template_sync.py, apps/monitoring/app/exception_scope.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @312dcad7f 2026-12-14T22:09:31+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T1.verdict.json)
Änderung: `_candidates` holt die Muting-Gründe einmal über `alerter.muted_reasons` und lädt `load_muting` je Zeitpunkt einmal; die Prüfung unter der Sperre in `_claim` bleibt frisch. Der Template-Sync prüft `check_runs` gebündelt.
Beweis: Audit 2026-12-09 MOE-13, main@970875b74 alert_bundle.py:172-187, 206-207, template_sync.py:505, 516 · Dedup-Key: ref:monitoring:alert_bundle.py:audit-2026-12-09-moe-13
Test: Abfragezähler des Sammelalarms für 1 und 50 Kandidaten wächst nicht linear; bestehende Bündel- und Sync-Tests grün.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alert_bundle.py tests/test_template_sync.py tests/test_exception_scope.py
Doku: keine (interne Abfragen)

### T2 — R-2139: Ping-Ziel streng, IPv6, RTT 0.0  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/ping.py, apps/monitoring/tests/test_ping.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @3c2c95572 2026-12-14T22:10:46+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T2.verdict.json)
Änderung: `fullmatch`, erstes Zeichen alphanumerisch, IPv6-Literale über `ipaddress`, `--` vor dem Ziel; eine RTT von `0.0` bleibt erhalten.
Beweis: Audit 2026-12-09 MOE-14, main@970875b74 checkers/ping.py:10, 23, 37, 47-48 · Dedup-Key: ref:monitoring:ping.py:audit-2026-12-09-moe-14
Test: parametrisiert `-f`, `--help`, `"host\n"` abgelehnt, `2001:db8::1` angenommen, Aufruf mit `--`, RTT 0.0 in den Metriken (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_ping.py
Doku: → T8

### T3 — R-2140: ZFS-Metrikname bereinigt  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/plugins.py, apps/monitoring/tests/test_plugin_checkers.py, tasks/kern-monitoring-65.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @7fc873a97 2026-12-14T22:12:10+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T3.verdict.json)
Änderung: `zfs_capacity_<pool>` mit `safe_metric_part(name)` wie bei SMART.
Beweis: Audit 2026-12-09 MOE-15, main@970875b74 checkers/plugins.py:466-470 · Dedup-Key: ref:monitoring:plugins.py:audit-2026-12-09-moe-15
Test: Poolname mit Leerzeichen, Komma und Nicht-String ergibt einen bereinigten Schlüssel (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_plugin_checkers.py
Doku: → T8

### T4 — R-2141: Ausnahme eines Checkers nur mit Typ in der Meldung  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_check_engine.py, apps/monitoring/tests/test_check_engine_context.py, apps/monitoring/tests/test_checker_messages.py, tasks/kern-monitoring-65.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @4f41af9ad 2026-12-14T22:14:23+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T4.verdict.json)
Änderung: Eine unerwartete Ausnahme in `_run_checker` ergibt `unknown` mit dem Ausnahmetyp in der Meldung; der volle Text geht ins Log.
Beweis: Audit 2026-12-09 MOE-16, main@970875b74 check_engine.py:608-612 · Dedup-Key: ref:monitoring:check_engine.py:audit-2026-12-09-moe-16
Test: Checker wirft mit geheimem Text; Meldung trägt den Typ, nicht den Text, das Log den Text (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine.py tests/test_checker_messages.py tests/test_check_engine_context.py
Doku: → T8

### T5 — R-2142: `_adopt` schickt die Entwarnung eines gelöschten Checks  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/module_sync.py, apps/monitoring/tests/test_module_sync.py, tasks/kern-monitoring-65.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @abc79b0c3 2026-12-14T22:18:44+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T5.verdict.json)
Änderung: `_adopt` sammelt `deleted_all_clear` vor `db.delete(row)`, der Aufrufer schickt `send_all_clears` nach seinem Commit, wie Template-Sync und `delete_check`.
Beweis: Audit 2026-12-09 MOE-17, main@970875b74 module_sync.py:641-645 · Dedup-Key: ref:monitoring:module_sync.py:audit-2026-12-09-moe-17
Test: Adopt mit Tag-Wechsel und `hub_status="critical"` ergibt eine Entwarnung, nach dem Commit (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_module_sync.py tests/test_bell_removed_checks.py tests/test_check_rules_api.py
Doku: keine (Verhalten wie beim Löschen über Sync und API)

### T6 — R-2143: Stopp wartet kurz auf wartende Alarme  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/main.py, apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_check_engine.py, tasks/kern-monitoring-65.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @e1d2d2cb2 2026-12-14T22:23:07+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T6.verdict.json)
Änderung: Der Lifespan beendet den Scheduler und danach `_alert_pool` mit kurzer Frist, vor `victoria.close()`.
Beweis: Audit 2026-12-09 MOE-18, main@970875b74 main.py:126-130, check_engine.py:42 · Dedup-Key: ref:monitoring:main.py:audit-2026-12-09-moe-18
Test: Ein wartender Dispatch läuft vor dem Ende des Lifespans durch; ein hängender hält den Stopp höchstens um die Frist auf (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine.py
Doku: keine (Betriebsdetail)

### T7 — R-2144: Compose-Zweig der Erkennung linear  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/discovery.py, apps/monitoring/tests/test_discovery_match.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @6f9b46e57 2026-12-14T22:25:08+01:00
Review: approve (.ah-out/review/kern-monitoring-65/T7.verdict.json)
Änderung: Container einmal je Scan nach Compose-Projekt gruppieren und sortieren statt je Container die ganze Liste zu filtern.
Beweis: Audit 2026-12-09 MOE-19, main@970875b74 discovery.py:445-468 · Dedup-Key: ref:monitoring:discovery.py:audit-2026-12-09-moe-19
Test: gleiches Ergebnis wie vorher für mehrere Projekte; große Liste mit Zählung der Filteraufrufe.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_discovery_match.py
Doku: keine (interne Laufzeit)

### T8 — Doku DE+EN  [x]
Komponente: monitoring · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-65.md, docs/developer/monitoring.html, docs/en/developer/monitoring.html, tasks/kern-monitoring-65.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @105f965c6 2026-12-14T22:25:34+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Hinweis „kein IPv6-Literal“ beim Host Ping entfällt (IPv6 erlaubt); Changelog-Fragment (umlautfrei) für alle Zeilen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_ping.py
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-65.md
Task-Review: am Ende

### T9 — Branch-Review: Entwicklerdoku zu Metrikname und Bündel-Lesern  [x]
Komponente: monitoring · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @870c3065e 2026-12-14T22:34:36+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Metrikname `zfs_capacity_<name>` nennt `safe_metric_part` statt des vollen Poolnamens (seit T3); der Sammelalarm nennt `_reportable_ids` und `load_mutings`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_ping.py
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html
Task-Review: am Ende

## Entscheidungen
- T3 (R-2140): Ein Poolname mit Zeichen ausserhalb von [A-Za-z0-9_] (etwa `data-pool`) bekommt eine neue Reihe `zfs_capacity_data_pool`; der Verlauf der alten Reihe endet dort. Wie bei SMART hingenommen, Hinweis im Changelog (T8).
