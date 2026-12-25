<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-9 — Test-Luecken Monitoring (R-2505, R-2507) — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-9 · Review: am Ende
Spec: docs/features/klein-tests-monitoring-9.md (Roadmap R-2505, R-2507)
Heavy: none — nur Monitoring-Tests
DoD je Task: CLAUDE.md (Tests gruen, Lint sauber, SPDX bei neuen Dateien).
Task-Status: [ ] offen · [x] fertig · [~] uebersprungen (Grund) · [?] braucht Entscheidung

### T1 — Lifespan-Fixture laesst den echten Alarm-Pool offen (R-2505)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_template_overrides.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_template_overrides.py) @e9bede02a 2026-12-25T14:43:51+01:00
Review: am Ende (Branch-Review)
Änderung: `start` gibt dem Lauf einen eigenen `_alert_pool` (monkeypatch), wie `alert_pool` in `test_check_engine.py`. Erst der rote Test: nach `start()` nimmt `check_engine._alert_pool` noch Arbeit an.
Beweis: Branch-Review kern-monitoring-65 · apps/monitoring/tests/test_template_overrides.py:580 · Dedup-Key: bug:monitoring:test_template_overrides.py:alert_pool
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_overrides.py
Doku: keine (nur Test)

### T2 — Paritaetstest load_mutings gegen load_muting (R-2507)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_load_mutings_parity.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_load_mutings_parity.py) @6fcd74642 2026-12-25T14:45:19+01:00
Review: am Ende (Branch-Review)
Änderung: neue Testdatei mit SPDX-Header: Ausnahmen mit Bedingung und mit Tags, mehrere Zeitpunkte (auch einer, an dem der gelesene Wert veraltet ist); `load_mutings(db, times)[t]` stumm-stellt dieselben Checks wie `load_muting(db, t)`. Gegenprobe: ein Zeitpunkt, an dem sich beide Antworten von einem anderen Zeitpunkt unterscheiden.
Beweis: Branch-Review kern-monitoring-65 · apps/monitoring/app/exception_scope.py:722
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_load_mutings_parity.py
Doku: keine (nur Test)

### T3 — Frist des Pool-Tests auf 30 s (R-2505)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_template_overrides.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_template_overrides.py) @4430fc174 2026-12-25T14:55:41+01:00
Review: am Ende (Branch-Review)
Änderung: `result(timeout=5)` -> `result(timeout=30)`: die Obergrenze prueft der Test nicht selbst (testing.md, „Fristen“; Fund der Abschlusspruefung).
Beweis: Branch-Review klein-tests-monitoring-9 · apps/monitoring/tests/test_template_overrides.py:600
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_overrides.py
Doku: keine (nur Test)

## Entscheidungen
- 2026-12-25 (Session): R-2553 faehrt nicht mit (`tests/test_exceptions_api.py` aendert der offene Branch feature/arch-monitoring-neu-p2c); naechster Zug klein-tests-monitoring-10. Der Test fuer R-2507 liegt aus demselben Grund in einer eigenen Datei.
