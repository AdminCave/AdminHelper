<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-server-19 — Server: Access-Logs, Client-Adresse hinter Proxys, keyPath — Task-Ledger
Status: bereit · Branch: feature/kern-server-19 · Review: pro Task
Spec: docs/features/kern-server-19.md (Roadmap R-1990, R-1992, R-2434)
Heavy: linux-full — Server-API und Gateway-Konfiguration (Stack im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server-Access-Log ohne api_key  [x]
Komponente: server · Dateien: apps/pycommon/ah_common/logging_config.py, apps/server/tests/test_logging_config.py, tasks/kern-server-19.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @82b51e2e6 2026-12-10T12:08:46+01:00
Review: approve (.ah-out/review/kern-server-19/T1.verdict.json)
Änderung: R-1990: ein Filter am Logger `uvicorn.access` ersetzt die Query einer Zeile durch `***`, sobald sie einen
Parameter `api_key` enthält (auch prozentkodiert, mehrfach). Gilt für alle Dienste, die `configure_logging` nutzen.
Test: eine Anfrage mit `?api_key=<wert>` hinterlässt den Wert nicht im Access-Log, eine ohne bleibt unverändert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_logging_config.py
Doku: → T6

### T2 — Gateway-Access-Log ohne api_key  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, tasks/kern-server-19.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @f827a286a 2026-12-10T12:17:47+01:00
Review: approve (.ah-out/review/kern-server-19/T2.verdict.json)
Änderung: R-1990: die Map `$request_masked` ersetzt die Query der Anfragezeile durch `***`, wenn sie `api_key`
(auch `api%5Fkey`, Groß/Klein) enthält; die Maskierung der Webhook-Trigger bleibt. Test: statische Prüfung der Map
und der Container-Test des Access-Logs um einen Fall mit `?api_key=` erweitert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: → T6

### T3 — Fallback ?api_key= abschaffen  [?] (Fällt der Query-Fallback ?api_key= ganz weg (API-Vertrag)? Empfehlung: nein, bleibt, maskiert durch T1/T2, Doku nennt ihn veraltet)
Komponente: server · Dateien: apps/server/app/core/auth.py, tasks/kern-server-19.md
Änderung: R-1990: nur nach Kevins Wort. Ja → `?api_key=` wird nicht mehr ausgewertet (401), Tests und Doku
nachgezogen; Nein → `[~]`, die Warnung bleibt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_auth.py
Doku: → T6

### T4 — Client-Adresse aus X-Forwarded-For von rechts  [x]
Komponente: server · Dateien: apps/server/app/core/middleware.py, apps/server/tests/test_ip_filter.py, tasks/kern-server-19.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @2b30ce348 2026-12-10T12:24:34+01:00
Review: approve (.ah-out/review/kern-server-19/T4.verdict.json)
Änderung: R-1992: `_ip_from_proxy_headers` liest `X-Forwarded-For` von rechts und nimmt den ersten Eintrag, der nicht
in `TRUSTED_PROXIES` (Adressen, Netze, aufgelöste Namen) liegt; sind alle vertraut, den linken. Mit
`TRUST_PROXY_HEADERS` ohne Liste zählt der rechte Eintrag. Ein Eintrag hinter dem Gateway: unverändert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ip_filter.py
Doku: → T6
Test-Löschung: apps/server/tests/test_ip_filter.py::TestResolveClientIpTrustedProxies::test_first_of_multiple_forwarded_for_used — erwartet den linken Eintrag; ersetzt durch Tests der neuen Leserichtung (rechts, vertraute überspringen, alle vertraut)

### T5 — keyPath nur per Benutzer-Login, im Schema begrenzt  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/router.py, apps/server/app/modules/connections/schemas.py, apps/server/tests/test_connections_options_authz.py, tasks/kern-server-19.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @b69a3cce3 2026-12-10T12:31:39+01:00
Review: approve (.ah-out/review/kern-server-19/T5.verdict.json)
Änderung: R-2434: wie `_require_login_to_trust`: ein API-Key setzt `keyPath` beim Anlegen nicht (nicht leer → 403)
und ändert ihn beim Update nicht (anderer Wert als gespeichert → 403; gleicher Wert oder leer erlaubt).
`ConnectionCreate`/`ConnectionUpdate.keyPath` per `AfterValidator`: höchstens 4096 Zeichen, keine Steuerzeichen
(422); das OpenAPI-Schema bleibt gleich. Verschieben zählt nicht als Änderung von `keyPath`.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_options_authz.py tests/test_openapi_snapshot.py
Doku: → T6

### T6 — Doku  [x]
Komponente: scripts · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/installation.html, docs/en/admin/installation.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-server-19.md, tasks/kern-server-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @8701dc9e3 2026-12-10T12:37:46+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fallback `?api_key=` (maskiert, veraltet bzw. nach T3), Leserichtung von `X-Forwarded-For` bei
`TRUSTED_PROXIES`, `keyPath` nur per Benutzer-Login; Changelog-Fragment ohne Umlaute.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- T6: Verify auf `scripts -- doc_smoke_test` korrigiert (eine Komponente `docs` kennt verify.sh nicht), wie die anderen Doku-Tasks.
