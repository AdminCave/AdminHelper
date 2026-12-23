<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Server: Passwortwechsel durch den Benutzer — Task-Ledger
Status: erledigt · Branch: feature/kern-server-22 · Review: pro Task
Spec: docs/features/kern-server-22.md (Roadmap R-2112)
Heavy: linux-full — neue Server-API-Route; Web-Journey als Playwright-Spec (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server: Route POST /api/auth/password  [x]
Komponente: server · Dateien: apps/server/app/modules/users/auth_router.py, apps/server/app/modules/users/schemas.py, apps/server/tests/test_password_change.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_password_change.py tests/test_openapi_snapshot.py) @b6e6bde4d 2026-12-23T12:09:31+01:00
Review: approve (.ah-out/review/kern-server-22/T1.verdict.json)
Änderung: R-2112. Schema `PasswordChange` (current 1..MAX, new 8..MAX). Die Route prüft das aktuelle Passwort mit bcrypt und zählt Fehlversuche ins IP-Limit; falsch gibt 400 plus Audit `failure`. Bei Erfolg: Hash, `tokens_valid_after`, Audit `user.password_changed`, 204. Tests: Erfolg (altes Token ungültig, Login mit neuem Passwort), falsches Passwort, Limit, zu kurz, ohne Anmeldung, Nicht-Admin. Neue Testdatei mit SPDX.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_password_change.py tests/test_openapi_snapshot.py
Doku: → T5

### T2 — Web: Dialog „Passwort ändern“  [x]
Komponente: web · Dateien: apps/web/src/lib/api/auth.ts, apps/web/src/modals/PasswordModal.svelte, apps/web/src/modals/PasswordModal.test.ts, apps/web/src/lib/components/layout/Sidebar.svelte, apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/lib/components/layout/Sidebar.test.ts, apps/web/src/lib/api/client.ts, apps/web/src/lib/api/client.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/modals/PasswordModal.test.ts src/lib/components/layout/Sidebar.test.ts src/lib/api/client.test.ts src/lib/i18n) @12f9425e6 2026-12-23T12:20:45+01:00
Review: approve (.ah-out/review/kern-server-22/T2.verdict.json)
Änderung: `auth.changePassword(current, next)`. Der Dialog hat drei Felder; stimmt die Wiederholung nicht überein, geht nichts an den Server. Ein 400 erscheint als Fehlerhinweis. Nach dem Erfolg `auth.logout()` und Hinweis. In der Sidebar gibt es den Knopf am Benutzerblock. Neue Dateien mit SPDX.
Verify: bash scripts/dev/verify.sh web --strict -- src/modals/PasswordModal.test.ts src/lib/components/layout/Sidebar.test.ts src/lib/api/client.test.ts src/lib/i18n
Doku: → T5
Abhängt von: T1

### T3 — Desktop-Backend: Command change_password  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/build.rs, apps/desktop/src-tauri/capabilities/default.json
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- -- auth::tests capabilities) @2c06c3120 2026-12-23T12:37:00+01:00
Review: approve (.ah-out/review/kern-server-22/T3.verdict.json)
Änderung: `auth::change_password(session, current, new)` als POST über `authed_send`. 204 heißt Ok, 400 wird ein eigener `AppError` mit Code, alles andere der übliche Fehler. Dazu das Tauri-Command und die Registrierung in main.rs, außerdem ein Test gegen den Mock-Server in auth.rs (Pfad, Body, Bearer). Vorher origin/main hineinmergen, falls #847 (commands.rs) gemergt ist.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- -- auth::tests capabilities
Doku: → T5
Abhängt von: T1

### T4 — Desktop-UI: Abschnitt „Konto“ in den Einstellungen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/components/settings/AccountSection.svelte, apps/desktop/ui/src/components/settings/AccountSection.test.ts, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/SettingsModal.nav.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/settings/AccountSection.test.ts src/components/SettingsModal.nav.test.ts src/components/SettingsModal.save.test.ts src/lib/bridge src/lib/i18n src/styles) @a8accf49d 2026-12-23T12:47:47+01:00
Review: approve (.ah-out/review/kern-server-22/T4.verdict.json)
Änderung: Die Bridge bekommt `changePassword`. Der Abschnitt „Konto“ erscheint nur mit Server-Sitzung und hat dieselben drei Felder wie im Web. Nach dem Erfolg `logoutAndReload` mit Hinweis. Neue Dateien mit SPDX.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/settings/AccountSection.test.ts src/components/SettingsModal.nav.test.ts src/components/SettingsModal.save.test.ts src/lib/bridge src/lib/i18n src/styles
Doku: → T5
Abhängt von: T3

### T5 — Doku: Passwortwechsel DE+EN, API, Changelog  [x]
Komponente: scripts · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-server-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @8e720484b 2026-12-23T12:53:25+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Die Benutzer-Doku nennt den Weg in Web (Sidebar) und Desktop (Einstellungen → Konto) und sagt, dass danach alle Sitzungen enden. Die API-Referenz bekommt die neue Route samt 400 und 204. Changelog-Fragment unter `### Added`, umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T6 — Web-E2E: Passwortwechsel über die Seitenleiste  [x]
Komponente: web · Dateien: apps/web/tests/e2e/password.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @f3e0d4dbb 2026-12-23T13:07:59+01:00
Review: approve (.ah-out/review/kern-server-22/T6.verdict.json)
Änderung: R-2112, Fund der Abschlussprüfung. Ein Playwright-Spec (SPDX) mit zwei Fällen. Erstens: Schloss in der Seitenleiste, Dialog, POST `/api/auth/password` mit `current_password`/`new_password`, danach Abmeldung und Hinweis. Zweitens: Bei 400 erscheint der Hinweis und der Dialog bleibt offen. `verify.sh` fährt nur die Ebene quick, ohne Playwright. Den Spec fährt die Session deshalb zusätzlich mit `npx playwright test tests/e2e/password.spec.ts` und schreibt die Summary in den Commit-Body. Gegenprobe: Mit verfälschtem Feldnamen in `auth.ts` wird er rot.
Verify: bash scripts/dev/verify.sh web --strict
Doku: keine (Test)

## Entscheidungen
- T6: Für den Desktop gibt es keinen Live-Spec. Er würde das Passwort des gemeinsamen Seed-Kontos mitten im Lauf ändern, und alle Sitzungen dieses Kontos endeten. Die folgenden Live-Specs (`logout`, CRUD …) liefen dann ins Leere. Den Weg über die Leitung decken `auth::tests` ab: Ein Mock-Server prüft dort Pfad und Body (`current_password`/`new_password`), dazu kommt der 400-Fall. Den Wechsel im Server selbst prüft `test_password_change.py` gegen die echte Test-DB, die Web-Journey `password.spec.ts` (gemockte API).
- T4: Der Inventartest `ipc.inventory.test.ts` verlangt jedes Command in der Command-Tabelle von `docs/developer/desktop.html` (DE+EN); die beiden Zeilen zieht T4 selbst nach. Meldungen des Abschnitts stehen am Formular (wie Diagnose/Registrierung), kein Toast.
- T3: Ein falsches aktuelles Passwort kommt als `AppError::http` (Code `ERR_HTTP`, Status 400) an die UI, kein eigener Fehlercode: die UI unterscheidet am Status, `error.rs` und die TS-Fehlertypen bleiben unberührt. Neues Command auch in `build.rs` und `capabilities/default.json` (Test `capabilities`).
- T2: Der Web-Client erneuert bei einem 401 auf `/api/auth/password` wie bei Datenrouten; die übrigen `/auth/`-Routen bleiben ausgenommen (Reviewer-Fund T2).
- Abmelden statt neuer Tokens, 400 statt 401 (Spec, Trade-offs; Kevin 2026-12-23: Empfehlung angenommen).
- Desktop-Tasks zuletzt: `commands.rs` überlappt feature/kern-desktop-15 (#847, Merge Queue).
