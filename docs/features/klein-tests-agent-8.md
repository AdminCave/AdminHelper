# Agent-Tests ohne Last-Wackler (klein-tests-agent-8)

## Problem
- R-2574: `verify agent` war bei Last 36 rot, bei Last 6 grün. `TestHTTPSensorReadsNoBodyWithoutTheFieldBodyMatch`
  stubbt den Host nicht: der Guard fragt das echte Docker der Maschine, mit dessen Fristen.
  `TestReadWPCronStopsAServerThatSendsMoreThanItReads` hat 5 s als Frist, dazu 5 s je Lesen aus `wpDBTimeout`.
- R-2576: drei Tests in `guard_test.go` warten ohne Frist auf die angenommene Verbindung.

## Ziel & Nicht-Ziele
Die Tests hängen nicht an Docker oder an der Last der Maschine. Das Verhalten des Agents ändert sich nicht:
`wpDBTimeout` wird nur eine Variable, damit ein Test sie anheben kann, der Wert bleibt 5 s.

## Doku-Impact
Keine (nur Tests).

## Risiken & Rollback
Gering; Revert der Commits.
