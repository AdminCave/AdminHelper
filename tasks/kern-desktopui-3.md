<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-3 — Desktop-UI: Eingabe, Ladezustände, Fehlerbehandlung — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-3 · Review: pro Task
Spec: docs/features/kern-desktopui-3.md (Roadmap R-1972, R-1973, R-2060, R-2061, R-2062, R-2063, R-2064)
Heavy: none — nur apps/desktop/ui (vitest, jsdom), kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1972 — Web-URL host:port wird angenommen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/lib/models/connection.test.ts, changelog.d/kern-desktopui-3.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @197b2958a 2026-12-14T17:34:41+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T1.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-01 · connection.ts:161-173 · Dedup-Key: bug:desktop-ui:connection.ts:audit-2026-12-09-uil-01
Änderung: Ohne `://` wird `https://` vorangestellt, bevor das Schema geprüft wird (wie `validate_web_url` in Rust). Roter Test zuerst: `host:8080` gilt heute als ungültig; `javascript:` bleibt abgelehnt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/connection.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T2 — R-1973 — Startseite aktualisiert den Monitoring-Stand  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/pages/Dashboard.svelte, apps/desktop/ui/src/pages/Dashboard.load.test.ts, changelog.d/kern-desktopui-3.md, apps/desktop/ui/src/pages/Dashboard.refresh.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @629a13bec 2026-12-14T17:52:53+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T2.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-02 · Dashboard.svelte:53-56 · Dedup-Key: bug:desktop-ui:dashboard.svelte:audit-2026-12-09-uil-02
Änderung: Bei sichtbarem Monitoring lädt die Startseite alle 30 s neu (nicht bei `document.hidden`, einmal beim Wiedersichtbarwerden), der Timer endet beim Verlassen. Roter Test zuerst mit Fake-Timern.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/pages/Dashboard.refresh.test.ts src/pages/Dashboard.load.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T3 — R-2060 — Infrastruktur: Lade- und Fehlerzustand  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/infra.ts, apps/desktop/ui/src/lib/stores/infra.test.ts, apps/desktop/ui/src/pages/Infrastructure.svelte, apps/desktop/ui/src/pages/Infrastructure.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, changelog.d/kern-desktopui-3.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @57c59d97e 2026-12-14T18:07:28+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T3.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-05 · Infrastructure.svelte:66-67, infra.ts:87-89 · Dedup-Key: bug:desktop-ui:infrastructure.svelte:audit-2026-12-09-uil-05
Änderung: Ein Fehler behält die alte Liste und setzt einen Fehler im Store; die Seite unterscheidet Laden, Fehler mit „Erneut versuchen“ und leer. Rote Tests zuerst (Store und Seite).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/infra.test.ts src/pages/Infrastructure.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T4 — R-2061 — Benachrichtigungszentrale: Lade- und Fehlerzustand  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/notifications.ts, apps/desktop/ui/src/lib/stores/notifications.test.ts, apps/desktop/ui/src/pages/Notifications.svelte, apps/desktop/ui/src/pages/Notifications.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, changelog.d/kern-desktopui-3.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @dd5345025 2026-12-14T18:16:27+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T4.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-06 · notifications.ts:362-364, Notifications.svelte:221-224 · Dedup-Key: bug:desktop-ui:notifications.ts:audit-2026-12-09-uil-06
Änderung: `loadCenter` führt Laden und Fehler (Sitzungsablauf ausgenommen, `logoutGen`-Wächter auch im Fehlerpfad); die Seite zeigt Ladehinweis und Fehlerzeile mit „Erneut versuchen“ statt „leer“. Rote Tests zuerst.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/notifications.test.ts src/pages/Notifications.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T5 — R-2062 — RDP-Mausrad proportional  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/rdp/input.ts, apps/desktop/ui/src/lib/rdp/input.test.ts, apps/desktop/ui/src/components/terminal/RdpSession.svelte, changelog.d/kern-desktopui-3.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a8a6626cb 2026-12-14T18:34:12+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T5.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-08 · input.ts:167-171 · Dedup-Key: bug:desktop-ui:input.ts:audit-2026-12-09-uil-08
Änderung: Der Wheel-Betrag folgt `deltaY` (Zeilen- und Seitenmodus umgerechnet), Reste unter einer Einheit werden aufsummiert; eine Raste (100 px) bleibt 120. Roter Test zuerst: kleine Touchpad-Deltas ergeben heute je 120.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/rdp/input.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T6 — R-2063 — Test gegen fehlende Übersetzungsschlüssel  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/i18n/i18n.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, changelog.d/kern-desktopui-3.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e934b9e62 2026-12-14T18:42:14+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T6.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-09 · i18n/index.ts:29-32, Beleg page.connections · Dedup-Key: bug:desktop-ui:index.ts:audit-2026-12-09-uil-09
Änderung: Ein Test sammelt literale Schlüssel aus `t`/`$t`/`tNow` unter `src/` und prüft sie in beiden Sprachen (dynamische Präfixe als Ausnahme-Liste); fehlende Schlüssel wie `page.connections` werden ergänzt. Erst rot mit den heutigen Lücken.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/i18n/i18n.test.ts
Doku: changelog.d/kern-desktopui-3.md

### T7 — R-2064 — Globale Fehlerbehandlung  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/main.ts, apps/desktop/ui/src/App.svelte, apps/desktop/ui/src/lib/stores/session.ts, apps/desktop/ui/src/lib/stores/session.test.ts, apps/desktop/ui/src/App.test.ts (neu, SPDX), apps/desktop/ui/src/lib/i18n/dictionaries.ts, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktopui-3.md, apps/desktop/ui/src/lib/stores/statusBar.ts, apps/desktop/ui/src/lib/stores/statusBar.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @be7cee39c 2026-12-14T18:52:44+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T7.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-10 · session.ts:92-95, App.svelte:17-19, main.ts:35 · Dedup-Key: bug:desktop-ui:session.ts:audit-2026-12-09-uil-10
Änderung: `error` und `unhandledrejection` gehen an `reportError`; `AppShell` sitzt in `<svelte:boundary>` mit Fehleransicht und „Neu laden“; ein Fehler in `hydrate` wird ein eigener Zustand mit Meldung statt stillem Weiterlaufen. Rote Tests zuerst (Store, App).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/session.test.ts src/lib/stores/statusBar.test.ts src/App.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktopui-3.md

### T8 — R-2064 — Session-Mocks der App-Tests um loadError ergänzen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/Picker.test.ts, apps/desktop/ui/src/components/Login.dialog.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @1ca74d051 2026-12-14T19:26:21+01:00
Review: approve (.ah-out/review/kern-desktopui-3/T8.verdict.json)
Beweis: PR #811, CI-Job Desktop-UI (vitest): 3 failed, 3617 passed. Die zwei Dateien rendern App.svelte mit einem Mock von $lib/stores/session ohne loadError, den T7 neu liest.
Änderung: Beide Mocks liefern `loadError: writable(null)`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/Picker.test.ts src/components/Login.dialog.test.ts src/App.test.ts
Doku: keine (nur Tests)

## Entscheidungen
- 2026-12-14: overlap.sh meldet feature/kern-desktop-11 (#809) auf apps/desktop/ui/src/lib/i18n/dictionaries.ts. Dessen Diff fuegt nur status.unreadableStoreSetAside und terminal.files.truncated hinzu; dieser Zug ergaenzt Schluessel in anderen Abschnitten (infra, notifications, app, page). Die Zeilen fahren deshalb mit; vor dem PR prueft git merge-tree gegen den Stand von #809.
