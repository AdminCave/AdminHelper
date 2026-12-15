# kern-desktopui-2 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-2 · Review: pro Task
Spec: docs/features/kern-desktopui-2.md (Roadmap R-2066, R-2067, R-2068, R-2069, R-2071, R-2072, R-2073)
Heavy: linux-full — Dialoge, Tabelle und Knöpfe liegen auf den Desktop-Journeys (E2E-Specs wählen `.btn.danger` und Modal-Knöpfe)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Hintergrund schließt nur bei Drücken und Loslassen auf dem Hintergrund  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/utils/backdrop.ts, apps/desktop/ui/src/lib/utils/backdrop.test.ts, apps/desktop/ui/src/components/ui/Modal.svelte, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/components/infra/ServerModal.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/components/ansible/PlaybookModal.svelte, apps/desktop/ui/src/components/PasswordPrompt.svelte, apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/components/ui/primitives.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2cd577b8c 2026-12-15T06:44:54+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T1.verdict.json)
Änderung: R-2066 (Teil Markier-Zug): eine Svelte-Action `backdropDismiss` (neue Datei mit SPDX-Header) schließt nur, wenn `pointerdown` und `click` beide auf dem Hintergrund selbst liegen; alle Dialoge mit eigenem Hintergrund-Handler benutzen sie. Neun Dateien, weil es dieselbe mechanische Ersetzung in jedem Dialog ist. Test: Zug aus dem Feld auf den Hintergrund schließt nicht, Klick auf den Hintergrund schließt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/utils/backdrop.test.ts src/components/ui/primitives.test.ts
Doku: → T7

### T2 — Formulare mit Änderungen fragen vor dem Verwerfen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/components/infra/ServerModal.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/components/ansible/PlaybookModal.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/infra/modals.regression.test.ts, apps/desktop/ui/src/components/ui/discard.ts, apps/desktop/ui/src/components/ConnectionEditor.delete.test.ts, apps/desktop/ui/src/components/SettingsModal.save.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @04e473d8d 2026-12-15T07:14:18+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T2.verdict.json)
Änderung: R-2066 (Teil Prüfung): jedes Formular hält beim Öffnen einen Schnappschuss seiner Felder; Hintergrund-Klick und Escape bei Abweichung fragen per `confirmDialog` („Änderungen verwerfen?“, DE+EN), unverändert schließt es wie bisher. Test je Modal-Art in `modals.regression.test.ts`: geändert + Hintergrund fragt, Ablehnen lässt offen; ungeändert schließt sofort.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/modals.regression.test.ts src/components/ConnectionEditor.delete.test.ts src/components/SettingsModal.save.test.ts
Doku: → T7
Abhängt von: T1

### T3 — `.btn.danger` bekommt seine Regel  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/ui/globalcss.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @de13eb9df 2026-12-15T07:23:37+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T3.verdict.json)
Änderung: R-2067: `.btn.danger` (und `:hover`, `:disabled`) mit denselben Tokens wie `.ui-btn-danger` in `Button.svelte`; die Klasse bleibt (E2E-Selektoren). Test: die Regel existiert und nutzt die Danger-Tokens; `tokens.test.ts` deckt `var(--x)` ab.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ui/globalcss.test.ts src/styles/tokens.test.ts
Doku: → T7

### T4 — Ebenen-Skala; RDP-Vollbild unter Dialogen und Toasts  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/terminal/RdpSession.svelte, apps/desktop/ui/src/components/StatusBar.svelte, apps/desktop/ui/src/App.svelte, apps/desktop/ui/src/components/ui/Modal.svelte, apps/desktop/ui/src/components/ui/Menu.svelte, apps/desktop/ui/src/components/NotificationBell.svelte, apps/desktop/ui/src/styles/tokens.source.test.ts, apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/components/PasswordPrompt.svelte, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/components/ui/Tooltip.svelte, apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/components/ansible/PlaybookModal.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/ServerModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @051f28897 2026-12-15T07:38:31+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T4.verdict.json)
Änderung: R-2068: Tokens `--z-*` in `:root` (Vollbild < Dialog < Menü < Toast < Login < Rückfrage < Benachrichtigungen); die Overlay-Ebenen benutzen sie statt Zahlen, das RDP-Vollbild liegt unter Dialog und Toast. Weitere Overlay-Komponenten mit eigener Zahl (Login, PasswordPrompt, SettingsDialog, Dialog-Modals) zieht die Task per `set-files` nach, wenn der Test sie findet. Test (Quelltext): Overlay-Komponenten setzen `z-index` nur über `var(--z-…)`, und die Reihenfolge der Tokens stimmt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/styles/tokens.source.test.ts src/styles/tokens.test.ts
Doku: → T7

### T5 — Verbindungstabelle: Doppelklick auf Knöpfe und Rollen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/connections/ConnectionTable.svelte, apps/desktop/ui/src/components/connections/ConnectionTable.test.ts, apps/desktop/ui/src/pages/Connections.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @0c8f7558a 2026-12-15T08:01:51+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T5.verdict.json)
Änderung: R-2069: das `ondblclick` der Zeile ignoriert Ereignisse aus Knöpfen und Checkboxen (`closest('button, input')`). R-2073: `grid`/`row`/`gridcell` statt `listbox`/`option`, `aria-selected` und Tastatur bleiben. Neue Testdatei (SPDX): Doppelklick auf Stern/Bearbeiten startet keine Verbindung, Doppelklick auf die Zeile startet genau eine; Knöpfe sind über `getByRole('button')` innerhalb der Zeile erreichbar.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/connections/ConnectionTable.test.ts src/pages/Connections.test.ts
Doku: → T7

### T6 — Tabs zeigen Ladefehler mit Wiederholen statt Leerzustand  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.svelte, apps/desktop/ui/src/components/infra/tabs/ProvisioningTab.svelte, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.test.ts, apps/desktop/ui/src/components/infra/tabs/ProvisioningTab.test.ts, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/infra/tabs/TabLoadError.svelte, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @150d3c7ad 2026-12-15T08:05:33+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T6.verdict.json)
Änderung: R-2071: jeder Tab hält einen Ladefehler als Zustand und zeigt ihn mit „Erneut versuchen“ (vorhandener Key `action.retry`) an Stelle des Leerzustands; Erfolg nach Wiederholen zeigt die Liste. Tests je Tab: Ladefehler zeigt Fehlerzustand, nicht den Leerzustand; Wiederholen lädt erneut. ConnectionsTab bekommt eine eigene Testdatei `ConnectionsTab.test.ts`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/tabs
Doku: → T7

### T7 — Globale Klassenregeln enger, tote Altregeln weg; Changelog  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/ui/globalcss.test.ts, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/terminal/RdpSession.svelte, changelog.d/kern-desktopui-2.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @59076023b 2026-12-15T08:23:50+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T7.verdict.json)
Änderung: R-2072: die globalen Regeln, die gescopte Klassen treffen (Versalien der Namensvorschau, `.hidden` auf `canvas`), auf ihre eigentlichen Container beschränken; `.chip`, `.list`, `.card`, `.status` nur löschen, wo `grep` über `apps/desktop/ui/` keinen Benutzer findet, sonst eng fassen. Test in `globalcss.test.ts`: die gelöschten Selektoren fehlen, die engeren treffen die gescopten Klassen nicht. Changelog-Fragment für den Zug (umlautfrei).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ui/globalcss.test.ts src/styles/tokens.test.ts
Doku: changelog.d/kern-desktopui-2.md

### T8 — Formulare auf `ui/Modal` fragen vor dem Verwerfen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/ui/Modal.svelte, apps/desktop/ui/src/components/ui/primitives.test.ts, apps/desktop/ui/src/components/WorkspaceEditor.svelte, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte, apps/desktop/ui/src/components/monitoring/AlertRuleModal.svelte, apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/ui/modal-discard.test.ts, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @6db45c31b 2026-12-15T08:56:43+01:00
Review: approve (.ah-out/review/kern-desktopui-2/T8.verdict.json)
Änderung: R-2066 (Rest aus der Abschlussprüfung): `Modal` bekommt `canDismiss`; Hintergrund und Escape schließen erst nach seiner Zustimmung, × bleibt ein schlichtes Schließen. Die Formulare auf `Modal` geben ihren Schnappschuss-Vergleich mit `discardGuard` hinein. Elf Dateien, weil es dieselbe Ergänzung je Formular ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ui/primitives.test.ts src/components/ui/modal-discard.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/modal-effect.regression.test.ts src/components/WorkspaceEditor.test.ts src/components/monitoring/MonitorCheckModal.test.ts src/components/monitoring/MonitoringTemplateModal.test.ts src/components/monitoring/MaintenanceModal.test.ts
Doku: keine (Verhalten wie T2, Changelog-Eintrag aus T7 deckt es)

## Entscheidungen
- 2026-12-15: R-2066 fragt bei Änderungen nach (vorhandener `confirmDialog`) statt Hintergrund-Klicks bei Formularen ganz zu ignorieren — der Titel benennt die fehlende Prüfung auf Änderungen als Fehler.
- 2026-12-15: R-2069 und R-2073 in einer Task: beide ändern nur `ConnectionTable.svelte`.
- 2026-12-15: R-2071 mit einer gemeinsamen Komponente `TabLoadError.svelte` für alle vier Tabs; ein Ladefehler der Hauptliste zeigt keinen Toast mehr, der Zustand steht im Tab. ConnectionsTab bekommt eine eigene Testdatei statt eines Falls in `ServerDetail.test.ts` (kleiner, ohne die Server-Seite zu mounten).
- 2026-12-15: R-2072: `.chip`, `.list`, `.card`, `.status`, `.editor`, `.editor-backdrop` und `.hidden` haben unter `apps/desktop/ui/` keinen globalen Benutzer mehr und sind gelöscht; `AppShell` und `RdpSession` setzen `.hidden` gescopt, `RdpSession.svelte` bleibt deshalb unverändert. Die Namensvorschau bekommt in beiden Dialogen eine gescopte `.field-hint`-Regel statt einer engeren globalen `.field`-Regel, die die alten Seiten mit ändern würde.
- T8 (R-2066, Abschlussprüfung): `Modal` fragt über `canDismiss` nur bei Hintergrund und Escape, das × bleibt ein schlichtes Schließen wie bei T2. CredentialDialog und ProvisioningDialog bekommen keine Rückfrage: sie haben keine getippten Eingaben, nur eine Auswahl, deren Verlust nichts kostet.
