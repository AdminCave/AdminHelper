<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-web-3 — Testcode-Audit Web, Teil 3 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-web-3 · Review: pro Task
Spec: docs/features/klein-tests-web-3.md (Roadmap R-2255, R-2314, R-2315, R-2316, R-2317, R-2318, R-2400)
Heavy: none — nur Web-Testcode, hermetisch (Playwright-Mock-Specs lokal, kein Stack)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2255, R-2316 — Mock-Specs: exakter Aktionsfilter, Nav-Zählung, PUT-Body, Logout-POST, echter Klick  [x]
Komponente: web · Dateien: apps/web/tests/e2e/mocks.ts, apps/web/tests/e2e/crud.spec.ts, apps/web/tests/e2e/authz.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @483ab2165 2026-12-10T09:28:46+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-01 · Dedup-Key: bug:web:mocks.ts:testaudit-2026-12-09-tpw-01; TPW-11 · Dedup-Key: ref:web:authz.spec.ts:testaudit-2026-12-09-tpw-11
Änderung: Der Mock filtert `action` auf Gleichheit wie der Server, der Spec tippt `server.created`. Die Nicht-Admin-Zählung steht nach dem Seitentitel, der FRP-Spec prüft den PUT-Body (leeres Token wird nicht gesendet), der Logout-Spec erwartet den `POST /api/auth/logout`, das FRP-Formular wird per Klick auf den Knopf abgeschickt. Gegenprobe: Mock zurück auf `includes` bzw. Nav-Filter entfernt ⇒ der Spec ist rot. Playwright-Lauf lokal im Commit-Body.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/api/mocks.contract.test.ts
Doku: keine (nur Tests)

### T2 — R-2314 — Vertragstest für Pfad und Methode der Client-Aufrufe, Statuscodes der Mocks  [x]
Komponente: web · Dateien: apps/web/src/lib/api/mocks.contract.test.ts, apps/web/src/lib/api/types.contract.test.ts, apps/web/tests/e2e/mocks.ts, apps/web/src/lib/api/client.paths.contract.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @72967d81d 2026-12-10T09:35:17+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-07 · Dedup-Key: ref:web:mocks.contract.test.ts:testaudit-2026-12-09-tpw-07
Änderung: Ein Vertragstest liest die `http.get/post/put/del`-Aufrufe der API-Module (TypeScript-API) und verlangt Pfad und Methode in `paths` des Server-Snapshots; `MOCK_FIXTURES` bekommt den Status je Route (auch 204) und wird gegen `responses` gehalten, der Logout-Mock folgt dem Server. Selbsttest mit erfundenem Pfad. Gegenprobe: umbenannter Pfad im Client und anderer Status im Mock je rot.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/api/mocks.contract.test.ts src/lib/api/types.contract.test.ts src/lib/api/client.paths.contract.test.ts
Doku: keine (nur Tests)
Abhängt von: T1

### T3 — R-2315 — Hooks: Schalter folgt der Serverantwort, Rückfrage wird geprüft  [x]
Komponente: web · Dateien: apps/web/src/pages/Hooks.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @a3c5153ec 2026-12-10T09:38:46+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-09 · Dedup-Key: ref:web:hooks.test.ts:testaudit-2026-12-09-tpw-09
Änderung: Der Schalter-Test wartet auf den Store-Wert (`get(hooks)[0].enabled`), dazu der Fall „Server antwortet unverändert“; die Rückfrage für Rotieren und Löschen wird einmal mit `false` beantwortet und löst keinen Request aus. Gegenprobe: Rückfrage in `Hooks.svelte` entfernt ⇒ rot.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Hooks.test.ts
Doku: keine (nur Tests)

### T4 — R-2317 — Fristen: 30 s statt Standard, 20-ms-Pausen  [x]
Komponente: web · Dateien: apps/web/vitest.config.ts, apps/web/vitest.setup.ts, apps/web/playwright.config.ts, apps/web/src/lib/api/client.crosstab.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @3f14c10bf 2026-12-10T09:43:17+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-13 · Dedup-Key: ref:web:vitest.config.ts:testaudit-2026-12-09-tpw-13
Änderung: `asyncUtilTimeout` und `testTimeout` auf 30 s, Playwright `expect.timeout` 30 s; die festen 20-ms-Pausen in `client.crosstab.test.ts` warten auf eine Bedingung oder tragen die Begründung als Negativprobe. Retries bleiben (CI, Harness). Gegenprobe: ein Test, der 2 s nach dem Aufruf einlöst, besteht mit der Konfiguration (vorher rot, Wegwerf-Probe).
Verify: bash scripts/dev/verify.sh web --strict
Doku: keine (nur Tests)

### T5 — R-2318 — Modal: Scroll-Sperre wird freigegeben, gestapelt bleibt sie  [x]
Komponente: web · Dateien: apps/web/src/lib/components/ui/primitives.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @dfcea1bd5 2026-12-10T09:45:45+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-14 · Dedup-Key: ref:web:primitives.test.ts:testaudit-2026-12-09-tpw-14
Änderung: Das Zurücksetzen im `afterEach` entfällt; Tests „öffnen, schließen ⇒ leer“ und „zwei gestapelt, oberes zu ⇒ weiter `hidden`“. Der Escape-Fall in `FrpConfigModal.test.ts` bleibt (R-2090). Gegenprobe: Teardown in `Modal.svelte` entfernt ⇒ rot.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/components/ui/primitives.test.ts
Doku: keine (nur Tests)

### T6 — R-2400 — Kleines im Web: i18n-Gegenrichtung, Logo-Test, Smoke-Kopf  [x]
Komponente: web · Dateien: apps/web/src/lib/i18n/i18n.test.ts, apps/web/src/pages/Notifications.test.ts, apps/web/src/mount.smoke.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @5c401c28d 2026-12-10T09:49:38+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TPW-25 · Dedup-Key: ref:web:routeguard.test.ts:testaudit-2026-12-09-tpw-25
Änderung: Der i18n-Test nimmt Testdateien aus der Verwender-Suche und prüft die Gegenrichtung (jeder benutzte Schlüssel existiert); der Logo-Test wartet statt „noch kein Fetch“ unmittelbar nach dem Ereignis; der Kopf von `mount.smoke.test.ts` nennt die geprüften Komponenten. Prototyp-Schlüssel im Wächter und die fünf API-Module: siehe Spec (Nicht-Ziele). Gegenprobe: ein Schlüssel im Wörterbuch umbenannt ⇒ rot.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/i18n/i18n.test.ts src/pages/Notifications.test.ts src/mount.smoke.test.ts
Doku: keine (nur Tests)

### T7 — R-2315, R-2400 — Fristen der Wartestellen in Hooks- und Notifications-Test (Abschlussprüfung)  [x]
Komponente: web · Dateien: apps/web/src/pages/Hooks.test.ts, apps/web/src/pages/Notifications.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @9acb56ab9 2026-12-10T09:58:55+01:00
Review: approve (.ah-out/review/klein-tests-web-3/T7.verdict.json)
Änderung: Die `vi.waitFor`-Aufrufe in `Hooks.test.ts` und der neue im Logo-Test von `Notifications.test.ts` tragen `{ timeout: 30_000 }` (vitests 1-s-Standard gilt sonst, `asyncUtilTimeout` greift dort nicht). Die übrigen `vi.waitFor` im Web-Baum werden als Roadmap-Zeile geführt.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Hooks.test.ts src/pages/Notifications.test.ts
Doku: keine (nur Tests)

## Entscheidungen
- Offen für Kevin (kein Hindernis für den Bau): R-2255 Teilstring oder exakter Aktionsname; der Zug gleicht an das heutige Serververhalten an.
