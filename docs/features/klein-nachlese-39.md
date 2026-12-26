# klein-nachlese-39 — Nits aus klein-nachlese-36 (Roadmap R-2615)

## Problem
- Ein FreeBSD-Agent-Test nimmt eine erfolgreiche Verbindung über `closeAccepted` ab, das auf FreeBSD einen
  Fristablauf schluckt.
- Desktop-UI-Tests setzen eigene Fristen von 20, 40 und 60 s und unterlaufen damit die 90 s aus `vitest.config.ts`.
- Zwei Go-Tests haben einen vermischten Import-Block.
- Der Diagnosebericht ersetzt das Home-Verzeichnis nicht, wenn direkt dahinter `>`, `}`, ein Backtick, `!`, `?`
  oder `.-` steht.

## Ziel & Nicht-Ziele
Die vier Punkte beheben. Die 30-s-Fristen einzelner `waitFor` bleiben: sie begrenzen ein Warten, nicht den Test.

## Trade-off
Die Pfadgrenze wird negativ gefasst: ersetzt wird, sofern kein Namenszeichen (Buchstabe, Ziffer, `_`, `.`, `-`)
folgt. Im Zweifel ersetzt der Bericht also eher, als dass er einen Benutzernamen stehen lässt.

## Doku
keine (Tests und eine Kante des Anonymisierens).

## Risiken & Rollback
Ein Commit je Task, einzeln zurücknehmbar.
