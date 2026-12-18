<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-4 — Desktop-UI: Schreiber auf Settings und lokale Verbindungen serialisieren — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-4 · Review: am Ende
Spec: docs/features/kern-desktopui-4.md (Roadmap R-2058)
Heavy: none — nur apps/desktop/ui (vitest, jsdom), kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2058 — Settings: ein Schreiber nach dem anderen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/session.ts, apps/desktop/ui/src/lib/stores/session.test.ts, apps/desktop/ui/src/lib/stores/settings.ts, apps/desktop/ui/src/lib/stores/settings.test.ts, apps/desktop/ui/src/lib/stores/terminalPrefs.ts, apps/desktop/ui/src/lib/stores/terminalPrefs.test.ts, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, changelog.d/kern-desktopui-4.md, apps/desktop/ui/src/components/SettingsModal.save.test.ts, apps/desktop/ui/src/components/SettingsModal.nav.test.ts, apps/desktop/ui/src/components/SettingsModal.workspace.test.ts, apps/desktop/ui/src/components/terminal/SshTerminal.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/session.test.ts src/lib/stores/settings.test.ts src/lib/stores/terminalPrefs.test.ts src/components/SettingsModal.save.test.ts src/components/SettingsModal.nav.test.ts src/components/SettingsModal.workspace.test.ts src/components/terminal/SshTerminal.test.ts) @c47df0434 2026-12-15T14:50:29+01:00
Review: am Ende (Branch-Review)
Beweis: Projekt-Audit 2026-12-09 UIL-03 · session.ts:151-185 · Dedup-Key: bug:desktop-ui:session.ts:audit-2026-12-09-uil-03
Änderung: `session.ts` bekommt eine Schreibkette `updateSettings(change)`, die `change` erst auf den Stand nach dem vorigen Schreibvorgang anwendet; alle Setter, Login, `saveSettings` (Dialog übergibt seine Felder) und `saveTerminalPrefs` gehen über sie. Roter Test zuerst: zwei überlappende Setter (Favoriten, offene Sitzungen) mit verzögertem `bridge.saveSettings`, beide Felder bleiben.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/session.test.ts src/lib/stores/settings.test.ts src/lib/stores/terminalPrefs.test.ts src/components/SettingsModal.save.test.ts src/components/SettingsModal.nav.test.ts src/components/SettingsModal.workspace.test.ts src/components/terminal/SshTerminal.test.ts
Doku: changelog.d/kern-desktopui-4.md

### T2 — R-2058 — Lokale Verbindungen: ein Schreiber nach dem anderen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connections.ts, apps/desktop/ui/src/lib/stores/connections.test.ts, changelog.d/kern-desktopui-4.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/connections.test.ts) @80de41067 2026-12-15T14:59:10+01:00
Review: am Ende (Branch-Review)
Beweis: Projekt-Audit 2026-12-09 UIL-03 · connections.ts:168-277 · Dedup-Key: bug:desktop-ui:session.ts:audit-2026-12-09-uil-03
Änderung: Im lokalen Modus rechnen `upsert`, `upsertMany`, `remove`, `removeMany` die neue Liste in einer Schreibkette aus dem Stand nach dem vorigen `saveConnections`. Roter Test zuerst: zwei überlappende `upsert` mit verzögertem `bridge.saveConnections`, beide Verbindungen bleiben.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/connections.test.ts
Doku: changelog.d/kern-desktopui-4.md
Abhängt von: T1

### T3 — R-2058 — Test: alle Settings-Schreiber teilen eine Kette über die Modulgrenzen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/session.test.ts, apps/desktop/ui/src/lib/stores/settings.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/session.test.ts src/lib/stores/settings.test.ts) @2e66dd1af 2026-12-15T15:15:00+01:00
Review: am Ende (Branch-Review)
Änderung: Fund der Abschlussprüfung (wichtig): kein Test sah, dass `saveTerminalPrefs` und `saveSettings` über die Kette von `session.ts` schreiben. session.test.ts lässt das echte `saveTerminalPrefs` mit `setFavoriteConnections` überlappen; settings.test.ts prüft, dass `bridge.saveSettings` innerhalb von `queueSettingsWrite` läuft.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/session.test.ts src/lib/stores/settings.test.ts
Doku: keine (nur Tests)

## Entscheidungen
- R-2059 und R-2354 fahren nicht mit (Frage an Kevin zu R-2059 offen; der UIL-03-Test aus R-2354 entsteht in T1/T2): nächster Zug tasks/kern-desktopui-5.md.
