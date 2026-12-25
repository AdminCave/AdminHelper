<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-server-24 — Fehlertexte, Log und Audit des Servers — Task-Ledger
Status: erledigt · Branch: feature/kern-server-24 · Review: pro Task
Spec: docs/features/kern-server-24.md (Roadmap R-2579, R-2581, R-2586, R-2592)
Heavy: linux-full — Server-API, apps/ca-issuer
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Webhook-Trigger antwortet mit einem allgemeinen Fehlertext (R-2581)  [x]
Komponente: server · Dateien: apps/server/app/modules/hooks/script_runner.py, apps/server/tests/test_hooks.py, docs/developer/hooks.html, docs/en/developer/hooks.html, changelog.d/kern-server-24.md, apps/server/app/modules/hooks/script_worker.py, apps/server/app/modules/hooks/router.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_hooks.py tests/test_hook_isolation.py tests/test_hooks_webhook_payload.py) @2f82d12e0 2026-12-25T17:15:18+01:00
Review: approve (.ah-out/review/kern-server-24/T1.verdict.json)
Änderung: Mit `public=True` ersetzt `run_hook_script` den Fehlertext eines gescheiterten Skripts und lässt die Zeile `Fehler: …` weg; der Text geht gekürzt als eine Zeile ins Log. Eine unlesbare Worker-Ausgabe geht ebenso nur ins Log. `/run` bleibt gleich.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_hooks.py tests/test_hook_isolation.py tests/test_hooks_webhook_payload.py
Doku: docs/developer/hooks.html DE+EN · changelog.d/kern-server-24.md

### T2 — Engines von Server und Monitoring ohne gebundene Werte im Fehlertext (R-2579)  [x]
Komponente: server · Dateien: apps/pycommon/ah_common/database.py, apps/server/tests/test_engine_errors.py, changelog.d/kern-server-24.md, apps/server/alembic/env.py, apps/monitoring/alembic/env.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_engine_errors.py tests/test_db_session_utc.py tests/test_migrations_smoke.py) @674a6ab23 2026-12-25T17:19:49+01:00
Review: approve (.ah-out/review/kern-server-24/T2.verdict.json)
Änderung: `make_engine` und die Engines der Migrationen setzen `hide_parameters=True`. Der Test lässt eine Anweisung scheitern und sucht den Wert im Fehlertext. Neue Testdatei mit SPDX-Header.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_engine_errors.py tests/test_db_session_utc.py tests/test_migrations_smoke.py
Doku: changelog.d/kern-server-24.md

### T3 — Dasselbe für den CA-Issuer (R-2579)  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/db.py, apps/ca-issuer/tests/test_db_token_store.py
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_db_token_store.py) @5e7da312b 2026-12-25T17:20:47+01:00
Review: approve (.ah-out/review/kern-server-24/T3.verdict.json)
Änderung: `make_engine` setzt `hide_parameters=True`, Test wie in T2.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_db_token_store.py
Doku: keine (Changelog-Eintrag in T2)

### T4 — Tests: Grenze des Geräte-Widerrufs, Kommentar in test_auth (R-2592)  [x]
Komponente: server · Dateien: apps/server/tests/test_device_api.py, apps/server/tests/test_auth.py, apps/server/app/modules/hooks/router.py, apps/server/tests/test_hooks.py, docs/developer/hooks.html, docs/en/developer/hooks.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_device_api.py tests/test_auth.py tests/test_hooks.py) @6c2e7128a 2026-12-25T17:26:42+01:00
Review: approve (.ah-out/review/kern-server-24/T4.verdict.json)
Änderung: Ein Test fährt den Widerruf mit den echten Werten der Grenze. Der Kommentar in `test_auth.py` beschreibt den heutigen Weg. Nachbesserung aus der Prüfung von T1: Die Log-Zeile mit dem Hook-Namen nennt den Fehlertext der Antwort.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_device_api.py tests/test_auth.py tests/test_hooks.py
Doku: docs/developer/hooks.html DE+EN

### T5 — Audit-Werte vor dem Ende der Transaktion festhalten (R-2586)  [x]
Komponente: server · Dateien: apps/server/app/modules/users/router.py, apps/server/app/modules/users/service.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/frp/config_router.py, apps/server/app/modules/servers/router.py, apps/server/app/modules/enrollment/router.py, apps/server/tests/test_audit_after_sync.py, changelog.d/kern-server-24.md, apps/server/app/modules/provisioning/router.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_audit_after_sync.py tests/test_users_update_audit.py tests/test_users.py tests/test_users_service.py tests/test_audit_wiring.py tests/test_device_api.py tests/test_frp_tunnels.py tests/test_frp_config.py tests/test_provision_token_audit.py) @e4174d322 2026-12-25T17:44:15+01:00
Review: approve (.ah-out/review/kern-server-24/T5.verdict.json)
Änderung: Die Routen, die nach `sync_policy` einen Audit-Eintrag schreiben, halten ID, Name und Details vor dem Commit fest. Der Test ändert oder löscht die Zeile während `sync_policy` und prüft den Eintrag. Neue Testdatei mit SPDX-Header.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit_after_sync.py tests/test_users_update_audit.py tests/test_users.py tests/test_users_service.py tests/test_audit_wiring.py tests/test_device_api.py tests/test_frp_tunnels.py tests/test_frp_config.py tests/test_provision_token_audit.py
Doku: changelog.d/kern-server-24.md

## Entscheidungen
- Kevin 2026-12-25: alle vier Zeilen angenommen; Webhook-Aufrufer bekommen einen allgemeinen Text, die Einzelheiten stehen im Log und im Testlauf.
- T5 baut auf PR #868 auf (`tunnel_router.py`, Rollback in `sync_policy`): dessen fertig geprüfter Branch ist hier hineingemergt, der PR dieses Zugs öffnet erst nach dem Merge von #868.
- R-2592: Die Zählung vor dem Widerruf bleibt, wie sie ist: Eine Grenze zählt vor der Arbeit. Die Punkte zu Desktop, Gateway und CI-Skript fahren in den Zügen ihrer Bereiche.
