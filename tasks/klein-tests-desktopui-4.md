# Desktop-UI-Test-Luecken — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-desktopui-4 · Review: am Ende
Spec: docs/features/klein-tests-desktopui-4.md (Roadmap R-0784, R-2268, R-2359)
Heavy: none — nur vitest-Dateien
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Sprache, Quelle `file` und andere Sync-URL (R-0784)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/i18n/i18n.test.ts, apps/desktop/ui/src/lib/stores/connections.reload.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/i18n/i18n.test.ts src/lib/stores/connections.reload.test.ts) @2e1b4607f 2026-12-29T13:46:42+01:00
Review: am Ende (Branch-Review)
Änderung: `resolveLanguage('fr')` unter `de-DE` gibt `de`; lokaler Fehler nach lokalem Erfolg behält die Liste, nach Server-Erfolg leert er sie; eine fehlschlagende andere Sync-URL leert die Liste.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/i18n/i18n.test.ts src/lib/stores/connections.reload.test.ts
Doku: keine (nur Tests)

### T2 — `probeTarget` mit `host:port` ohne Schema (R-2268)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connectionList.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/connectionList.test.ts) @265b1b202 2026-12-29T13:56:54+01:00
Review: am Ende (Branch-Review)
Änderung: Fall `nas.example:8080` ergibt Host `nas.example`, Port 8080.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/connectionList.test.ts
Doku: keine (nur Tests)

### T3 — Doppelklick als echte Ereignisfolge (R-2359)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/connections/ConnectionTable.test.ts, apps/desktop/ui/src/components/terminal/SessionTabs.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/connections/ConnectionTable.test.ts src/components/terminal/SessionTabs.test.ts) @8b376632c 2026-12-29T14:05:50+01:00
Review: am Ende (Branch-Review)
Änderung: click, click, dblclick auf Zeile, Stern, Bearbeiten und Reiter: die Zeile startet genau eine Verbindung, Stern und Bearbeiten starten keine, der Reiter löst genau einmal ab.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/connections/ConnectionTable.test.ts src/components/terminal/SessionTabs.test.ts
Doku: keine (nur Tests)
