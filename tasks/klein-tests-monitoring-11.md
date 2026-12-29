# Test-Lücken im Monitoring (klein-tests-monitoring-11) — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-11 · Review: pro Task
Spec: docs/features/klein-tests-monitoring-11.md (Roadmap R-2239, R-2251, R-2253, R-2293, R-2393)
Heavy: none — nur Testcode des Monitoring-Dienstes
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Glocken-Test ohne verdeckten Cooldown (R-2239)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_alerter_hub.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_alerter_hub.py) @01e8b69eb 2026-12-29T11:11:07+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-11/T1.verdict.json)
Änderung: Die Regel in `TestBellThroughProcessAlert` bekommt `cooldown_minutes=0`; ein Kommentar nennt, wo der Cooldown mit echten Zeilen geprüft wird (`test_alerter_cooldown.py`).
Beweis: test_alerter_hub.py:640-662, _CapturingDb ist nie im Cooldown · Dedup-Key: bug:monitoring:test_alerter_hub.py:r-2239
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alerter_hub.py
Doku: keine (nur Testcode)

### T2 — delta_gt mit Standard-Dämpfung durch apply_result (R-2251)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_probe_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_probe_checker.py) @c7b04c73b 2026-12-29T11:19:17+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-11/T2.verdict.json)
Änderung: Ein Test führt eine `delta_gt`-Regel über `ProbeChecker` und `apply_result` mit `consecutive_fails=3`: ein einzelner Anstieg bleibt ok, drei Anstiege in Folge werden warning.
Beweis: Testcode-Audit 2026-12-09 TMA-03 · Dedup-Key: bug:monitoring:test_probe_checker.py:testaudit-2026-12-09-tma-03
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_probe_checker.py
Doku: keine (nur Testcode)

### T3 — Sync löscht eine aus der Vorlage entfernte Alarmregel (R-2253)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_alert_rule_overrides.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_alert_rule_overrides.py) @1b013d7ed 2026-12-29T11:21:11+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-11/T3.verdict.json)
Änderung: Ein Test entfernt die Definition aus der Vorlage und synct: die Regel des Servers ist weg, auch eine vom Nutzer geänderte.
Beweis: Testcode-Audit 2026-12-09 TMB-01; kein Test entfernt eine Alarmdefinition und synct · Dedup-Key: bug:monitoring:test_template_sync.py:testaudit-2026-12-09-tmb-01
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alert_rule_overrides.py
Doku: keine (nur Testcode)

### T4 — Ein Ablauf mit den Defaults 3 und 30 (R-2293)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_alerter_cooldown.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_alerter_cooldown.py) @4af4b559f 2026-12-29T11:21:43+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-11/T4.verdict.json)
Änderung: Ein Test fährt mit `consecutive_fails=3` und Cooldown 30 über `apply_result` und den Alarmweg: erst die dritte Fehlmessung meldet, ein Rückfall im Cooldown wird gehalten und danach gemeldet.
Beweis: Testcode-Audit 2026-12-09 TMA-05 · Dedup-Key: ref:monitoring:test_alerter_sent_state.py:testaudit-2026-12-09-tma-05
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alerter_cooldown.py
Doku: keine (nur Testcode)

### T5 — Ping mit RTT 0.0 schreibt die Metrik (R-2393)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_ping.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ping.py) @9d1071fbd 2026-12-29T11:22:11+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-11/T5.verdict.json)
Änderung: Ein Test: antwortet der Ping mit `time=0.0 ms`, trägt das Ergebnis `ping_rtt_ms: 0.0`.
Beweis: app/checkers/ping.py:61-66 · Dedup-Key: ref:monitoring:test_ping.py:r-2393
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_ping.py
Doku: keine (nur Testcode)

## Entscheidungen
- R-2252, R-2254, R-2294, R-2295, R-2296, R-2298, R-2305 bis R-2308: durch Tests der Produkt-Fixes gedeckt, keine Task.
