# kern-monitoring-62 — Nachlese Risikopfad agent.py

Roadmap: R-1910 (Kevin 2026-12-07: angenommen; verschoben aus kern-monitoring-60, weil es an
feature/kern-monitoring-61 hing, gemergt 2026-12-08 als #759).

## Problem / Motivation
- **R-1910:** Nachlese eines Prüfer-Nits auf einem Risikopfad in `apps/monitoring/app/routers/agent.py`
  (`_end_broken_bindings`, Einzelheiten privat): Das Ende einer gebundenen Ausnahme durch das System kann ein
  zeitgleiches Ende durch einen Nutzer in der Zuschreibung überschreiben. Folge nur die Zuschreibung des Endes.

## Ziel & Nicht-Ziele
Ziel: Das System beendet nur eine Ausnahme, die beim Schreiben noch offen ist; ein schon gesetztes Ende bleibt mit
seiner Zuschreibung stehen. Nicht-Ziel: eine Änderung an der Sperre der Zustandszeile oder an der Regel, wann eine
Bindung bricht (ADR 0004 §6.5).

## Betroffene Komponenten & Dateien
- monitoring: `app/routers/agent.py` (`_end_broken_bindings`), `tests/test_agent_report.py`.

## Datenmodell / API / Migrationen
Keine Änderung an Schema, API oder Migrationen.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- Bedingtes UPDATE (`… WHERE ended_at IS NULL`) und das geladene Objekt aus der Datenbank nachziehen (empfohlen): eine
  Anweisung, kein zusätzliches Sperren.
- Die Ausnahmezeilen unter der Sperre neu laden: mehr Lesezugriffe je Bericht, gleiches Ergebnis.

## Risiken & Rollback
Gering; ein Revert stellt das alte Verhalten her. Ruht eine Ausnahme schon, bleibt ihr Objekt wie bisher neu bewertet.

## Doku-Impact
Keine (interne Korrektur ohne dokumentiertes Verhalten).

## Offene Fragen
Keine.
