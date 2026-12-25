<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-7: Agent-Tests (Haenger, Fristen, Test-PKI, Herkunft, WUA-Naht)

## Problem
- R-2525: `TestGuardDropsAConnectionAnotherSocketTook` wartet ohne Frist auf den Accept. Windows kann die
  zurueckgesetzte Verbindung vorher verwerfen; dann haengt der Test bis zum 10-min-Timeout.
- R-2440: kurze feste Fristen fuer positive Bedingungen (testing.md: mindestens 30 s).
- R-2441: vier Testdateien bauen eigene Test-PKIs neben `testpki`.
- R-2339: Fixtures fuer `pvesh`, `smartctl`, `zpool list`, `repadmin`, `w32tm` nennen ihre Herkunft nicht.
- R-2340: `winUpdates` hat keine Naht und keinen Test.

## Nicht-Ziele
Echte Mitschnitte von Hosts (eigene Zeile, braucht Kevins Systeme). Kein sichtbares Verhalten aendert sich.

## Doku-Impact
Keine (Tests; die Naht ist intern).

## Risiken
R-2340 beruehrt Windows-Produktcode (eine Paket-Variable statt des direkten Aufrufs); gefahren wird der Test nur im
Windows-Job der PR-CI, lokal nur Vet und Cross-Build.
