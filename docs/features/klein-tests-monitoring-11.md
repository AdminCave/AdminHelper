# Test-Lücken im Monitoring (Zug klein-tests-monitoring-11)

Roadmap R-2239, R-2251, R-2253, R-2293, R-2393. Nur Tests in `apps/monitoring`, kein Produktcode.

## Problem je Zeile
- R-2239: Der Glocken-Test `TestBellThroughProcessAlert` arbeitet mit einer Attrappen-DB, die nie im Cooldown ist, und
  mit einer Regel mit Cooldown 30. Seine erwartete Folge stimmt nur, weil der Cooldown nie greift.
- R-2251: Keine `delta_gt`-Regel läuft mit der Standard-Dämpfung 3 durch `apply_result`. (`drop_pct_gt` hat R-1957 mit
  Dämpfung 1 und eigenen Tests geschlossen.)
- R-2253: Der Zweig des Vorlagen-Syncs, der eine aus der Vorlage entfernte Alarmregel löscht
  (`app/template_sync.py`, `_sync_alerts_for_server`), läuft in keinem Test.
- R-2293: Kein Ablauf fährt mit den Produktions-Defaults `consecutive_fails=3` und Cooldown 30.
- R-2393: Die RTT 0.0 des Ping-Checks ist ungetestet (`if rtt is not None`, nicht `if rtt`).

## Ziel und Nicht-Ziele
- Ziel: je Zeile ein Test, der bei einem Fehler an genau dieser Stelle rot wird.
- Nicht-Ziel: Verhalten ändern. Zeigt ein Test einen Produktfehler, wird er eine Roadmap-Zeile.
- Nicht-Ziel: die offene Frage, ob `delta_gt`-Regeln mit Dämpfung 3 so gemeint sind (Spec monitoring-einmal-regeln,
  Nicht-Ziele). Der Test hält das heutige Verhalten fest.

## Doku-Impact
Keine.

## Risiken und Rollback
Nur Testcode; Rücknahme per Revert.
