<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# klein-tests-desktop-10: Desktop-Testaudit, Rest und ein Wackler

## Problem je Zeile
- R-2346: `with_timeouts_builds_a_valid_client` bleibt grün, wenn die Timeouts fehlen (Redirect-Tests gibt es seit R-2040).
- R-2349: die Fenstergrenze der Terminal-/SFTP-Befehle hängt an handgepflegten Listen.
- R-2350: positive Wartegrenzen unter 30 s; Negativnachweise, die grün werden, bevor der Thread läuft.
- R-2412: Testverzeichnisse, die nach rotem Lauf oder immer liegen bleiben; ein Windows-Test schreibt ins echte Temp.
- R-2413: `sftp-server` nur unter dem Debian-Pfad, Voraussetzungen nirgends genannt.
- R-2414: Adressen außerhalb RFC 5737.
- R-2436: der Stub schreibt unter Last seine pid-Datei nicht innerhalb von 300 ms.

R-2347 und R-2348 fahren nicht mit: `clean_at_start` mit Test (R-1966) und
`output_nobody_acknowledges_holds_the_program_until_it_is_acknowledged` (R-1971) decken sie.

## Nicht-Ziele
Kein gemeinsamer Scratch-Helfer für alle Module, kein Test-Hook im Produktcode für die Negativnachweise.

## Doku-Impact
`DEVELOPMENT.md` nennt die Voraussetzungen der Desktop-Tests (R-2413).

## Risiken
Nur Testcode, außer einem Verzeichnis-Parameter für `write_rdp_file` (Windows, prüft die PR-CI).
