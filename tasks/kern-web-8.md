# kern-web-8 — Task-Ledger
Status: erledigt · Branch: feature/kern-web-8 · Review: pro Task
Spec: docs/features/kern-web-8.md (Roadmap R-2092, R-2219)
Heavy: linux-full — Server-API (Audit, /me, Bootstrap-Oberfläche) und Gateway (gzip_types)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Cache-Control für die Oberfläche, gzip für text/javascript  [x]
Komponente: server · Dateien: apps/server/app/main.py, apps/gateway/nginx.conf, apps/server/tests/test_static_delivery.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_static_delivery.py) @82cc74e0b 2026-12-18T18:17:21+01:00
Review: approve (.ah-out/review/kern-web-8/T1.verdict.json)
Änderung: R-2092. `index.html` und SPA-Fallback mit `Cache-Control: no-cache`, `/assets` mit `public, max-age=31536000, immutable`; `gzip_types` um `text/javascript`. Test: Header je Pfad (temporäres Frontend-Verzeichnis), gzip_types am Text der nginx.conf. Neue Testdatei mit SPDX-Header.
Beweis: Projekt-Audit 2026-12-09 WEB-09, main@970875b74 apps/server/app/main.py:368,391,397, apps/gateway/nginx.conf:23 · Dedup-Key: bug:web:main.py:audit-2026-12-09-web-09
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_static_delivery.py
Doku: → T5

### T2 — Audit-Zeitraum und Version an /me  [x]
Komponente: server · Dateien: apps/server/app/modules/audit/router.py, apps/server/app/modules/users/schemas.py, apps/server/app/modules/users/auth_router.py, apps/server/tests/test_audit_api.py, apps/server/tests/test_auth_me.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_audit_api.py tests/test_auth_me.py tests/test_openapi_snapshot.py tests/test_web_idle_timeout.py) @95f682517 2026-12-18T18:21:18+01:00
Review: approve (.ah-out/review/kern-web-8/T2.verdict.json)
Änderung: R-2219. `GET /api/audit` mit `since`/`until` (aware datetime; ohne Zone = UTC; `>= since`, `< until`); `UserMe.version` = `config.APP_VERSION`. Tests für beide, Snapshot nachgezogen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit_api.py tests/test_auth_me.py tests/test_openapi_snapshot.py tests/test_web_idle_timeout.py
Doku: → T5

### T3 — Audit-Seite blättert und filtert nach Zeitraum; Version in der Sidebar  [x]
Komponente: web · Dateien: apps/web/src/lib/api/types.ts, apps/web/src/lib/api/audit.ts, apps/web/src/pages/Audit.svelte, apps/web/src/lib/components/layout/Sidebar.svelte, apps/web/src/pages/Audit.test.ts, apps/web/src/lib/components/layout/Sidebar.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/pages/Audit.test.ts src/lib/components/layout/Sidebar.test.ts src/lib/i18n) @205b9a0ff 2026-12-18T18:29:33+01:00
Review: approve (.ah-out/review/kern-web-8/T3.verdict.json)
Änderung: R-2219. `AuditQuery.since/until`, `User.version`; Audit mit Datumsfeldern von/bis und Zurück/Weiter über `offset` (Weiter bei voller Seite); Sidebar zeigt die Version aus `/me`. Tests der Seite und der Sidebar.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Audit.test.ts src/lib/components/layout/Sidebar.test.ts src/lib/i18n
Doku: → T5
Abhängt von: T2

### T4 — Ersteinrichtung auf der Anmeldeseite  [x]
Komponente: web · Dateien: apps/web/src/lib/api/auth.ts, apps/web/src/pages/Login.svelte, apps/web/src/pages/Login.test.ts, apps/web/src/lib/stores/auth.ts, apps/web/src/lib/i18n/dictionaries.ts, apps/web/tests/e2e/mocks.ts, apps/web/tests/e2e/login.spec.ts-snapshots/login-chromium-linux.png, apps/web/tests/e2e/smoke.spec.ts-snapshots/audit-chromium-linux.png
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/pages/Login.test.ts src/lib/stores src/lib/i18n src/lib/api) @4b61544c6 2026-12-18T18:39:27+01:00
Review: approve (.ah-out/review/kern-web-8/T4.verdict.json)
Änderung: R-2219. Link „Ersteinrichtung“ öffnet ein Formular (Token, Benutzername, Passwort, Wiederholung) → `POST /api/auth/bootstrap`, danach angemeldet wie nach dem Login; 409 → „bereits eingerichtet“, 401 → „Token ungültig“; der Token bleibt nur im Formularzustand. Tests.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Login.test.ts src/lib/stores src/lib/i18n src/lib/api
Doku: → T5

### T5 — Doku DE+EN und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-web-8.md, docs/developer/server.html, docs/en/developer/server.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @600f98ca4 2026-12-18T18:45:02+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Ersteinrichtung über das Formular (curl bleibt als Alternative), `since`/`until` und `version` in der API-Referenz, Cache-Header in der Betriebs-/Installationsdoku, wo die Auslieferung steht; Changelog umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien dieser Task
Task-Review: am Ende

### T6 — Branch-Review: Test für since/until im Client, Audit-Doku im Betrieb  [x]
Komponente: web · Dateien: apps/web/src/lib/api/audit.test.ts, apps/web/src/lib/api/auth.ts, docs/admin/betrieb.html, docs/en/admin/operations.html
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/api/audit.test.ts) @80dc6f893 2026-12-18T18:59:16+01:00
Review: approve (.ah-out/review/kern-web-8/T6.verdict.json)
Änderung: audit.test.ts prüft `since=`/`until=` in der URL (die Gegenprobe des Branch-Prüfers blieb grün); der Abschnitt Audit-Log in Betrieb DE+EN nennt Zeitraum Von/Bis, das Blättern und `since`/`until`; der Kommentar an `bootstrap()` nennt `data/.bootstrap_setup` statt eines Logs (Nit security).
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/api/audit.test.ts
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html

## Entscheidungen
- 2026-12-18: T4 nimmt aus dem Task-Review mit, was T2/T3 im E2E-Teil offen ließen: `userMe()` in tests/e2e/mocks.ts trägt `version`, die Baselines login und audit sind lokal neu erzeugt (playwright --update-snapshots, chromium; die übrigen Smoke-Bilder blieben unter der Schwelle).
- Ersteinrichtung ohne öffentlichen Statusendpunkt; Version nur angemeldet über `/me`; `apps/web/package.json` bleibt (Release-Pfad). Begründung in der Spec.
