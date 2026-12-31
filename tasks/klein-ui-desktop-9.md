<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ui-desktop-9 — Task-Ledger
Status: erledigt · Branch: feature/klein-ui-desktop-9 · Review: am Ende
Spec: docs/features/klein-ui-desktop-9.md (Roadmap R-2190)
Heavy: linux-full — der echte IPC-Weg der Terminal-Eingabe zeigt sich nur in den Desktop-Journeys
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — terminal_write nimmt den rohen Body (R-2190)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/commands/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- commands::) @0d911aed0 2026-12-31T18:05:38+01:00
Review: am Ende (Branch-Review)
Änderung: `terminal_write` nimmt `tauri::ipc::Request` statt `id` und `data`: Id aus dem Header `terminal-id`, Bytes aus `InvokeBody::Raw` oder dem JSON-Zahlenarray des postMessage-Wegs; alles andere ist ein Validierungsfehler. `may_reach` bleibt vor dem Schreiben. Test der Zerlegung: beide Body-Formen, fehlende und kaputte Id, fremder Body.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- commands::
Doku: → T2
Abhängt von: klein-nachlese-48 gemergt (ändert commands/tests.rs)

### T2 — die UI schickt die Bytes roh (R-2190)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/bridge/invoke.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/klein-ui-desktop-9.md, apps/desktop/ui/src/lib/bridge/ipc.inventory.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @6475bac41 2026-12-31T18:59:23+01:00
Review: am Ende (Branch-Review)
Änderung: `terminalWrite` ruft `invoke('terminal_write', data, { headers: { 'terminal-id': String(id) } })`; der Aufruf-Test erwartet das (erst rot). Ein Satz zum Format in beiden Entwickler-Seiten, CHANGELOG-Fragment.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: docs/developer/desktop.html DE+EN · changelog.d/klein-ui-desktop-9.md
Abhängt von: T1
