# Desktop-UI-Test-Luecken (Zug klein-tests-desktopui-4)

Roadmap: R-0784, R-2268, R-2359.

## Problem
- R-0784: ohne Test sind eine gespeicherte Sprache `fr` auf deutschem System, die Quelle `file` beim Neuladen der
  Verbindungen und der Wechsel auf eine andere Sync-URL, die fehlschlaegt.
- R-2268: `probeTarget` hat keinen Fall fuer `host:port` ohne Schema.
- R-2359: kein Test faehrt bei einem Doppelklick die Folge click, click, dblclick.

## Ziel und Nicht-Ziele
Nur Tests. Kein Produktcode. Wie oft ein Doppelklick auf den Verbinden-Knopf verbinden soll, legt dieser Zug nicht
fest (eigene Roadmap-Zeile).

## Doku-Impact
Keine.

## Risiken und Rollback
Nur Testdateien; ein Revert je Commit.
