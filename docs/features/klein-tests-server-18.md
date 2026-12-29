# Server-Tests: Restlücken (Zug klein-tests-server-18)

## Problem / Motivation
Die Zeilen nennen Test-Lücken im Server, deren Produkt-Fixes gemergt sind. Geprüft gegen main@91e4c38b3: R-2249,
R-2286, R-2287, R-2288, R-2391 und R-2278 decken die Fix-Tests ab. Offen ist:

- R-0807: kein Test, dass ein gescheiterter GET durch den Monitoring-Proxy und der Webhook-Trigger kein Audit schreiben.
- R-2247: die Visitor-TOML des Generators geht nie an ein echtes frpc; `frpc verify` sieht nicht jede Tunnelform.
- R-2248: kein Lint für `maxLength`/`maxItems` in Request-Bodies (für Ganzzahl-Grenzen gibt es einen).
- R-2289: die Scheduler-Fixture leert `_unreadable_warned` nicht und lässt den Scheduler laufen.
- R-2244: kein Test, der `null` je Feld gegen eine bestehende Ressource schickt.

## Ziel & Nicht-Ziele
Nur Tests. Kein Schema wird verschärft (das wäre eine API-Änderung): der Lint hält den Bestand als Ausnahmeliste fest
und fällt bei einem neuen Feld ohne Grenze. Findet ein neuer Test einen Produktfehler, wird er eine Roadmap-Zeile,
kein Produkt-Fix in diesem Zug.

## Betroffene Komponenten & Dateien
`apps/server/tests` (siehe Ledger).

## Datenmodell / API / Migrationen
Keine.

## Risiken & Rollback
Nur Testcode; je Task ein Commit. Der Live-Test braucht Docker (wie die bestehende Datei).

## Doku-Impact
Keine.

## Offene Fragen
Keine.
