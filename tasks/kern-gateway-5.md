<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-gateway-5 — Zugriffslog, Namensauflösung, Zertifikatswechsel — Task-Ledger
Status: erledigt · Branch: feature/kern-gateway-5 · Review: pro Task
Spec: docs/features/kern-gateway-5.md (Roadmap R-2577, R-2578, R-2596)
Heavy: linux-full — Gateway, docker-compose.yml
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Zugriffslog: verworfene Anfragezeilen nur mit ihrer Methode (R-2578)  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, docs/developer/index.html, docs/en/developer/index.html, changelog.d/kern-gateway-5.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_gateway_container.py -k log) @a99679b0f 2026-12-25T18:22:07+01:00
Review: approve (.ah-out/review/kern-gateway-5/T1.verdict.json)
Änderung: Ist `$uri` leer, hat nginx die Zeile verworfen; das Log zeigt dann `<Methode> ***`. Die Doku nennt neben dem Webhook-Token auch den API-Key in der Query.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py -k log
Doku: docs/developer/index.html DE+EN · changelog.d/kern-gateway-5.md

### T2 — Test: Prüfsumme der Zertifikate vor dem Start von nginx; Maske für den Trigger-Pfad (R-2596, R-2578)  [x]
Komponente: server · Dateien: apps/server/tests/test_gateway_entrypoint.py, apps/server/tests/test_gateway_container.py, apps/gateway/nginx.conf
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_gateway_entrypoint.py tests/test_gateway_container.py::test_of_a_request_line_nginx_refuses_the_access_log_keeps_only_the_method) @8b3089a7a 2026-12-25T18:33:21+01:00
Review: approve (.ah-out/review/kern-gateway-5/T2.verdict.json)
Änderung: Der Test fährt den Entrypoint mit gestellten Programmen und erneuert die Zertifikate, sobald nginx startet; die Schleife muss neu laden. Neue Testdatei mit SPDX-Header. Dazu nimmt das Muster des Trigger-Pfads mehrere Leerzeichen vor dem Ziel wie seit T1 das der Query.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_entrypoint.py tests/test_gateway_container.py::test_of_a_request_line_nginx_refuses_the_access_log_keeps_only_the_method
Doku: keine (nur Test)

### T3 — db-init und pg-backup: interne Namen nur in Dockers DNS (R-2577)  [x]
Komponente: server · Dateien: docker-compose.yml, apps/server/tests/test_compose_hardening.py, changelog.d/kern-gateway-5.md, apps/server/tests/test_gateway_entrypoint.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_compose_hardening.py tests/test_gateway_entrypoint.py) @6425e42ab 2026-12-25T19:57:42+01:00
Review: approve (.ah-out/review/kern-gateway-5/T3.verdict.json)
Änderung: `dns_opt: ["ndots:1"]` und `dns_search: "."` an beiden Diensten; der Test nennt die Dienste.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_compose_hardening.py tests/test_gateway_entrypoint.py
Doku: changelog.d/kern-gateway-5.md

### T4 — server, scheduler und monitoring ebenso (R-2577)  [~] (Kevin 2026-12-25: nein, kurze Namen externer Ziele bleiben nutzbar)
Komponente: server · Dateien: docker-compose.yml, apps/server/tests/test_compose_hardening.py, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-gateway-5.md
Änderung: Beide Optionen an den drei Diensten; die Doku nennt, dass externe Ziele einen vollen Namen brauchen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_compose_hardening.py
Doku: docs/admin/betrieb.html DE+EN · changelog.d/kern-gateway-5.md
Abhängt von: T3

## Entscheidungen
- Kevin 2026-12-25: alle drei Zeilen angenommen.
- Der Branch baut auf dem fertig geprüften Branch von PR #868 auf (`docker-compose.yml`); der PR dieses Zugs öffnet erst nach dessen Merge.
