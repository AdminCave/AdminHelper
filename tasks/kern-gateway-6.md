<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-gateway-6 — Der Stack-Test belegt, dass das Gateway neues TLS-Material selbst lädt — Task-Ledger
Status: erledigt · Branch: feature/kern-gateway-6 · Review: am Ende
Spec: docs/features/kern-gateway-6.md (Roadmap R-2374)
Heavy: none — der geänderte Stack-Test läuft als Pflicht-Check auf dem PR; Gegenprobe auf einer VM der Lane
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Rotation ohne Neustart des Gateways  [x]
Komponente: scripts · Dateien: scripts/tests/integration_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- lib_e2e_stack_test) @f558c93f2 2026-12-29T12:52:47+01:00
Review: am Ende (Branch-Review)
Änderung: Der Test wartet auf das Leaf des neuen Zwischenzertifikats und belegt, dass der Container nicht neu gestartet wurde.
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Beweis: scripts/tests/integration_stack_test.sh:1657 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:scripts-tests:integration_stack_test.sh:testaudit-2026-12-09-tsh-13
Doku: keine — nur Test

## Entscheidungen
- Kevin 2026-12-29: angenommen, Stack-Lauf auf einer VM im Pool adminhelper-ci erlaubt.
