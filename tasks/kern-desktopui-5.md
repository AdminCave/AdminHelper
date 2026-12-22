<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-5 — Desktop-UI: „Verbinden" speichert keinen ungespeicherten Entwurf — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-5 · Review: am Ende
Spec: docs/features/kern-desktopui-5.md (Roadmap R-2059, R-2354)
Heavy: none — nur apps/desktop/ui (vitest, jsdom), kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2059, R-2354 — Verbinden schreibt keinen Entwurf  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connectFlow.ts, apps/desktop/ui/src/lib/stores/connectFlow.test.ts, changelog.d/kern-desktopui-5.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/connectFlow.test.ts) @be22e9fc4 2026-12-22T08:32:13+01:00
Review: am Ende (Branch-Review)
Beweis: Projekt-Audit 2026-12-09 UIL-04 · connectFlow.ts:220-227 (main@970875b74) · Dedup-Key: bug:desktop-ui:connectflow.ts:audit-2026-12-09-uil-04
Änderung: Im lokalen Modus schreibt `markConnectionUsed` nur für eine Verbindung aus der Liste (`upsert` mit `lastUsed`, lokale Sitzung); ein Entwurf bleibt ungeschrieben, ohne Sitzung. Roter Test zuerst (UIL-04, R-2354): Verbinden mit einer Verbindung, die nicht in der Liste steht, ruft weder `upsert` noch `startSession` auf und öffnet sie doch.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/connectFlow.test.ts
Doku: changelog.d/kern-desktopui-5.md

## Entscheidungen
- Kevin 2026-12-22: Entwurf beim Verbinden nicht speichern (R-2059).
- Ohne Speichern auch keine lokale Sitzung: die Historie hinge an einer Kennung, die es nicht gibt.
