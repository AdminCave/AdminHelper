# Web: Benutzerformular, FRP-Status, Ladefehler, Toasts, Dialoge, Test-Versand, schmale Ansicht, Kontrast — Task-Ledger
Status: erledigt · Branch: feature/kern-web-6 · Review: pro Task
Spec: docs/features/kern-web-6.md (Roadmap R-2086, R-2087, R-2088, R-2089, R-2090, R-2091, R-2093, R-2094)
Heavy: none — nur Web-Frontend (Svelte); kein Server-, Gateway-, Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2086: Benutzer bearbeiten schickt nur geänderte Rechte  [x]
Komponente: web · Dateien: apps/web/src/lib/utils/userForm.ts, apps/web/src/lib/utils/userForm.test.ts, apps/web/src/modals/UserModal.svelte, apps/web/src/modals/UserModal.test.ts, apps/web/src/lib/api/types.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @148feb276 2026-12-14T22:37:08+01:00
Review: approve (.ah-out/review/kern-web-6/T1.verdict.json)
Änderung: `userUpdatePayload` vergleicht mit dem Stand beim Öffnen und schickt `is_admin` und `server_ids` nur, wenn sie sich geändert haben (`server_ids` ohne Reihenfolge).
Beweis: Audit 2026-12-09 WEB-03, main@970875b74 userForm.ts:32-36, Users.svelte:46-49 · Dedup-Key: bug:web:userform.ts:audit-2026-12-09-web-03
Test: reiner Passwortwechsel sendet keine Rechte; geänderte Rechte werden gesendet (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/utils/userForm.test.ts src/modals/UserModal.test.ts src/lib/api/types.contract.test.ts
Doku: keine (Verhalten wie dokumentiert)

### T2 — R-2087: FRP-Status zeigt den Ladefehler  [x]
Komponente: web · Dateien: apps/web/src/modals/FrpStatusModal.svelte, apps/web/src/modals/FrpStatusModal.test.ts, apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/lib/components/ui/LoadState.svelte
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @9cb84cc3b 2026-12-14T22:42:13+01:00
Review: approve (.ah-out/review/kern-web-6/T2.verdict.json)
Änderung: Ein Fehler von `api.status()` setzt einen Fehlerzustand; der Dialog zeigt die Meldung und „Erneut versuchen“ statt dauerhaft „Wird geladen…“.
Beweis: Audit 2026-12-09 WEB-04, main@970875b74 FrpStatusModal.svelte:39-52,64 · Dedup-Key: bug:web:frpstatusmodal.svelte:audit-2026-12-09-web-04
Test: abgelehntes `status()` zeigt Fehler und Wiederholen; Wiederholen lädt neu (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/modals/FrpStatusModal.test.ts src/lib/i18n/i18n.test.ts
Doku: keine (Fehlerzustand)

### T3 — R-2088: Laden, Fehler und leer unterscheiden (Users, ApiKeys, Hooks)  [x]
Komponente: web · Dateien: apps/web/src/lib/components/ui/LoadState.svelte, apps/web/src/pages/Users.svelte, apps/web/src/pages/ApiKeys.svelte, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Users.test.ts, apps/web/src/pages/ApiKeys.test.ts, apps/web/src/pages/Hooks.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @df9fc4870 2026-12-14T22:46:38+01:00
Review: approve (.ah-out/review/kern-web-6/T3.verdict.json)
Änderung: Neue Komponente `LoadState` (SPDX-Header) zeigt Laden oder Fehler mit „Erneut versuchen“; die drei Seiten führen einen Ladezustand und zeigen nach einem Fehler nicht „keine Daten“.
Beweis: Audit 2026-12-09 WEB-05, main@970875b74 Users.svelte:33-39,78, ApiKeys.svelte:77, Hooks.svelte:153 · Dedup-Key: bug:web:users.svelte:audit-2026-12-09-web-05
Test: je Seite: Ladefehler zeigt Fehler statt Leerzustand, Wiederholen lädt (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Users.test.ts src/pages/ApiKeys.test.ts src/pages/Hooks.test.ts
Doku: keine (Fehlerzustand)

### T4 — R-2088: Laden, Fehler und leer unterscheiden (Audit, Frp, Certificates)  [x]
Komponente: web · Dateien: apps/web/src/pages/Audit.svelte, apps/web/src/pages/Frp.svelte, apps/web/src/pages/Certificates.svelte, apps/web/src/pages/Audit.test.ts, apps/web/src/pages/Frp.test.ts, apps/web/src/pages/Certificates.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @c83a8d872 2026-12-14T22:51:37+01:00
Review: approve (.ah-out/review/kern-web-6/T4.verdict.json)
Änderung: Dieselbe Unterscheidung mit `LoadState` für die übrigen drei Seiten.
Beweis: Audit 2026-12-09 WEB-05, main@970875b74 Audit.svelte:122, Frp.svelte:206, Certificates.svelte:56-58 · Dedup-Key: bug:web:users.svelte:audit-2026-12-09-web-05
Test: je Seite: Ladefehler zeigt Fehler statt Leerzustand, Wiederholen lädt (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Audit.test.ts src/pages/Frp.test.ts src/pages/Certificates.test.ts
Doku: keine (Fehlerzustand)
Abhängt von: T3

### T5 — R-2089: Fehler-Toasts bleiben und werden angesagt  [x]
Komponente: web · Dateien: apps/web/src/lib/stores/notifications.ts, apps/web/src/lib/components/ui/Toast.svelte, apps/web/src/lib/stores/notifications.test.ts, apps/web/src/lib/components/ui/Toast.test.ts, apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/pages.load.test.ts, apps/web/tests/e2e/crud.spec.ts, apps/web/tests/live/smoke.live.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @56134e0ea 2026-12-14T23:04:34+01:00
Review: approve (.ah-out/review/kern-web-6/T5.verdict.json)
Änderung: Fehler-Toasts bleiben, bis sie weggeklickt werden (neue Testdatei `Toast.test.ts` mit SPDX-Header); jeder Toast trägt seine Art als Text für Screenreader; Fehler stehen in einer `role="alert"`-Region.
Beweis: Audit 2026-12-09 WEB-06, main@970875b74 notifications.ts:22,35-37, Toast.svelte:13-19 · Dedup-Key: bug:web:notifications.ts:audit-2026-12-09-web-06
Test: Fehler-Toast nach Ablauf der Zeit noch da, Erfolg weg; Art als Text, Fehler in alert-Region (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/notifications.test.ts src/lib/components/ui/Toast.test.ts src/pages.load.test.ts src/lib/i18n/i18n.test.ts
Doku: → T9

### T6 — R-2090: Dialoge schließen nicht versehentlich  [x]
Komponente: web · Dateien: apps/web/src/lib/components/ui/Modal.svelte, apps/web/src/lib/components/ui/primitives.test.ts, apps/web/src/modals/ApiKeyModal.svelte, apps/web/src/modals/EnrollTokenModal.svelte, apps/web/src/modals/WebhookTokenModal.svelte, apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/modals/KeyRevealModal.svelte, apps/web/src/modals/KeyRevealModal.test.ts, apps/web/src/modals/ApiKeyModal.test.ts, apps/web/src/modals/EnrollTokenModal.test.ts, apps/web/src/modals/WebhookTokenModal.test.ts, apps/web/tests/e2e/crud.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @3b8c4fb44 2026-12-14T23:14:05+01:00
Review: approve (.ah-out/review/kern-web-6/T6.verdict.json)
Änderung: Der Hintergrund schließt nur, wenn Drücken und Loslassen auf ihm liegen; ein Prop `guarded` lässt Hintergrund-Klick und Escape erst nach Rückfrage schließen; die Dialoge mit Einmal-Geheimnis setzen ihn, solange das Geheimnis angezeigt wird.
Beweis: Audit 2026-12-09 WEB-07, main@970875b74 Modal.svelte:100-102,155 · Dedup-Key: bug:web:modal.svelte:audit-2026-12-09-web-07
Test: Drücken im Dialog, Loslassen draußen schließt nicht; geschützt: Escape fragt, Abbrechen lässt offen (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/components/ui/primitives.test.ts src/modals/ApiKeyModal.test.ts src/modals/EnrollTokenModal.test.ts src/modals/WebhookTokenModal.test.ts src/modals/KeyRevealModal.test.ts src/lib/i18n/i18n.test.ts
Doku: → T9

### T7 — R-2091: Test-Versand wartet länger als der Server  [x]
Komponente: web · Dateien: apps/web/src/lib/api/notify.ts, apps/web/src/lib/api/notify.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @c55f245b4 2026-12-14T23:18:37+01:00
Review: approve (.ah-out/review/kern-web-6/T7.verdict.json)
Änderung: `testChannel` und `testTemplate` übergeben `timeoutMs` über der Frist des Servers (30 s): 45 s. Neue Testdatei `notify.test.ts` mit SPDX-Header.
Beweis: Audit 2026-12-09 WEB-08, main@970875b74 notify.ts:26-28,46-48, client.ts:27 · Dedup-Key: bug:web:notify.ts:audit-2026-12-09-web-08
Test: beide Aufrufe tragen das längere Zeitlimit (erst rot).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/api/notify.test.ts
Doku: keine (Zeitlimit)

### T8 — R-2093, R-2094: schmale Ansicht und Kontrast  [x]
Komponente: web · Dateien: apps/web/src/lib/components/layout/Sidebar.svelte, apps/web/src/styles/global.css, apps/web/src/styles/tokens.test.ts, apps/web/src/lib/components/layout/Sidebar.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @ecd4dcea9 2026-12-14T23:30:36+01:00
Review: approve (.ah-out/review/kern-web-6/T8.verdict.json)
Änderung: Unter 768 px klappt die Seitenleiste auf Symbolbreite ein, Tabellen scrollen in ihrem Container; `--text-subtle` und helles `--warning` erreichen 4,5:1 auf ihren Flächen.
Beweis: Audit 2026-12-09 WEB-10, WEB-11, main@970875b74 Sidebar.svelte:110-121,268-272, global.css:27,138,154,285-289,344-355 · Dedup-Key: bug:web:sidebar.svelte:audit-2026-12-09-web-10, bug:web:global.css:audit-2026-12-09-web-11
Test: Kontrastverhältnis aus den Tokens ≥ 4,5:1 (erst rot); Regel für die schmale Seitenleiste und den Tabellen-Container im Stylesheet.
Verify: bash scripts/dev/verify.sh web --strict -- src/styles/tokens.test.ts src/lib/components/layout/Sidebar.test.ts
Doku: keine (Darstellung)

### T9 — Doku DE+EN  [x]
Komponente: web · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, changelog.d/kern-web-6.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @06f6c6230 2026-12-14T23:32:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Bedienhinweise zu Fehlermeldungen und geschützten Dialogen, falls die Seiten sie beschreiben; Changelog-Fragment (umlautfrei) für alle Zeilen.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/utils/userForm.test.ts
Doku: docs/admin/benutzer.html, docs/en/admin/users.html, changelog.d/kern-web-6.md
Task-Review: am Ende

### T10 — Entwickler-Doku der UI-Bausteine (Branch-Prüfung)  [x]
Komponente: web · Dateien: docs/developer/webui.html, docs/en/developer/webui.html
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @d4e917563 2026-12-14T23:47:10+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Absatz zu `src/lib/components/ui/` nennt `LoadState` (nur Web) und die Abweichungen von `Modal` (Schutz-Rückfrage, Backdrop) und `Toast` (zwei Live-Regionen) vom Desktop.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/components/ui/primitives.test.ts
Doku: docs/developer/webui.html, docs/en/developer/webui.html
Task-Review: am Ende

### T11 — Mock in copyButtons.test.ts nach Modal-Import (PR-CI #816)  [x]
Komponente: web · Dateien: apps/web/src/modals/copyButtons.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @ead5f66f5 2026-12-14T23:55:32+01:00
Review: approve (.ah-out/review/kern-web-6/T11.verdict.json)
Änderung: `Modal` importiert seit T5 `ConfirmDialog` und damit `stores/auth` → `stores/users`, das beim Laden `api.list` liest; der Mock von `$lib/api/users` bekommt `list`, wie in `UserModal.test.ts`.
Beweis: PR-CI #816, Job Web-Frontend: No "list" export is defined on the "$lib/api/users" mock (src/lib/stores/users.ts:9).
Verify: bash scripts/dev/verify.sh web --strict -- src/modals/copyButtons.test.ts src/modals/EnrollTokenModal.test.ts
Doku: keine (Test)

## Entscheidungen
- T2: Die gemeinsame Komponente `LoadState` (Laden oder Fehler mit „Erneut versuchen“) entsteht schon in T2, der FRP-Status-Dialog nutzt sie als erster; T3 und T4 binden sie nur ein. Ein gescheitertes Aktualisieren verwirft die alte Tabelle, statt sie als aktuell stehen zu lassen.
- T4: Der alte Certificates-Test „reports a failed load and shows no table“ erwartete den Fehler-Toast; er prüft jetzt dieselbe Lage am neuen Verhalten (Meldung im Panel, Erneut versuchen, keine Tabelle). Frp blendet den Konfig-Knopf aus, solange die Konfiguration lädt oder nicht geladen werden konnte.
- T5: `pages.load.test.ts` erwartete noch den Fehler-Toast beim Laden von Users, ApiKeys, Hooks und Audit; seit T3/T4 zeigen diese Seiten den Ladefehler als `LoadState` (Alert mit Grund und Retry) statt Toast plus Leerzustand. Der Test prüft jetzt Alert mit Grund, Titel und das Fehlen des Leerzustands; er stand in keinem Verify von T3/T4 und fiel erst im vollen vitest-Lauf auf, daher hier nachgezogen und ins Verify von T5 genommen.
- T5: Der Toast-Text trägt jetzt die Art („Erfolg: …“, „Fehler: …“); die Playwright-Erwartungen in `tests/e2e/crud.spec.ts` und `tests/live/smoke.live.spec.ts` prüfen den vollen Text und damit die Ansage im echten Browser. E2E (chromium) lokal: 27 passed; das Live-Projekt läuft erst im Sammellauf. Die Regionen haben eigene Flex-Boxen statt `display: contents`, damit ältere Engines die Rolle nicht aus dem Accessibility-Tree nehmen.
- T6: Das Einmal-Geheimnis eines neuen API-Keys zeigt `KeyRevealModal`, nicht `ApiKeyModal`; geschützt sind daher `KeyRevealModal` (immer), `EnrollTokenModal` (sobald das Token steht), `WebhookTokenModal` (solange ein Token da ist) und `ApiKeyModal` als ausgefülltes Formular (Name nicht leer). Die Rückfrage nutzt den gemeinsamen `confirmDialog`; Schließen-Knopf und Footer bleiben ausdrücklich und schließen sofort.
- T6: Der Bestätigungs-Knopf der Rückfrage heißt „Trotzdem schließen“, nicht „Schließen“: das X der Rückfrage trägt schon diesen Namen und bricht nur ab. `tests/e2e/crud.spec.ts` schloss den Webhook-Token mit Escape und bestätigt jetzt die Rückfrage; E2E chromium lokal 27 passed.
