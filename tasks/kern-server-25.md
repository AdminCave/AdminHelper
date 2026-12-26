<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-25 — Anlegen eines Benutzers und ein gleichzeitig gelöschter Server — Task-Ledger
Status: erledigt · Branch: feature/kern-server-25 · Review: am Ende
Spec: docs/features/kern-server-25.md (Roadmap R-2618)
Heavy: linux-full — Server-API, Anlegen von Benutzern
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Nur ein vergebener Name meldet einen vergebenen Namen (R-2618)  [x]
Komponente: server · Dateien: apps/server/app/modules/users/service.py, apps/server/app/modules/users/router.py, apps/server/tests/test_users_service.py, apps/server/tests/test_users_last_admin.py, changelog.d/kern-server-25.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_users_service.py tests/test_users_last_admin.py tests/test_bootstrap.py tests/test_cli.py tests/test_openapi_snapshot.py) @0f1adc91e 2026-12-26T07:25:01+01:00
Review: am Ende (Branch-Review)
Änderung: `create_user` unterscheidet nach dem Namen der verletzten Regel; die Route liest die zugeordneten Server mit `FOR KEY SHARE`.
Beweis: ein Server, den eine zweite Sitzung während des Anlegens löscht, ergibt heute `409` „Benutzername bereits vergeben“
Dedup-Key: bug:server:users:create-integrity-error-text
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_users_service.py tests/test_users_last_admin.py tests/test_bootstrap.py tests/test_cli.py tests/test_openapi_snapshot.py
Doku: changelog.d/kern-server-25.md

## Entscheidungen
