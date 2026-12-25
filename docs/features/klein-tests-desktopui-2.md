<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-2 — Desktop-UI-Tests härten

Zug der Klein-Session (Roadmap R-2355, R-2356, R-2357, R-2358, R-2415, R-2416, R-2417; Quelle: Testcode-Audit
2026-12-09, TUA-11, -12, -14, -15, -16, -18, -19). Nur Testcode und Test-Konfiguration unter `apps/desktop/ui/`, kein
Produktcode, kein Tauri-Vertrag.

## Problem je Zeile
- **R-2355:** Der Offset-Fall (`+00:00`, `+0200`) ist nur für `parseServerTime` selbst und `ageText` getestet. Seit
  R-2065 (PR #796) gibt es eine gemeinsame Funktion; die Aufrufer `formatCheckTime`, `maintenance.ts` und
  `monitorExceptions.ts` haben keinen Test mit Offset und könnten wieder eigene Kopien bekommen.
- **R-2356:** 51 von 55 Wartestellen laufen mit der Standardfrist von 1 s (Regel: mindestens 30 s); es gibt keine
  globale Vorgabe. Dazu Settle-Helfer über `setTimeout(0)`.
- **R-2357:** Die Invariante „kein stilles Wiederherstellen der Sitzung“ hängt an dem Exportnamen `checkSession`.
- **R-2358:** Fake-Timer in `connectFlow.test.ts` werden im Testkörper statt in `afterEach` zurückgesetzt; ein Test in
  `monitoring.test.ts` nimmt den Ausgangszustand eines Modul-Singletons an statt ihn herzustellen.
- **R-2415:** `tokens.test.ts` zählt Deklarationen aus `src/mockups/` und aus TS-Zeichenketten mit; kein Mindestzähler.
- **R-2416:** Der Kommentar zu `CHECK_SHARED` in `sync-from-web.sh` sagt nicht, dass dieselben drei Typen beide
  Vertragstests feldweise gegen das Server-Schema halten und warum die Liste trotzdem so bleibt.
- **R-2417:** Adressen außerhalb RFC 5737 (`1.2.3.4`, `10.0.0.x`) in fünf Testdateien.

## Zuschnitt
- **Nicht in diesem Zug:** R-2354 (Tests zu UIL-03..06 gehören mit der Produktkorrektur in `kern-desktopui-3`: der
  rote Test zuerst; UIL-11..13 und -21 sind mit #796 getestet) und R-2074 (E2E braucht Display und Desktop-Binary,
  Verifikation nur im Sammellauf), R-2190 (ändert den IPC-Vertrag `terminal_write`, Kevins Bereich).
- **R-2416:** Der Audit empfiehlt „belassen oder streichen“; hier wird belassen und der Kommentar ergänzt (kein
  Ausbau, keine CI-Änderung).

## Doku-Impact
Keine (Testcode). Kein Fragment in `changelog.d/`.

## Risiken und Rollback
Die globale Frist (R-2356) macht einen hängenden Test erst nach `testTimeout` rot; `testTimeout` wird passend
gesetzt. Jede Task ist ein Commit und einzeln zurücknehmbar.

## Offene Fragen
Keine. R-2190 (Kevin: IPC-Vertrag) und die Verschiebungen stehen im Bericht.
