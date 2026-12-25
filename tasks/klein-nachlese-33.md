<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-33 — Nachlese kern-web-6 und kern-server-22 (R-2509, R-2559) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-33 · Review: pro Task
Spec: docs/features/klein-nachlese-33.md (Roadmap R-2509, R-2559)
Heavy: none — Kommentare, ein Dialogsatz und Layout-Markup im Web ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Web: Kommentare nennen die Ausnahme /api/auth/password (R-2559)  [x]
Komponente: web · Dateien: apps/web/src/lib/api/client.ts, apps/web/src/lib/api/auth.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- client) @67e7ffa23 2026-12-23T15:36:09+01:00
Review: approve (.ah-out/review/klein-nachlese-33/T1.verdict.json)
Änderung: Der Satz „A request to an /auth/ path never calls tryRefresh“ (`client.ts:94`) und der Kommentar in `logout` (`auth.ts:34`, „No deadlock …“) nennen die Ausnahme: `/api/auth/password` erneuert bei 401 (`refreshesOn401`, R-2112); die Sperre gilt für alle übrigen /auth/-Pfade. Nur Kommentare.
Beweis: reviewer kern-server-22 T2 (R-2559) · apps/web/src/lib/api/client.ts:94, apps/web/src/lib/api/auth.ts:34 · Dedup-Key: ref:web:client.ts:ks22-t2-refresh-comment
Verify: bash scripts/dev/verify.sh web --strict -- client
Doku: keine (Kommentare)

### T2 — Web: Schließen-Dialog nennt keinen „Schlüssel“ mehr, wo ein Token steht (R-2509)  [x]
Komponente: web · Dateien: apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/modals/EnrollTokenModal.test.ts, apps/web/src/modals/KeyRevealModal.test.ts, apps/web/src/modals/WebhookTokenModal.test.ts, apps/web/tests/e2e/crud.spec.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- modals) @4e173545a 2026-12-23T15:40:28+01:00
Review: approve (.ah-out/review/klein-nachlese-33/T2.verdict.json)
Änderung: `modal.guard.secret` heißt DE „Dialog schließen? Der Wert wird danach nicht mehr angezeigt.“, EN „Close the dialog? The value will not be shown again.“ (gilt für Schlüssel, Registrierungs- und Webhook-Token); die drei Modal-Tests erwarten den neuen Satz.
Beweis: reviewer kern-web-6 branch-review (R-2509) · apps/web/src/lib/i18n/dictionaries.ts:66 und :496 · Dedup-Key: REF:web:klein-nachlese-33:guard-secret-wording
Verify: bash scripts/dev/verify.sh web --strict -- modals
Doku: keine (Dialogtext)

### T3 — Web: Tabellen scrollen in einem Wrapper statt per display:block (R-2509)  [x]
Komponente: web · Dateien: apps/web/src/styles/global.css, apps/web/src/styles/tokens.test.ts, apps/web/src/pages/Users.svelte, apps/web/src/pages/ApiKeys.svelte, apps/web/src/pages/Audit.svelte, apps/web/src/pages/Hooks.svelte, apps/web/src/pages/Certificates.svelte, apps/web/src/modals/FrpStatusModal.svelte
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @f3d6ad77a 2026-12-23T15:47:22+01:00
Review: approve (.ah-out/review/klein-nachlese-33/T3.verdict.json)
Änderung: Unter 768 px bekommt nicht mehr `.data-table` `display: block; overflow-x: auto`, sondern ein Wrapper `.table-scroll` (`overflow-x: auto`) um jede der sieben `<table class="data-table">`; die Tabellensemantik bleibt. `tokens.test.ts` prüft die neue Regel statt der alten (der Test bleibt, seine Erwartung folgt dem gewollten Layout). Sechs Dateien plus Test, weil der Wrapper in jeder Tabellenstelle stehen muss.
Beweis: reviewer kern-web-6 branch-review (R-2509) · apps/web/src/styles/global.css:350 · Dedup-Key: REF:web:klein-nachlese-33:table-scroll-wrapper
Verify: bash scripts/dev/verify.sh web --strict
Doku: keine (Layout-Markup)

### T4 — Doku: Changelog-Fragment (R-2509)  [x]
Komponente: scripts · Dateien: changelog.d/klein-nachlese-33.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @93f149194 2026-12-23T15:49:57+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Das Fragment (ASCII, ohne Umlaute) nennt den neuen Satz im Schliessen-Dialog der Schluessel- und Token-Fenster.
Beweis: Spec docs/features/klein-nachlese-33.md · Dedup-Key: REF:docs:klein-nachlese-33:changelog
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/klein-nachlese-33.md
Task-Review: am Ende

## Entscheidungen
- Session 2026-12-23: „Wert“ als neutraler Wortlaut für `modal.guard.secret` (Empfehlung der Spec; Wortlaut-Nit der Zeile R-2509, die Kevin im Dauerauftrag angenommen hat).
- R-2509, Teil „Desktop-UI übernimmt --text-subtle/--warning“: abgespalten als eigene Roadmap-Zeile (sichtbare Farbänderung, Kevins Bereich).
- Aus dem Zug genommen (nach `tasks/klein-nachlese-34.md`): R-2074, R-2190, R-2437, R-2550, R-2555, R-2560, R-2565; Gründe in den Zeilen-Notizen.
