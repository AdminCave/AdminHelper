<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktopui-9 — Der Desktop lädt nur, was die Ansicht zeigt — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-9 · Review: pro Task
Spec: docs/features/kern-desktopui-9.md (Roadmap R-2206, R-2083)
Heavy: linux-full — Server-Tabs und Ausnahme-Dialog haben Live-Specs
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — `GET /api/connections` nimmt `server_id` (R-2206)  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/router.py, apps/server/tests/openapi.snapshot.json, apps/server/tests/test_connections_isolation.py, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_connections_isolation.py tests/test_connections_authz.py tests/test_openapi_snapshot.py) @e5336192c 2026-12-29T13:09:44+01:00
Review: approve (.ah-out/review/kern-desktopui-9/T1.verdict.json)
Änderung: Die Route verengt die Liste und `X-Total-Count` auf den genannten Server, nach der Rechteprüfung.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_isolation.py tests/test_connections_authz.py tests/test_openapi_snapshot.py
Beweis: apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte:41 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:connectiontable.svelte:audit-2026-12-09-uic-21
Doku: docs/developer/api-reference.html (DE+EN); Changelog in T2

### T2 — Tabs laden je Server, fit je Bild einmal (R-2206)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/connections.ts, apps/desktop/ui/src/lib/api/connections.test.ts, apps/desktop/ui/src/lib/api/frp.ts, apps/desktop/ui/src/lib/api/frp.test.ts, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.test.ts, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.svelte, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.test.ts, apps/desktop/ui/src/components/terminal/SshTerminal.svelte, apps/desktop/ui/src/components/terminal/SshTerminal.test.ts, changelog.d/kern-desktopui-9.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @9ad794ea3 2026-12-29T13:30:35+01:00
Review: approve (.ah-out/review/kern-desktopui-9/T2.verdict.json)
Änderung: Beide Tabs fragen nur ihren Server ab, und das Terminal passt sich höchstens einmal je Bild an.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte:41 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:connectiontable.svelte:audit-2026-12-09-uic-21
Doku: changelog.d/kern-desktopui-9.md

### T3 — Ausnahme-Dialog lädt nur die gewählte Geltung (R-2083)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, changelog.d/kern-desktopui-9.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @a1d12a9a6 2026-12-29T13:56:57+01:00
Review: approve (.ah-out/review/kern-desktopui-9/T3.verdict.json)
Änderung: Enge Geltungen kommen mit den Objekten des Servers aus; alle Objekte lädt der Dialog erst, wenn eine weite Geltung gewählt ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte:105 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:exceptiondialog.svelte:audit-2026-12-09-uim-13
Doku: changelog.d/kern-desktopui-9.md

### T4 — Beobachter des Terminals als eigene Funktion (R-2206)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/terminal/SshTerminal.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @e4d0ec653 2026-12-29T23:56:26+01:00
Review: approve (.ah-out/review/kern-desktopui-9/T4.verdict.json)
Änderung: Reiner Umbau ohne Verhaltensänderung: `refitOnResize` trägt den ResizeObserver samt Drossel, damit `onMount` unter dem Limit von 85 Zeilen bleibt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: Merge-Queue-Lauf 52603782159, eslint max-lines-per-function an SshTerminal.svelte:284 (87 Zeilen) nach dem Merge von main
Doku: keine

## Entscheidungen
- Kevin 2026-12-29: angenommen; je Server laden (server_id-Filter der API) und fit drosseln, keine Virtualisierung; nur die gewählte Geltung laden, Zählung anderer Geltungen erst nach der Auswahl.
- Session 2026-12-29: T1 in Server und Desktop geteilt, damit das Verify gezielt bleibt.
- Session 2026-12-29: T4 nachgezogen, weil main nach der Abschlussprüfung ein Zeilenlimit je Funktion bekam.
