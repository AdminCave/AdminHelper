<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-18 — Server: jeder Audit-Eintrag auch als Log-Zeile — Task-Ledger
Status: erledigt · Branch: feature/kern-server-18 · Review: am Ende
Spec: docs/features/kern-server-18.md (Roadmap R-0759)
Heavy: none — eine Log-Zeile im Audit-Writer; kein API-, Stack-, Gateway- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-27 R-0759: angenommen, Log-Zeile mit Aktion, Akteur, Ziel, Zeit, ohne Payload.
- Die Quell-IP (Teil des Akteurs) und der Status kommen mit; `detail` bleibt draußen (Spec, Trade-offs).

### T1 — R-0759: record schreibt eine Log-Zeile je Eintrag  [x]
Komponente: server · Dateien: apps/server/app/modules/audit/service.py, apps/server/tests/test_audit.py, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-server-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @ebffdfe0e 2026-11-29T12:12:15+01:00
Review: am Ende (Branch-Review)
Änderung: Vor dem Datenbank-Eintrag eine INFO-Zeile `audit {json}` auf `adminhelper.audit` (Aktion, Status, Akteur, Ziel, ohne `detail`). Tests: die Zeile mit allen Feldern, ohne Detail, auch bei scheiterndem Datenbank-Eintrag, ein Label mit Zeilenumbruch bleibt eine Zeile.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit.py
Doku: docs/admin/betrieb.html DE · docs/en/admin/operations.html EN · changelog.d/kern-server-18.md
