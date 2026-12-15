# Web: Routen, Hook-Schalter, Lösch-Rückfragen, Reihenfolge, Verträge, Barrierefreiheit, E2E — Task-Ledger
Status: erledigt · Branch: feature/kern-web-7 · Review: pro Task
Spec: docs/features/kern-web-7.md (Roadmap R-2095, R-2096, R-2213, R-2214, R-2215, R-2216, R-2217, R-2218)
Heavy: none — nur Web-Frontend (Svelte, Playwright-Specs); kein Server-, Gateway-, Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2216: Prototyp-Schlüssel sind keine Routen  [x]
Komponente: web · Dateien: apps/web/src/lib/routeGuard.ts, apps/web/src/lib/routeGuard.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @e5faa270f 2026-12-15T00:25:04+01:00
Review: approve (.ah-out/review/kern-web-7/T1.verdict.json)
Änderung: `resolveRoute` schlägt nur eigene Schlüssel der Tabelle nach (`Object.hasOwn`); `#constructor`, `#__proto__`, `#toString` landen auf `*`.
Beweis: Audit 2026-12-09 WEB-18, main@970875b74 routeGuard.ts:25-28 · Dedup-Key: bug:web:routeguard.ts:audit-2026-12-09-web-18
Test: die drei Pfade lösen auf `*` auf (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/routeGuard.test.ts
Doku: keine (Fehlerfall)

### T2 — R-2217: formatBytes für alle Größen  [x]
Komponente: web · Dateien: apps/web/src/lib/utils/formatBytes.ts, apps/web/src/lib/utils/formatBytes.test.ts, apps/web/src/modals/FrpStatusModal.svelte
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @ffab5c5fe 2026-12-15T00:29:07+01:00
Review: approve (.ah-out/review/kern-web-7/T2.verdict.json)
Änderung: `formatBytes` zieht als reine Funktion nach `lib/utils/formatBytes.ts` (neue Dateien mit SPDX-Header), kennt TB und PB und klemmt den Index auf 0 bis zur größten Einheit.
Beweis: Audit 2026-12-09 WEB-19, main@970875b74 FrpStatusModal.svelte:54-60 · Dedup-Key: bug:web:frpstatusmodal.svelte:audit-2026-12-09-web-19
Test: 0, 0.5, 1023, 1 TiB, 5 PiB, 2^70 ohne `undefined` (erst rot gegen die alte Logik).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/utils/formatBytes.test.ts src/modals/FrpStatusModal.test.ts
Doku: keine (Anzeige)

### T3 — R-2213: Hook-Schalter setzt den gewählten Zustand  [x]
Komponente: web · Dateien: apps/web/src/lib/stores/hooks.ts, apps/web/src/lib/stores/hooks.test.ts, apps/web/src/lib/api/hooks.ts, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Hooks.test.ts, apps/web/src/lib/stores/refreshGuard.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @cf6c5dd04 2026-12-15T00:36:55+01:00
Review: approve (.ah-out/review/kern-web-7/T3.verdict.json)
Änderung: Der Schalter schickt `PUT /api/hooks/{id}` mit `enabled: <gewählt>` statt `POST …/toggle`; die Antwort ersetzt den Eintrag.
Beweis: Audit 2026-12-09 WEB-15, main@970875b74 hooks.ts:63-68, Hooks.svelte:133-140,198-205, hooks/router.py:436 · Dedup-Key: bug:web:hooks.ts:audit-2026-12-09-web-15
Test: veraltete Liste (angezeigt aus, Server an) → Klick auf „an“ sendet `enabled: true` (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/hooks.test.ts src/pages/Hooks.test.ts src/lib/api/client.paths.contract.test.ts src/lib/stores/refreshGuard.test.ts
Doku: keine (Verhalten wie angezeigt)

### T4 — R-2215: Reihenfolge-Sicherung für Vorschau und Bearbeiten  [x]
Komponente: web · Dateien: apps/web/src/pages/Frp.svelte, apps/web/src/pages/Frp.preview.test.ts, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Hooks.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @9a30f0210 2026-12-15T00:43:02+01:00
Review: approve (.ah-out/review/kern-web-7/T4.verdict.json)
Änderung: `showPreview` und `openEdit` bekommen einen Generationszähler wie `load()` in Audit; eine Antwort, die nach Schließen oder einem neueren Aufruf kommt, wird verworfen.
Beweis: Audit 2026-12-09 WEB-17, main@970875b74 Frp.svelte:123-132, Hooks.svelte:65-73 · Dedup-Key: bug:web:frp.svelte:audit-2026-12-09-web-17
Test: späte erste Antwort nach zweitem Aufruf bzw. nach Schließen öffnet nichts (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Frp.preview.test.ts src/pages/Hooks.test.ts
Doku: keine (Fehlerfall)

### T5 — R-2214: Lösch-Rückfragen nennen das Objekt  [x]
Komponente: web · Dateien: apps/web/src/pages/Users.svelte, apps/web/src/pages/ApiKeys.svelte, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Users.test.ts, apps/web/src/pages/ApiKeys.test.ts, apps/web/src/pages/Hooks.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @2bbbe7881 2026-12-15T00:46:02+01:00
Review: approve (.ah-out/review/kern-web-7/T5.verdict.json)
Änderung: Die Rückfragen tragen Benutzername, Schlüssel- bzw. Hook-Namen (DE + EN).
Beweis: Audit 2026-12-09 WEB-16, main@970875b74 Users.svelte:57, ApiKeys.svelte:56, Hooks.svelte:88 · Dedup-Key: ref:web:users.svelte:audit-2026-12-09-web-16
Test: die Rückfrage enthält den Namen.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Users.test.ts src/pages/ApiKeys.test.ts src/pages/Hooks.test.ts src/lib/i18n/i18n.test.ts
Doku: keine (Text der Rückfrage)

### T6 — R-2218: Vertragstest für gespiegelte Server-Werte  [x]
Komponente: web · Dateien: apps/web/src/lib/api/constants.contract.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @332ccd15a 2026-12-15T00:49:12+01:00
Review: approve (.ah-out/review/kern-web-7/T6.verdict.json)
Änderung: Ein Vertragstest (neue Datei mit SPDX-Header) vergleicht `HOOK_EVENTS` mit `VALID_EVENTS` (`apps/server/app/modules/hooks/schemas.py`), die Felder von `FrpSupervisorStatus` mit dem Schema im OpenAPI-Snapshot und `LOGO_MAX_BYTES` mit dem Server-Wert, wie `client.paths.contract.test.ts` aus dem Quelltext gelesen.
Beweis: Audit 2026-12-09 WEB-21, main@970875b74 utils/hooks.ts:7-31, api/frp.ts:55-63, Notifications.svelte:63 · Dedup-Key: ref:web:hooks.ts:audit-2026-12-09-web-21
Test: der Vertragstest selbst; Gegenprobe mit einem entfernten Ereignis ist rot.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/api/constants.contract.test.ts
Doku: keine (Test)

### T7 — R-2095 (1): Überschriften und Dokumenttitel  [x]
Komponente: web · Dateien: apps/web/src/pages/Users.svelte, apps/web/src/pages/ApiKeys.svelte, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Frp.svelte, apps/web/src/pages/Audit.svelte, apps/web/src/pages/Login.svelte, apps/web/src/lib/components/layout/PageTitle.svelte, apps/web/src/lib/components/layout/PageTitle.test.ts, apps/web/src/pages/Certificates.svelte, apps/web/src/pages/Notifications.svelte, apps/web/src/pages/Placeholder.svelte, apps/web/src/pages/Placeholder.test.ts, apps/web/src/pages/Login.test.ts, apps/web/src/pages/Notifications.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @32e5fd0ab 2026-12-15T00:54:32+01:00
Review: approve (.ah-out/review/kern-web-7/T7.verdict.json)
Änderung: Jede Seite hat eine `h1` (neue Testdatei mit SPDX-Header), der Dokumenttitel folgt der Route („<Seite> · AdminHelper“). Mehr als acht Dateien, falls Certificates und Notifications dazukommen: eine Änderung je Seite, gemeinsam getestet.
Beweis: Audit 2026-12-09 WEB-12, main@970875b74 Users.svelte:71, Login.svelte:40-56, index.html:9 · Dedup-Key: bug:web:users.svelte:audit-2026-12-09-web-12
Test: je Route eine `h1` und der passende `document.title`.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/components/layout src/pages
Doku: keine (Struktur)

### T8 — R-2095 (2): Zustand nicht nur über Farbe, Spaltenköpfe, Fokus im Dialog  [x]
Komponente: web · Dateien: apps/web/src/modals/FrpStatusModal.svelte, apps/web/src/modals/FrpStatusModal.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @86db50c8a 2026-12-15T00:57:56+01:00
Review: approve (.ah-out/review/kern-web-7/T8.verdict.json)
Änderung: Zustände tragen Text neben der Farbe, leere Spaltenköpfe bekommen einen für Screenreader lesbaren Namen, beim Wechsel von Laden zu Inhalt bleibt der Fokus im Dialog.
Beweis: Audit 2026-12-09 WEB-12, main@970875b74 FrpStatusModal.svelte:89 · Dedup-Key: bug:web:users.svelte:audit-2026-12-09-web-12
Test: Zustandstext vorhanden, kein leerer `th`, Fokus nach dem Laden im Dialog.
Verify: bash scripts/dev/verify.sh web --strict -- src/modals/FrpStatusModal.test.ts src/lib/i18n/i18n.test.ts
Doku: keine (Barrierefreiheit)

### T9 — R-2096: E2E-Lücken und Wackler  [x]
Komponente: web · Dateien: apps/web/tests/live/smoke.live.spec.ts, apps/web/tests/e2e/session.spec.ts, apps/web/playwright.config.ts, apps/web/tests/e2e/login.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @ea163b46f 2026-12-15T01:02:08+01:00
Review: approve (.ah-out/review/kern-web-7/T9.verdict.json)
Änderung: Der Live-Smoke besucht auch `#/certificates` und `#/notifications`; eine Journey (neue Datei mit SPDX-Header) prüft Abmelden und abgelaufene Sitzung gegen die Mocks; ein Test, der erst im Wiederholungslauf grün wird, lässt den Lauf scheitern (`failOnFlakyTests` in CI).
Beweis: Audit 2026-12-09 WEB-14, main@970875b74 smoke.live.spec.ts:13, playwright.config.ts:57,74-77 · Dedup-Key: ref:web:smoke.live.spec.ts:audit-2026-12-09-web-14
Test: die neue Journey, lokal mit `npm run test:e2e -- tests/e2e/session.spec.ts` (Summary in den Commit-Body); der Live-Smoke läuft im Stack-Job der PR-CI.
Verify: bash scripts/dev/verify.sh web --strict
Doku: keine (Tests)

### T10 — Changelog  [x]
Komponente: web · Dateien: changelog.d/kern-web-7.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @eacf65c8c 2026-12-15T01:02:52+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fragment `### Fixed`/`### Changed` je Zeile, umlautfrei.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/routeGuard.test.ts
Doku: changelog.d/kern-web-7.md
Task-Review: am Ende

### T11 — R-2214: E2E-Specs erwarten den Dialogtext mit Namen  [x]
Komponente: web · Dateien: apps/web/tests/e2e/crud.spec.ts, apps/web/tests/live/smoke.live.spec.ts, tasks/kern-web-7.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @4808d47ba 2026-12-15T01:20:35+01:00
Review: approve (.ah-out/review/kern-web-7/T11.verdict.json)
Änderung: Die Lösch-Rückfragen nennen seit T5 das Objekt („Benutzer „e2e-user“ wirklich löschen?“); `crud.spec.ts` (Benutzer, API-Key) und der Live-Smoke erwarten noch den alten Text. Die Specs erwarten den neuen Text mit dem Namen.
Beweis: PR #818, Job „Web-Frontend (Playwright E2E)“ rot: crud.spec.ts:27 und :57, `Expected substring: "Benutzer wirklich löschen?"`
Test: `npm run test:e2e -- tests/e2e/crud.spec.ts` lokal (Summary in den Commit-Body); der Live-Smoke läuft im Stack-Job der PR-CI.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Users.test.ts
Doku: keine (Tests)

## Entscheidungen
- R-2096: Nur Chromium bleibt (dokumentierte CI-Entscheidung); der Logout-Mock ist schon serverkonform.
- R-2095: Überschrift und Dokumenttitel setzt eine Komponente `PageTitle` aus einem Schlüssel statt der Router (der kennt den Titel nicht, der Platzhalter zeigt je Rolle zwei); Router.svelte bleibt unverändert, ein Quelltext-Test hält jede Seite an `PageTitle`.
- R-2213: `api.toggle` entfällt (kein Aufrufer mehr). `PUT` leert `next_run` beim Ausschalten nicht sofort wie `/toggle`, das tut der Abgleich des Schedulers; eigene Server-Zeile statt Server-Änderung in diesem Web-Zug.
