<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktopui-9 — Der Desktop lädt nur, was die Ansicht zeigt — Task-Ledger
Status: geplant · Branch: feature/kern-desktopui-9 · Review: pro Task
Spec: docs/features/kern-desktopui-9.md (Roadmap R-2206, R-2083)
Heavy: linux-full — Server-Tabs und Ausnahme-Dialog haben Live-Specs
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Tabs laden je Server, fit je Bild einmal (R-2206)  [ ]
Komponente: server, desktop-ui · Dateien: apps/server/app/modules/connections/router.py, apps/server/tests/openapi.snapshot.json, apps/server/tests/test_connections.py, apps/desktop/ui/src/lib/api/connections.ts, apps/desktop/ui/src/lib/api/frp.ts, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.svelte, apps/desktop/ui/src/components/terminal/SshTerminal.svelte, changelog.d/kern-desktopui-9.md
Änderung: Die Route nimmt `server_id`, beide Tabs fragen nur ihren Server ab, und das Terminal passt sich höchstens einmal je Bild an.
Verify: bash scripts/dev/verify.sh server desktop-ui --strict
Beweis: apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte:41 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:connectiontable.svelte:audit-2026-12-09-uic-21
Doku: changelog.d/kern-desktopui-9.md

### T2 — Ausnahme-Dialog lädt nur die gewählte Geltung (R-2083)  [ ]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, changelog.d/kern-desktopui-9.md
Änderung: Enge Geltungen kommen mit den Objekten des Servers aus; alle Objekte lädt der Dialog erst, wenn eine weite Geltung gewählt ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte:105 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:exceptiondialog.svelte:audit-2026-12-09-uim-13
Doku: changelog.d/kern-desktopui-9.md

## Entscheidungen
- Kevin 2026-12-29: angenommen; je Server laden (server_id-Filter der API) und fit drosseln, keine Virtualisierung; nur die gewählte Geltung laden, Zählung anderer Geltungen erst nach der Auswahl.
