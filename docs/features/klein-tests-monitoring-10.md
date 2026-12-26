# Zug klein-tests-monitoring-10: Antwort des Umschaltens beschreibt das eigene Umschalten

## Problem
- **R-2553:** `test_two_toggles_at_once_never_leave_two_skips` liefert gelegentlich `[True, True]`. Die Route
  `POST /checks/{id}/toggle` liest `running` nach dem Commit, ohne die Zeilensperre; ein gleichzeitiges zweites
  Umschalten kann dazwischen liegen, und die Antwort des ersten nennt dann dessen Ergebnis.

## Ziel / Nicht-Ziele
`enabled` in der Antwort ist der Stand, den dieses Umschalten hergestellt hat, gelesen unter der Sperre. Der
Scheduler folgt weiter dem zuletzt committeten Stand.

## Doku-Impact
Keine (Feld und Bedeutung unverändert).

## Risiken
Gering: ein `flush` vor dem Commit.
