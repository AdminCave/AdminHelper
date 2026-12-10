# Monitoring: Kappung der Mount- und Sensor-Serien je Server — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-63 · Review: pro Task
Spec: docs/features/kern-monitoring-63.md (Roadmap R-2006)
Heavy: none — nur der Push-Handler des Monitoring-Dienstes, kein Stack-, Gateway-, PKI- oder Install-Pfad; Unit-Tests mit gefälschtem Writer
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Mount- und Sensor-Serien je Server kappen (R-2006)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/agent.py, apps/monitoring/tests/test_agent_report.py, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-63.md, apps/monitoring/tests/conftest.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @b64beb714 2026-12-10T15:32:13+01:00
Review: approve (.ah-out/review/kern-monitoring-63/T1.verdict.json)
Änderung: `_report_lines` schreibt keinen Tag-Wert `mount` oder `sensor` über 256 Zeichen und je Server und Art höchstens 100 verschiedene Namen in 24 Stunden (Speicher im Prozess). Ein Entfallen wird höchstens stündlich je Server und Art geloggt. Tests für beide Grenzen, für bekannte Namen über der Grenze und für das Fenster.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html (Absatz Push-Handler), changelog.d/kern-monitoring-63.md

## Entscheidungen
- Entfallen statt Kürzen und die Grenzen 256 Zeichen und 100 Namen je 24 Stunden: Spec, Abschnitt Trade-offs.
