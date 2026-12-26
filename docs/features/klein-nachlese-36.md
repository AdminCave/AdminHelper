# Nachlese 36 (klein-nachlese-36)

## Problem
- R-2583: der Diagnosebericht behält den Home-Pfad samt Benutzernamen, wenn nach ihm ein Punkt und dann ein
  Satzzeichen steht (`.)`, `."`, `...`).
- R-2584: drei Desktop-UI-Tests überschreiten unter Last ihre Frist (35 s je Test, 10 s je Hook).
- R-2580: ein Doku-Satz und zwei Tests zum Monitoring-Zug kern-monitoring-69.
- R-2575, R-2582, R-2601: Nits aus früheren Zügen (Imports, E2E-Selektoren und Kommentare, Probe-Tests).
- R-2603: Die Schemathesis-Tests beenden den Alert-Pool des Prozesses; ein späterer Test im selben Lauf findet ihn geschlossen.

## Ziel & Nicht-Ziele
Die Funde beheben. Am sichtbaren Verhalten ändert sich nur R-2583 (der Bericht ersetzt mehr).

## Doku-Impact
`docs/admin/monitoring.html` DE+EN (R-2580): Compose-Projekt und gleichnamiger Einzelcontainer.

## Risiken & Rollback
Gering; Revert der Commits.
