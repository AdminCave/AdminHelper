# Monitoring: Nachlese Meldungen, Aufräumen, Templates — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-69 · Review: pro Task
Spec: docs/features/kern-monitoring-69.md (Roadmap R-2504, R-2511, R-2556, R-2546, R-2547, R-2503, R-2506)
Heavy: none — keine Route, keine Migration, kein Stack-, Gateway- oder PKI-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2504: Feste Gründe in den Meldungen der Checker  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/reason.py, apps/monitoring/app/checkers/http.py, apps/monitoring/app/checkers/ping.py, apps/monitoring/app/checkers/tcp.py, apps/monitoring/tests/test_checker_messages.py, apps/monitoring/tests/test_http_checker.py, apps/monitoring/tests/test_tcp.py, apps/monitoring/tests/test_ping.py, apps/monitoring/tests/test_checker_reason.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_checker_reason.py tests/test_checker_messages.py tests/test_http_checker.py tests/test_tcp.py tests/test_ping.py) @22fb7500c 2026-12-25T12:17:37+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T1.verdict.json)
Änderung: `reason(exc)` liefert den Text zum Fehlercode, den Grund der Zertifikatsprüfung oder den Ausnahmetyp; die drei Checker bauen ihre Meldung daraus. Neue Datei mit SPDX-Header.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_checker_reason.py tests/test_checker_messages.py tests/test_http_checker.py tests/test_tcp.py tests/test_ping.py
Doku: → T8

### T2 — R-2556: Kennzeichen der Probe-Bewertung nur bei Probes  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_check_engine.py, apps/monitoring/tests/test_damping_per_stage.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_check_engine.py tests/test_damping_per_stage.py) @e0f20f5d4 2026-12-25T12:21:31+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T2.verdict.json)
Änderung: `apply_result` entfernt das Kennzeichen immer und wertet es nur bei `check_type == "probe"` aus.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine.py tests/test_damping_per_stage.py
Doku: keine (intern)

### T3 — R-2511: Der Hub holt das Aufräumen gelöschter Server nach  [x]
Komponente: server · Dateien: apps/server/app/modules/servers/monitoring_cleanup.py, apps/server/app/modules/hooks/scheduler.py, apps/server/app/scheduler_main.py, apps/server/tests/test_monitoring_cleanup_retry.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_monitoring_cleanup_retry.py) @d8aa303d6 2026-12-25T12:22:37+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T3.verdict.json)
Änderung: System-Job alle 5 Minuten: für jede Löschung der letzten 7 Tage aus dem Audit-Log, deren Server es nicht mehr gibt, `DELETE /servers/{id}/cleanup`, bis das Monitoring einmal zustimmt. Neue Dateien mit SPDX-Header.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_monitoring_cleanup_retry.py
Doku: → T8

### T4 — R-2546: Doppelte def_id beim Speichern ablehnen  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/templates.py, apps/monitoring/tests/test_templates_router.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_templates_router.py) @dfd1a9f1e 2026-12-25T12:24:16+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T4.verdict.json)
Änderung: `create_template` und `update_template` antworten 422, wenn zwei Definitionen einer Liste dieselbe `def_id` tragen.
Beweis: Review kern-monitoring-67 T1 2026-12-23 · `template_sync.py` `apply_template`: Speichern gelingt, Zuweisen endet mit 409 „already assigned“ · Test: `test_templates_router.py`, erst rot
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_templates_router.py
Doku: → T8

### T5 — R-2547: Verschieben einer Template-Regel auf einen belegten Server ist 409  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/alerts.py, apps/monitoring/tests/test_template_unique.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_template_unique.py) @1a2baa56a 2026-12-25T12:26:33+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T5.verdict.json)
Änderung: `update_alert_rule` fängt die verletzte Eindeutigkeit ab, rollt zurück und antwortet 409.
Beweis: Prüfung kern-monitoring-67 T2 2026-12-23 · `routers/alerts.py` `update_alert_rule`: IntegrityError endet als 500 · Test: `test_template_unique.py`, erst rot
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_unique.py
Doku: → T8

### T6 — R-2503: Mail-Warteschlange je Check begrenzen  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/central/limits.py, apps/monitoring/tests/test_central_net.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_central_net.py) @52de50071 2026-12-25T12:27:27+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T6.verdict.json)
Änderung: Je Check-ID höchstens vier Ziele (Adresse und Port); kommt ein weiteres dazu, weicht das am längsten nicht angefragte.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_central_net.py
Doku: keine (intern)

### T7 — R-2506: Compose-Projekt neben gleichnamigem Einzelcontainer  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/discovery.py, apps/monitoring/tests/test_discovery_match.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_discovery_match.py) @14ff64653 2026-12-25T12:29:24+01:00
Review: approve (.ah-out/review/kern-monitoring-69/T7.verdict.json)
Änderung: Die Erkennung merkt sich erledigte Projekte in einem eigenen Set; das Projekt behält seinen Schlüssel, unabhängig von der Reihenfolge der Container.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_discovery_match.py
Doku: keine (intern)

### T8 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/developer/server.html, docs/en/developer/server.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-69.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @67c2b5234 2026-12-25T12:32:15+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: System-Job, Aufräumen nach einer Löschung, 422/409 der Routen; CHANGELOG-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1, T3, T4, T5

## Entscheidungen

- T1: Die Meldungen der Checker nennen den Grund jetzt in festen Worten; die Erwartungen in `test_http_checker.py` und
  `test_checker_messages.py` sind deshalb angepasst (gewollte Textänderung). `httpx.DecodingError` behält seinen Text:
  er stammt vom eigenen Code oder von zlib und nennt nichts aus der Anfrage.
- T3: Welche Löschungen schon bestätigt sind, merkt sich der Scheduler nur im Speicher. Nach einem Neustart fragt er
  die Löschungen der letzten sieben Tage einmal erneut an; der Endpunkt ist idempotent, eine Tabelle braucht es nicht.
- T7: Tragen ein Projekt und ein Einzelcontainer denselben Namen, bleibt das Projekt die Instanz, weil es die Dienste
  kennt; der Einzelcontainer erscheint dann nicht als eigene.
