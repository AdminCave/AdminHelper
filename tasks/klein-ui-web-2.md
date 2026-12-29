# Web: unuebersetzte Meldungen und Feldnamen — Task-Ledger
Status: erledigt · Branch: feature/klein-ui-web-2 · Review: am Ende
Spec: docs/features/klein-ui-web-2.md (Roadmap R-0720)
Heavy: none — kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Texte ueber die Woerterbuecher, dritte Sprachen auf Englisch  [x]
Komponente: web · Dateien: apps/web/src/lib/api/client.ts, apps/web/src/lib/api/client.test.ts, apps/web/src/lib/i18n/index.ts, apps/web/src/lib/i18n/dictionaries.ts, apps/web/src/lib/i18n/i18n.test.ts, apps/web/src/modals/FrpStatusModal.svelte, apps/web/src/modals/FrpStatusModal.test.ts, changelog.d/klein-ui-web-2.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @9a63ab2f3 2026-12-29T15:06:52+01:00
Review: am Ende (Branch-Review)
Änderung: „Session expired“, „Invalid response body“, „Traffic In/Out“ und „Online/Offline“ kommen aus den Woerterbuechern (DE+EN); ohne gespeicherte Wahl gilt Deutsch nur fuer einen deutschen Browser (R-0720).
Verify: bash scripts/dev/verify.sh web --strict
Doku: changelog.d/klein-ui-web-2.md

### T2 — 422 nennt das Feld  [x]
Komponente: web · Dateien: apps/web/src/lib/api/client.ts, apps/web/src/lib/api/client.test.ts, changelog.d/klein-ui-web-2.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @a86cdf61b 2026-12-29T15:17:11+01:00
Review: am Ende (Branch-Review)
Änderung: `errorDetail` stellt jeder `msg` den Feldnamen aus `loc` voran (ohne das erste Segment `body`/`query`/`path`), ohne Feld bleibt die `msg` allein (R-0720).
Verify: bash scripts/dev/verify.sh web --strict
Doku: changelog.d/klein-ui-web-2.md

### T3 — Web-UI-Doku und Test-Nits (Abschlussprüfung)  [x]
Komponente: web · Dateien: docs/developer/webui.html, docs/en/developer/webui.html, changelog.d/klein-ui-web-2.md, apps/web/src/lib/utils/storage.test.ts, apps/web/src/lib/api/client.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @2b2e7bcf2 2026-12-29T15:30:42+01:00
Review: am Ende (Branch-Review)
Änderung: Die Doku des API-Wrappers nennt Feldnamen bei 422, die uebersetzten Meldungen und die Sprachwahl; der Storage-Test erwartet die neue Regel, ein Test prueft eine Meldung auf Deutsch (R-0720).
Verify: bash scripts/dev/verify.sh web --strict
Doku: docs/developer/webui.html, docs/en/developer/webui.html
