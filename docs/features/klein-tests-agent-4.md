<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-4 — Testcode-Audit Agent, Teil D (R-2338, R-2403)

Quelle: Testcode-Audit 2026-12-09, Zuschnitte `agent-a` und `agent-b` (`.ah-out/audit/tests/`, lokal). Nur Testcode
unter `apps/agent/internal/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2338 (TGB-09):** Die Fallback-Tests des Dienste-Sammlers und der Systemzustand-Test erwarten zwei Prozess-Starts
  in einem Kontext von 300 ms und eine Rückkehr in 3 s. Das sind Fristen für positive Bedingungen; unter Last startet
  der zweite Prozess nicht mehr rechtzeitig (Regel: mindestens 30 s).
- **R-2403 (TGB-14):** Mehrere Testdateien bauen je eine eigene Test-PKI. `enroll` und `provision` nutzen seit
  klein-tests-agent-3 (`testpki`) die gemeinsame; `selfupdate/client_test.go` baut weiter eine eigene (CA, Gateway-Leaf,
  Agent-Identität).

## Ziel & Nicht-Ziele
Ziel: beide Zeilen als Test, der grün ist und den Fund fängt. Nicht-Ziele: Produktcode ändern; Fälle, die das Produkt
heute verfehlt.

## Zugeschnitten und zurückgestellt
Neun Zeilen sind ohne Produkt- oder Windows-Lauf nicht grün zu bauen und wandern mit `zurückgestellt --until` zu ihren
Produktzeilen: der neue Test wäre rot, bis die Produktzeile das Verhalten ändert.
- R-2259 (R-1965), R-2260 und R-2337 (R-1962), R-2261 (R-1961, R-1963, R-2029), R-2333 (R-2031), R-2334 (R-2028),
  R-2335 (R-2032), R-2336 (R-2033).
- R-2325: der Klebecode des Windows-Selbst-Updates braucht eine Naht im Produktcode und läuft nur auf Windows.

## Umfang der beiden Zeilen
R-2338 deckt von den Stellen des Befunds nur den Dienste-Fallback und den Systemzustand; R-2403 nur `selfupdate`.
Der Rest steht als eigene Roadmap-Zeile (neu) und in `## Entscheidungen` des Ledgers.

## Betroffene Komponenten & Dateien
`apps/agent/internal/monitor/services_linux_test.go`, `system_linux_test.go` (T1);
`apps/agent/internal/testpki/testpki.go`, `selfupdate/client_test.go` (T2). Komponente `agent`.

## Trade-offs
T1: statt eines festen 300-ms-Kontexts endet der Kontext, sobald die Bedingung erreicht ist (zweiter Aufruf im Log);
die Frist ist nur noch die Obergrenze für ein Hängen. T2: `testpki` bekommt, was `selfupdate` braucht (Server-Leaf mit
IP, Client-Leaf, benannte CA); ändert sich dadurch, was ein Test prüft, bleibt `client_test.go` bei seiner PKI und die
Zeile geht zurück.

## Doku-Impact
Keine (nur Tests).

## Risiken & Rollback
Nur Testcode; Rollback ist ein Revert des Commits.
