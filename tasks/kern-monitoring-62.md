# kern-monitoring-62 — Nachlese Risikopfad agent.py — Task-Ledger
Status: geplant · Branch: feature/kern-monitoring-62 · Review: am Ende
Spec: docs/features/kern-monitoring-62.md (Roadmap R-1910)
Heavy: none — Monitoring-Logik im Bericht-Pfad; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Ende einer gebundenen Ausnahme nur auf offene Zeilen (R-1910)  [ ]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/agent.py, apps/monitoring/tests/test_agent_report.py
Änderung: `_end_broken_bindings` beendet eine gebundene Ausnahme per bedingtem UPDATE nur, solange ihr Ende noch nicht gesetzt ist, und zieht das geladene Objekt danach aus der Datenbank nach; ein zeitgleich gesetztes Ende behält seine Zuschreibung. Test zuerst rot: ein Ende, das nach dem Laden der Ausnahmen gesetzt wurde, bleibt nach dem Bericht stehen.
Beweis: main@2432f8da1 apps/monitoring/app/routers/agent.py:638-660 (_end_broken_bindings setzt ended_* ohne Bedingung) · Dedup-Key: REF:monitoring:arch-monitoring-neu-p2b:risk-nit
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py
Doku: keine (interne Korrektur)

## Entscheidungen
