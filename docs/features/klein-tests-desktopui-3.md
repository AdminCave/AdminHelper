<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-3 — Testcode-Audit Desktop-UI, Teil C (R-2362, R-2364, R-2419)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `ui-b` (`.ah-out/audit/tests/`, lokal). Nur vitest-Testcode unter
`apps/desktop/ui/src/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2362 (TUB-10):** Drei Dateien warten mit 30-s-Fristen, vitest beendet den Test aber nach 5 s: die Frist aus dem
  Wackler-Fix wirkt nicht, und die Meldung der Wartebedingung geht verloren.
- **R-2364 (TUB-13):** Der `IntersectionObserver`-Stub von `MonHeartbeatBar` und `MonSparkline` meldet sofort
  „sichtbar“. Das verzögerte Laden, das die Tests im Titel tragen, ist nicht geprüft; der Fehlerfall prüft die Leere
  zu einem Zeitpunkt, an dem auch der Erfolgsfall noch leer ist.
- **R-2419 (TUB-18):** Der Skeleton-Test von `MonitoringOverview` gilt nur als erster der Datei (modulweites
  `hasLoaded`); `MonitoringAlerts.test.ts` leert einen gemockten Store und stellt ihn nicht wieder her.

## Ziel & Nicht-Ziele
Ziel: drei Zeilen als Test, der grün ist und den Fund fängt. Nicht-Ziele: Produktcode ändern (auch kein Reset-Haken
im Store); Fälle, die das Produkt heute verfehlt.

## Zugeschnitten und zurückgestellt
Acht Zeilen sind ohne Produktzeile oder ohne Desktop-Live-Stack nicht grün zu bauen und wandern mit
`zurückgestellt --until`:
- Produkt: R-2270 (R-1974), R-2271 (R-1975), R-2359 (R-2069, R-2078), R-2360 (R-2071), R-2361 (R-0714, R-2066, R-2067).
- Live-E2E, lokal nicht lauffähig (kein Display): R-2363, R-2365, R-2418 (bis 2027-03-09).

## Betroffene Komponenten & Dateien
Komponente `desktop-ui`: `TunnelsTab.test.ts`, `SecServices.test.ts`, `ConnectionInspector.test.ts` (T1);
`MonHeartbeatBar.test.ts`, `MonSparkline.test.ts` (T2); `MonitoringOverview.test.ts`, eine neue Datei neben ihr,
`MonitoringAlerts.test.ts` (T3).

## Trade-offs
T1: `vi.setConfig({ testTimeout: 60_000 })` je Datei, wie in `ServiceList.test.ts`, statt einer globalen Anhebung:
nur die Dateien mit langer Wartefrist zahlen. T3: der Skeleton-Test zieht in eine eigene Datei (vitest isoliert
Dateien, also startet `hasLoaded` dort frisch), statt einen Reset-Haken in den Store zu bauen.

## Risiken & Rollback
Reiner Testcode; Rollback ist der Revert der Task.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
