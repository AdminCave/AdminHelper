# klein-tests-server-16 — Wackler im Konflikt-Test der Domain-Policy

## Problem
- R-2526: `test_the_conflicts_of_2000_hostnames_take_no_quadratic_time` (`apps/server/tests/test_frp_policy.py`) hat
  eine Wanduhr-Grenze von 0,25 s. Ein CI-Runner brauchte 0,267 s; der Code war nicht geändert.

## Ziel und Nicht-Ziele
Der Test fällt weiter bei paarweisem Vergleich, hängt aber nicht mehr am Tempo des Rechners: er misst die
Rechenzeit von `_conflicts` im Verhältnis zur paarweisen Referenz `_reference_conflicts` auf denselben Daten.
Kein Produktcode.

## Doku-Impact
Keine (nur Tests).

## Risiken
Die Referenz kostet den Test ein bis zwei Sekunden.
