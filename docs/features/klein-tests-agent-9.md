# Agent-Tests: Restlücken (Zug klein-tests-agent-9)

## Problem / Motivation
Die Zeilen nennen Test-Lücken im Agent, deren Produkt-Fixes inzwischen gemergt sind. Geprüft gegen main@91e4c38b3:
die meisten Lücken haben die Fix-Tests geschlossen. Offen ist:

- R-0597: kein Test für `0700` des Datenverzeichnisses bei provision ohne Monitor und für den Rückfall bei
  scheiterndem Ereignisprotokoll; der Kommentar in `sync_windows_test.go` nennt falsche Open-Flags von lumberjack;
  der Dienstname steht doppelt.
- R-0789: ein Test prüft nur `err != nil`; ein Kommentar behauptet mehr als die Assertion; leere Zertifikatskette,
  Pin-Schreibfehler und das Aufräumen des Diagnoseberichts sind ungetestet.
- R-2261: die Report-Tests lesen Platten und Sensoren des Testrechners; die Verdrahtung in den Report prüft kein Test.
- R-2335: der `recover` im WMI-Goroutine hat keinen Test (nur Windows-CI).

## Ziel & Nicht-Ziele
Tests und die kleinsten Nähte dafür. Kein geändertes Verhalten. Kein neuer FreeBSD-Lauf in der CI.

## Betroffene Komponenten & Dateien
`apps/agent` (siehe Ledger).

## Datenmodell / API / Migrationen
Keine.

## Risiken & Rollback
Nähte sind Paketvariablen; je Task ein Commit, einzeln revertierbar. Windows-Pfade prüft erst die PR-CI
(`rust-windows`/Go-Windows-Job), lokal nur `GOOS=windows go vet`.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
