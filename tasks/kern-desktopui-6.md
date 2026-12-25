<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-6 — Desktop-UI: Passwort merken nur für gespeicherte Verbindungen, Nachlese — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-6 · Review: am Ende
Spec: docs/features/kern-desktopui-6.md (Roadmap R-2540, R-2477, R-2495)
Heavy: none — nur apps/desktop/ui (vitest, jsdom), kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2540, R-2477 — Passwort merken nur für eine Verbindung aus der Liste  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connectFlow.ts, apps/desktop/ui/src/lib/stores/connectFlow.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktopui-6.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/connectFlow.test.ts) @be7516a01 2026-12-25T15:54:30+01:00
Review: am Ende (Branch-Review)
Beweis: rememberAllowed gibt außerhalb des Server-Modus immer true zurück (connectFlow.ts, main@49ce2d084); `npx vitest run src/lib/stores/connectFlow.test.ts --sequence.shuffle --sequence.seed=1` ist rot (1 failed, 62 passed) · Dedup-Key: BUG:desktop-ui:connectFlow.ts:rememberAllowed
Änderung: `rememberAllowed` prüft in jedem Modus, ob die Liste die Verbindung führt; roter Test zuerst (lokal und Sync, Entwurf und gespeicherte Verbindung). `beforeEach` setzt `getMappings` zurück, so hält die Datei jede Testreihenfolge aus.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/connectFlow.test.ts
Doku: docs/developer/desktop.html · docs/en/developer/desktop.html · changelog.d/kern-desktopui-6.md

### T2 — R-2495 — Statusleiste im abgelösten RDP-Fenster, Obergrenze fürs Rad, schärferer Center-Test  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/terminal/DetachedRdp.svelte, apps/desktop/ui/src/components/terminal/DetachedRdp.test.ts, apps/desktop/ui/src/lib/rdp/input.ts, apps/desktop/ui/src/lib/rdp/input.test.ts, apps/desktop/ui/src/lib/stores/notifications.test.ts, changelog.d/kern-desktopui-6.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/terminal/DetachedRdp.test.ts src/lib/rdp/input.test.ts src/lib/stores/notifications.test.ts) @d2f6acca4 2026-12-25T15:59:14+01:00
Review: am Ende (Branch-Review)
Änderung: `DetachedRdp.svelte` zeigt `StatusBar` wie `DetachedTerminal.svelte`; `wheelChunks` liefert höchstens 32 Stücke; der Test zur abgelaufenen Sitzung füllt das Center vorher und erwartet es danach leer.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/terminal/DetachedRdp.test.ts src/lib/rdp/input.test.ts src/lib/stores/notifications.test.ts
Doku: changelog.d/kern-desktopui-6.md (die Seite nennt „in jedem Fenster“ schon)

## Entscheidungen
- `wheelChunks` bekommt nur die Obergrenze, keinen `isFinite`-Wächter: `WheelEvent.deltaY` ist laut WebIDL ein endlicher `double`, und mit der Grenze endet die Schleife für jeden Wert.
