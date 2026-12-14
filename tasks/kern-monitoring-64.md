# Monitoring: Alarm-Cooldown, eingefrorene Checks, Mail-Fairness, Pools — Task-Ledger
Status: aktiv · Branch: feature/kern-monitoring-64 · Review: pro Task
Spec: docs/features/kern-monitoring-64.md (Roadmap R-1947, R-1958, R-1959, R-2008, R-2009, R-2010, R-2011, R-2012)
Heavy: none — Logik des Monitoring-Dienstes (Alerter, Engine, Scheduler, Configs); kein Stack-, Gateway-, PKI- oder Install-Pfad, keine Migration
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1947: Cooldown verzögert die Meldung statt sie zu verwerfen  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/alerter.py, apps/monitoring/app/alert_bundle.py, apps/monitoring/tests/test_alerter_cooldown.py, apps/monitoring/tests/test_alerter_sent_state.py, changelog.d/kern-monitoring-64.md, apps/monitoring/tests/test_alert_bundle.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @f73f1980d 2026-12-14T20:28:53+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T1.verdict.json)
Änderung: `_claim_transition` prüft vor dem Claim, ob eine passende Regel fällig ist (Recovery immer, sonst nicht im Cooldown). Ist jede passende Regel im Cooldown, bleibt `notified_status` stehen (der Hub-Slot wird wie bisher getrennt verbucht), der nächste Lauf versucht es wieder. Dasselbe im Bündel-Pfad.
Beweis: Audit 2026-12-09 MOE-01, main@970875b74 alerter.py:134-143, 301-305, 678-702 · Dedup-Key: bug:monitoring:alerter.py:audit-2026-12-09-moe-01
Test: Rückfall critical → ok → critical im Cooldown wird nach dessen Ende gemeldet; warning → critical im Cooldown ebenso; Bündel-Pfad gleich (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alerter_cooldown.py tests/test_alerter_sent_state.py tests/test_alert_bundle.py
Doku: → T8

### T2 — R-1958, R-2008: Ausnahme bei der Auswertung setzt `unknown`, `null` in Temperatur-Overrides  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/agent.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/checkers/agent.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_agent_resources_checker.py, apps/monitoring/tests/test_execute_check.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @9e9f21a49 2026-12-14T20:37:51+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T2.verdict.json)
Änderung: Die Push-Schleife schreibt bei einer Ausnahme in einem Savepoint ein `unknown`-Ergebnis über `apply_result` (Meldung nur mit Ausnahmetyp); `execute_check` versucht nach einer Ausnahme nach dem Checker-Lauf einen minimalen `unknown`-Schreibversuch in frischer Transaktion; scheitert auch der, bleibt es beim Log. Temperatur-Overrides filtern `None` wie die Disks.
Beweis: Audit MOE-03 (routers/agent.py:190-199, check_engine.py:722-724), MOE-07 (checkers/agent.py:563-565) · Dedup-Key: bug:monitoring:agent.py:audit-2026-12-09-moe-03, bug:monitoring:agent.py:audit-2026-12-09-moe-07
Test: Push-Bericht mit werfendem Checker → `unknown`, übrige Checks unberührt; `execute_check` mit Ausnahme in `apply_result` → `unknown`; Override `{"crit": null}` → Check-Schwellen (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py tests/test_execute_check.py tests/test_agent_resources_checker.py
Doku: → T8

### T3 — R-1959: Mail-Mindestabstand gibt den Zug reihum  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/central/limits.py, apps/monitoring/app/central/mail.py, apps/monitoring/tests/test_central_net.py, apps/monitoring/tests/test_central_mail.py, apps/monitoring/app/checkers/central.py, apps/monitoring/app/checkers/context.py, apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_central_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @591b3c5f4 2026-12-14T20:48:35+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T3.verdict.json)
Änderung: `mail_turn` bekommt die Check-ID; ein abgewiesener Check trägt sich je Adresse:Port als wartend ein, der nächste Zug geht an den ältesten Wartenden; verwaiste Einträge verfallen mit dem Abstand. `unknown` nach Skips bleibt außen vor (Frage an Kevin).
Beweis: Audit MOE-04, central/limits.py:87-96, central/mail.py:338-340 · Dedup-Key: bug:monitoring:limits.py:audit-2026-12-09-moe-04
Test: injizierte Uhr, zwei Checks gleicher Periode über mehrere Phasenabstände → beide messen abwechselnd (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_central_net.py tests/test_central_mail.py tests/test_central_checker.py
Doku: → T8

### T4 — R-2009: System-Jobs in eigenem Executor  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/scheduler.py, apps/monitoring/tests/test_scheduler.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @60b34b312 2026-12-14T20:52:03+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T4.verdict.json)
Änderung: Sammelmeldung, Glocken-Nachholjob und Aufräumjobs laufen im Executor `system` (3 Worker, beide Cleanups starten zugleich; reviewer T4); Check-Läufe behalten `default`. Kommentar zu Timeouts nach den Schema-Grenzen. Timeout-Deckel bleibt außen vor (API-Vertrag, Frage an Kevin).
Beweis: Audit MOE-08, scheduler.py:31-47 · Dedup-Key: bug:monitoring:scheduler.py:audit-2026-12-09-moe-08
Test: jeder System-Job hat `executor == "system"`; ein System-Job läuft, während alle Check-Worker blockiert sind (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_scheduler.py
Doku: → T8

### T5 — R-2010: Höchstens ein wartender Alarm-Dispatch je Check  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_check_engine_concurrency.py, apps/monitoring/tests/test_check_engine.py, apps/monitoring/tests/conftest.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @462225e5d 2026-12-14T20:56:55+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T5.verdict.json)
Änderung: `execute_check` reiht einen Dispatch nur ein, wenn für den Check keiner wartet; das Set leert der Dispatch an seinem Anfang (Entscheidungen).
Beweis: Audit MOE-09, check_engine.py:42, 719-720 · Dedup-Key: bug:monitoring:check_engine.py:audit-2026-12-09-moe-09
Test: zweiter Submit desselben Checks während eines wartenden Dispatch wird nicht eingereiht; nach dem Dispatch wieder (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine.py tests/test_check_engine_concurrency.py
Doku: → T8

### T6 — R-2011: Nachholjob ohne Hub still, gescheiterte ans Ende  [ ]
Komponente: monitoring · Dateien: apps/monitoring/app/bell_catch_up.py, apps/monitoring/tests/test_bell_catch_up.py
Änderung: ohne Hub-URL oder internen Schlüssel kehrt der Job sofort zurück; ein gescheiterter POST zählt nicht gegen `CATCH_UP_MAX`, sondern beendet den Lauf für diesen Check, die übrigen Kandidaten kommen dran (Gesamtbudget je Lauf).
Beweis: Audit MOE-10, bell_catch_up.py:106-184 · Dedup-Key: ref:monitoring:bell_catch_up.py:audit-2026-12-09-moe-10
Test: Hub aus → kein Schreibzugriff; 25 Kandidaten, die ersten scheitern → die übrigen kommen dran (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_bell_catch_up.py
Doku: → T8

### T7 — R-2012: Schwellenpaare prüfen  [ ]
Komponente: monitoring · Dateien: apps/monitoring/app/check_configs.py, apps/monitoring/tests/test_check_configs.py
Änderung: `model_validator` in `AgentResourcesConfig` und `SmartHealthConfig`: Warnschwelle unter Kritisch (bei „kleiner ist schlechter" umgekehrt), `hysteresis_pp` unter der kleinsten Warnschwelle in Prozent; Overrides gegen die wirksamen Werte.
Beweis: Audit MOE-11, check_configs.py:92-117, 140-155 · Dedup-Key: bug:monitoring:check_configs.py:audit-2026-12-09-moe-11
Test: parametrisiert über alle Paare beider Modelle, mit NVMe-Reserve (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py tests/test_openapi_snapshot.py
Doku: → T8

### T9 — Korrektur T3: Kontext-Tests mit Check-ID und Intervall  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_check_engine_context.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @1904975a4 2026-12-14T21:05:54+01:00
Review: approve (.ah-out/review/kern-monitoring-64/T9.verdict.json)
Änderung: T3 gibt CheckContext check_id und interval_s mit; vier Erwartungen in test_check_engine_context.py (14 Fälle) kannten die Felder nicht und waren seit 60b34b312 rot (reviewer T5). Die Erwartungen nehmen den Kontext von c1 mit 5m.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine_context.py
Doku: keine (nur Tests)

### T8 — Doku DE+EN  [ ]
Komponente: monitoring · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/features/alert-sent-state.md
Änderung: Alerter (Cooldown verzögert), Auswertungsfehler → `unknown`, Mail-Zug reihum, Executor `system`, Dispatch-Entdoppelung, Nachholjob, Schwellen-Validierung.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/features/alert-sent-state.md
Task-Review: am Ende

## Entscheidungen
- T5 (R-2010): Die Markierung je Check leert dispatch_alert_bg an seinem Anfang, nicht im finally: ein Dispatch liest den Zustand erst beim Start, ein Lauf waehrend eines laufenden Versands braucht seinen eigenen. Eingereicht wird weiter dispatch_alert_bg (bestehende Tests pruefen fn). Der Test liegt in test_check_engine.py (SQLite genuegt), conftest setzt die Menge je Test zurueck; Verify um die Datei ergaenzt.
- T3 (R-1959): Limits führt je Adresse:Port jeden Mail-Check mit Rang (noch nie gemessen vor gemessen, dann ältester letzter Zug) und nächstem Lauf (Intervall aus CheckContext.interval_s). Ein freier Zug geht an den Aufrufer, außer ein Check mit älterem Rang läuft vor dem nächsten freien Zug wieder; ein Eintrag verfällt, wenn sein Lauf einen Abstand überfällig ist. Erste Fassung (Warteschlange nur abgewiesener Checks, feste Haltezeit) hungerte Checks mit 30m/60m weiter aus (reviewer T3 Runde 1). Simuliert über 8 h: 15m+60m 18/32 und 7/8, 15m+30m 16/32 und 8/16, 15m+15m mit über 30 s Versatz je 11/32. Check-ID und Intervall reichen über den Params-Schlüssel _mail_queue an mail.probe, wie INSIDE_SHA256.
