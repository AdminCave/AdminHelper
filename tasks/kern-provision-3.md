<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-provision-3 — Task-Ledger
Status: erledigt · Branch: feature/kern-provision-3 · Review: am Ende
Spec: docs/features/kern-provision-3.md (Roadmap R-2444)
Heavy: linux-full — Server-API der Provisionierung
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-2444: angenommen, API-Antwort 409 statt 204 für eingelöste Tokens.

## Tasks

### T1 — R-2444: Widerruf nur für offene Tokens, sonst 409  [x]
Komponente: server · Dateien: apps/server/app/modules/provisioning/router.py, apps/server/tests/test_provision_token_audit.py, apps/server/tests/openapi.snapshot.json, docs/developer/server.html, docs/en/developer/server.html, changelog.d/kern-provision-3.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_provision_token_audit.py tests/test_provisioning.py tests/test_openapi_snapshot.py) @c25191ab4 2026-12-29T11:13:08+01:00
Review: am Ende (Branch-Review)
Änderung: `revoke_provision_token` löscht mit der Bedingung `used_at IS NULL`; trifft sie nichts, 409 ohne Audit-Eintrag. Tests: eingelöstes Token, Einlösung zwischen Lesen und Löschen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provision_token_audit.py tests/test_provisioning.py tests/test_openapi_snapshot.py
Doku: docs/developer/server.html DE+EN, changelog.d/kern-provision-3.md
