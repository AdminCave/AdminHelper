<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-web-3 — Testcode-Audit Web, Teil 3 (R-2255, R-2314, R-2315, R-2316, R-2317, R-2318, R-2400)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `pki-web` (`.ah-out/audit/tests/pki-web.md`, lokal). Nur Testcode unter
`apps/web/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2255 (TPW-01):** Der E2E-Mock filtert `GET /api/audit?action=` nach Teilstring, der Server vergleicht auf
  Gleichheit (`apps/server/app/modules/audit/router.py:44-45`); der Spec tippt `server` und erwartet `server.created`.
- **R-2314 (TPW-07):** Die Vertragstests sehen Pfad und Methode der Client-Aufrufe unter `lib/api/*.ts` und
  Statuscodes nicht (der Logout-Mock antwortet 204, der Server 200 mit Body).
- **R-2315 (TPW-09):** Der Schalter-Test beweist die Übernahme der Serverantwort nicht; die Rückfrage wird nie geprüft.
- **R-2316 (TPW-11):** Vier Mock-Specs prüfen weniger, als Titel oder Kommentar sagen.
- **R-2317 (TPW-13):** Keine Frist-Konfiguration (vitest, Testing Library, Playwright); 20-ms-Pausen als Negativbeweis.
- **R-2318 (TPW-14):** Die Freigabe der Scroll-Sperre des Modals ist nie geprüft (das `afterEach` setzt sie selbst zurück).
- **R-2400 (TPW-25):** i18n-Test ohne Gegenrichtung, Logo-Test ohne Warten, falscher Kopf der Mount-Smoke-Datei.

## Ziel & Nicht-Ziele
Ziel: je Zeile ein Test, der an der benannten Eigenschaft rot wird (Gegenprobe je Task). Nicht-Ziele:
- Produktcode ändern. R-2255 gleicht Mock und Spec an das **heutige** Serververhalten (exakter Aktionsname) an; ob das
  Freitextfeld Teilbegriffe finden soll (Server ändern), ist Kevins Entscheidung (offene Frage).
- R-2314: `FrpSupervisorStatus` nach `types.ts` verschieben (Produktdatei) und die Unit-Tests der übrigen API-Module
  einzeln anlegen; der Pfad-/Methoden-Test deckt sie.
- R-2318: die Umstellung des Escape-Falls (`FrpConfigModal.test.ts:332-335`) hängt an der Produktkorrektur R-2090.
- R-2400: der Prototyp-Schlüssel-Fall von `resolveRoute` ist für `constructor` heute rot (Produktfehler WEB-18); er
  kommt mit dessen Korrektur. Fünf API-Module ohne Testdatei: abgedeckt durch T2.
- R-2317: `failOnFlakyTests`/Retries der CI (R-2108) sind Harness.

## Betroffene Komponenten & Dateien
Komponente `web`: `tests/e2e/mocks.ts`, `crud.spec.ts`, `authz.spec.ts` (T1, T2), `src/lib/api/mocks.contract.test.ts`,
`types.contract.test.ts` (T2), `src/pages/Hooks.test.ts` (T3), `vitest.config.ts`, `vitest.setup.ts`,
`playwright.config.ts`, `src/lib/api/client.crosstab.test.ts` (T4), `src/lib/components/ui/primitives.test.ts` (T5),
`src/lib/i18n/i18n.test.ts`, `src/pages/Notifications.test.ts`, `src/mount.smoke.test.ts` (T6).

## Trade-offs
- Playwright-Mock-Specs laufen nicht im `verify.sh`; die Task fährt sie lokal (`npx playwright test` mit dem
  installierten Chromium, headless) und nennt das Ergebnis im Commit-Body.
- T4: 30 s statt Standardfristen verlängert nur die Meldung eines wirklich roten Tests; dafür keine Wackler unter Last.

## Risiken & Rollback
Nur Testcode; jede Task einzeln zurücknehmbar (`git revert`). T4 berührt alle Unit-Tests: ganze Suite als Verify.

## Doku-Impact
Keine (nur Tests).

## Offene Fragen
- **R-2255:** Soll das Audit-Aktionsfeld Teilbegriffe finden (Server auf `ilike` ändern, Kevins Verhalten) oder den
  exakten Namen verlangen (Platzhalter „connection.created“ spricht dafür)? Empfehlung: exakt lassen, Platzhalter
  genügt; eine Server-Änderung wäre eine eigene Zeile.
