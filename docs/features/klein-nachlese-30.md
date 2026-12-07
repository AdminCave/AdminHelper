<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-30 — Nachlese arch-monitoring-neu-p2 und -p2b (R-1906, R-1893, R-1895)

## Problem
Die Prüfer von `arch-monitoring-neu-p2` und `-p2b` ließen 18 Nits stehen (ein Nit von R-1906, `_rule_key` in
`routers/exceptions.py`, ist mit T15 schon behoben):
- **R-1906 (9):** Spec nennt `cond_check_id` und die Downgrade-Folgen nicht; Kommentar in `tag_sync.py` behauptet
  mehr, als gilt; zwei Docstring-Zeilen über 100 Zeichen und ein ungleichmäßiger Umbruch; `loadExceptions` in
  `MonitoringHidden` und `ObjectDrawer` ohne Schutz gegen eine veraltete Antwort; `ruleKey` in `monitorObjects.ts`
  nimmt `??`, der Server `or` (bei Schlüssel `''` hießen die Regeln verschieden); Spec nennt `condition` ohne `checkId`.
- **R-1893 (7):** Testlücken (NULL-Spalte, SMART-Schwelle, Zeitzone der Datumserwartung, Escape-Reihenfolge) und drei
  UI-Zustandsfehler (`load()` ohne Session, `selected` bleibt gesetzt, `navOpen` bleibt beim Verbreitern offen).
- **R-1895 (1):** Die Entwickler-Doku sagt, eine nicht bewertete Kennzahl trage weder Schwellen noch Status; `free`
  bei `mount` trägt `warn` und `below` ohne Status.

## Ziel & Nicht-Ziele
Jedes Nit wird behoben oder, wo der Befund nicht trägt, mit Grund im Ledger verworfen. Kein neues Verhalten, keine
API- oder Schemaänderung.

## Betroffene Komponenten & Dateien
`apps/monitoring` (Kommentare, Docstrings, zwei Tests), `apps/desktop/ui` (Modell, Store, drei Komponenten, Tests),
`docs/features/arch-monitoring-neu-p2b.md`, `docs/developer/monitoring.html` (DE+EN).

## Doku-Impact
Die Entwickler-Doku Monitoring (DE+EN) wird in einem Satz korrigiert, die p2b-Spec ergänzt. Sonst keine.

## Risiken & Rollback
Gering: nur Kommentare, Tests, Doku und zwei Schutzlogiken in der UI. Je Task einzeln zurücknehmbar.

## Offene Fragen
Keine.
