<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-gateway-4 — Gateway-Basis, Logs der Datenebene, Adresswechsel — Task-Ledger
Status: erledigt · Branch: feature/kern-gateway-4 · Review: pro Task
Spec: docs/features/kern-gateway-4.md (Roadmap R-2515, R-2455, R-2457, R-2454, R-1829, R-2451)
Heavy: linux-full — apps/gateway und docker-compose.yml (Stack im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — nginx 1.30.9 als Basis  [x]
Komponente: server · Dateien: apps/gateway/Dockerfile, tasks/kern-gateway-4.md, docs/features/kern-gateway-4.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_gateway_container.py) @3ba77f03e 2026-12-25T09:45:20+01:00
Review: approve (.ah-out/review/kern-gateway-4/T1.verdict.json)
Änderung: R-2515: `FROM nginx:1.30.9-alpine` mit Digest.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: → T5

### T2 — Logs der Datenebene  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/app/core/auth.py, apps/server/tests/test_gateway_container.py, tasks/kern-gateway-4.md, apps/server/tests/test_connections_authz.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_gateway_container.py tests/test_connections_authz.py) @0252cfb4c 2026-12-25T09:58:21+01:00
Review: approve (.ah-out/review/kern-gateway-4/T2.verdict.json)
Änderung: R-2455, R-2457: `error_log … crit` für die beiden App-Pfade auf :443; die Darstellung der Anfragezeile im
Access-Log gilt auch für Zeilen ohne Protokollfeld und für den Referer; Kommentar und Warntext in `_get_api_key` beschreiben den Stand.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py tests/test_connections_authz.py
Doku: → T5

### T3 — Neue Adresse eines Dienstes nach Sekunden  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, scripts/tests/integration_stack_test.sh, tasks/kern-gateway-4.md, docker-compose.yml, apps/server/tests/test_compose_hardening.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_gateway_container.py tests/test_compose_hardening.py) @0e3ae6ed2 2026-12-25T10:59:21+01:00
Review: approve (.ah-out/review/kern-gateway-4/T3.verdict.json)
Änderung: R-1829: `resolver … valid=5s`, `resolver_timeout 5s`; `dns_opt: ndots:1` am Gateway. Container-Test: der Dienst hinter dem Gateway kommt unter einer anderen Adresse
wieder. Der Stack-Test wartet nach dem Neustart des ca-issuer, bis das Gateway ihn wieder erreicht.
Beweis: R-1829, CI-Läufe 45967963931 (2026-11-27) und 51344246866 (2026-12-23), je drei `HTTP 502` nach dem Neustart;
der Container-Test ist mit `valid=30s` rot. Dauerlauf des Container-Tests: je Fall 50/50 grün
(5 Läufe zu `20 passed`). Der Stack-Test selbst lief lokal nicht, ihn fährt die PR-CI.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py tests/test_compose_hardening.py
Doku: → T5

### T4 — Reload-Basis vor dem Fork, FOWNER für postgres  [x]
Komponente: server · Dateien: apps/gateway/docker-entrypoint.sh, docker-compose.yml, apps/server/tests/test_compose_hardening.py, tasks/kern-gateway-4.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_compose_hardening.py tests/test_gateway_container.py) @042cc1453 2026-12-25T11:25:38+01:00
Review: approve (.ah-out/review/kern-gateway-4/T4.verdict.json)
Änderung: R-2451: `LOADED` entsteht vor der Subshell, also sicher vor dem Start von nginx; `postgres` bekommt `FOWNER`
für das `chmod` seines Entrypoints auf fremde Verzeichnisse.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_compose_hardening.py tests/test_gateway_container.py
Doku: → T5

### T5 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/features/kern-ca-18.md, changelog.d/kern-gateway-4.md, tasks/kern-gateway-4.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a158199b3 2026-12-25T11:31:18+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Logs auf :443 und Query-Fallback; ungültiger Eintrag in `CA_FRPS_EXTRA_SANS`; Handshake-Timeout in der Spec
von kern-ca-18 richtiggestellt (R-2451); Changelog.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-25: alle Zeilen angenommen, der Query-Fallback bleibt, Fehler-Log der App-Pfade auf `crit`.
- R-2454 ist auf `main` behoben (6cb272b4e, 50/50 grün); kein Code, die Zeile schließt mit dem Zug.
