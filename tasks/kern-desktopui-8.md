<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktopui-8 — Dialoge und Formulare des Desktops auf einen Stand — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-8 · Review: pro Task
Spec: docs/features/kern-desktopui-8.md (Roadmap R-0714, R-0715, R-0716, R-0717, R-2208, R-2210, R-2212)
Heavy: linux-full — Dialoge des Desktops samt ihrer Live-Specs, zwei Commands entfallen
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Passwort, Einstellungen und Verbindungs-Editor auf Modal (R-0714, R-0715)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/ui/Modal.svelte, apps/desktop/ui/src/components/PasswordPrompt.svelte, apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/e2e/test/specs/connection-editor.live.js, apps/desktop/e2e/test/specs/settings-enroll.live.js, apps/desktop/ui/src/components/ConnectionEditor.delete.test.ts, apps/desktop/ui/src/components/ConnectionEditorForm.svelte, apps/desktop/ui/src/components/ConnectionEditor.tabs.test.ts, apps/desktop/ui/src/components/PasswordPromptForm.svelte, apps/desktop/ui/src/components/PasswordPrompt.test.ts, apps/desktop/ui/src/components/SettingsModal.dialog.test.ts, apps/desktop/ui/src/components/SettingsModal.save.test.ts, changelog.d/kern-desktopui-8.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @27135615f 2026-12-29T12:29:41+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T1.verdict.json)
Änderung: Die drei Dialoge nutzen `Modal` mit Titel, Fokusfalle und Rückgabe des Fokus; die Formulare entstehen je Öffnen neu. Die Live-Specs ziehen mit.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/ConnectionEditor.svelte:237 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop:dialogs:custom-overlays
Doku: changelog.d/kern-desktopui-8.md
Test-Löschung: apps/desktop/ui/src/components/ConnectionEditor.delete.test.ts::keeps the editor open on Escape while the question is open — ersetzt durch „closes only the question on Escape, then the editor on the next one“, der den echten Dialog fährt

### T2 — Server-, Verbindungs-, Tunnel- und Playbook-Dialog auf Modal (R-0714, R-0715)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/ServerModal.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/ansible/PlaybookModal.svelte, apps/desktop/e2e/test/lib/live.js, apps/desktop/e2e/test/specs/connection-crud.live.js, apps/desktop/e2e/test/specs/server-crud.live.js, apps/desktop/e2e/test/specs/tunnel-create.live.js, apps/desktop/e2e/test/specs/tunnel-crud.live.js, apps/desktop/e2e/test/specs/tunnel-start.live.js, apps/desktop/ui/src/components/infra/delete.test.ts, apps/desktop/ui/src/components/infra/modals.regression.test.ts, apps/desktop/ui/src/components/infra/ServerConnectionModal.test.ts, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte, apps/desktop/ui/src/components/infra/tabs/TunnelsTab.svelte, apps/desktop/ui/src/components/infra/TunnelModal.test.ts, apps/desktop/ui/src/components/modal-effect.regression.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerConnect.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerConnect.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/pages/Ansible.svelte, apps/desktop/ui/src/pages/Infrastructure.svelte, apps/desktop/ui/src/styles/app.css, changelog.d/kern-desktopui-8.md, docs/features/kern-desktopui-8.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @0e37d00ca 2026-12-29T13:23:45+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T2.verdict.json)
Änderung: Wie T1; Löschen fragt über `confirmDialog` statt über einen zweiten Klick.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/infra/ServerModal.svelte:130 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop:dialogs:custom-overlays
Doku: changelog.d/kern-desktopui-8.md

### T3 — Monitoring-Formulare je Öffnen neu, stabile Keys (R-0715)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte, apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.svelte, apps/desktop/ui/src/components/monitoring/AlertRuleModal.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.svelte, apps/desktop/ui/src/components/monitoring/DiskOverridesField.svelte, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/modal-effect.regression.test.ts, apps/desktop/ui/src/components/monitoring/DiskOverridesField.test.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetFrame.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.test.ts, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.oks.test.ts, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.svelte, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringTemplates.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/ui/modal-discard.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @2361bdffb 2026-12-29T13:57:10+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T3.verdict.json)
Änderung: Kein Formular füllt sich mehr per `$effect`; Karten tragen eine lokale Kennung, `DiskOverridesField` braucht `seededFrom` nicht mehr.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.svelte:89 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop:modals:effect-form-seeding
Doku: keine — kein sichtbares Verhalten
Test-Löschung: apps/desktop/ui/src/components/monitoring/DiskOverridesField.test.ts::follows a new config object — das Feld liest seine Config nur beim Öffnen; den Kartenwechsel deckt MonitoringTemplateModal.test.ts „keeps the rows of each card with it when a card above is removed“

### T4 — Gemeinsame Prüfung, Check-Felder und Zeit-Helfer, Fehler am Feld (R-0716, R-2210, R-2212)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/lib/models/serverConnection.ts, apps/desktop/ui/src/lib/models/monitorCheck.ts, apps/desktop/ui/src/lib/models/monitorTemplate.ts, apps/desktop/ui/src/components/monitoring/CheckDefFields.svelte, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte, apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.svelte, apps/desktop/ui/src/components/monitoring/AlertRuleModal.svelte, apps/desktop/ui/src/components/monitoring/AlertRuleModal.test.ts, apps/desktop/ui/src/components/monitoring/DialogField.svelte, apps/desktop/ui/src/components/monitoring/NumberField.svelte, apps/desktop/ui/src/lib/utils/localTime.ts, apps/desktop/ui/src/components/ConnectionEditor.options.test.ts, apps/desktop/ui/src/components/ConnectionEditorForm.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/monitoring/CheckConfigFields.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.test.ts, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.oks.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorTemplate.test.ts, apps/desktop/ui/src/lib/models/portInterval.ts, apps/desktop/ui/src/lib/models/serverConnection.test.ts, apps/desktop/ui/src/lib/models/shared.ts, changelog.d/kern-desktopui-8.md, apps/desktop/ui/src/components/monitoring/MonitoringTemplateModal.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @3a594e2bf 2026-12-29T14:33:25+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T4.verdict.json)
Änderung: Eine Prüfung für beide Verbindungs-Editoren, ein Satz Vorgaben, ein Feldblock für Check und Vorlage, ein Modul für Ortszeit; leere Zahlfelder bleiben leer und werden am Feld bemängelt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/lib/models/serverConnection.ts:92 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop:editors:duplicated-validation
Doku: changelog.d/kern-desktopui-8.md

### T5 — Verlauf lädt nach, ehrliche Prognose und Ladezustand (R-2208)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/HistoryPanel.svelte, apps/desktop/ui/src/components/monitoring/HistoryPanel.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, changelog.d/kern-desktopui-8.md, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @b3bda6563 2026-12-29T15:03:03+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T5.verdict.json)
Änderung: Der Verlauf lädt mit jeder Aktualisierung der Seite nach; „voll in N Tagen“ braucht mindestens 24 Stunden Messung; „Keine Daten“ erscheint erst, wenn geladen ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Beweis: apps/desktop/ui/src/components/monitoring/HistoryPanel.svelte:122 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop-ui:historypanel.svelte:audit-2026-12-09-uim-16
Doku: changelog.d/kern-desktopui-8.md

### T6 — Tote Commands und toter UI-Code (R-0717)  [x]
Komponente: desktop · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/proxy.rs, apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/bridge/ipc.inventory.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/session.ts, apps/desktop/ui/package.json, apps/desktop/ui/package-lock.json, apps/desktop/e2e/test/specs/tunnel-start.live.js, apps/desktop/src-tauri/build.rs, apps/desktop/src-tauri/capabilities/default.json, apps/desktop/src-tauri/src/main.rs, apps/desktop/ui/src/components/monitoring/MonSummaryCards.svelte, apps/desktop/ui/src/components/monitoring/MonSummaryCards.test.ts, apps/desktop/ui/src/lib/models/monitoring.test.ts, apps/desktop/ui/src/lib/models/monitoring.ts, apps/desktop/ui/src/lib/stores/session.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html, THIRD_PARTY_LICENSES.md
Evidenz: run.sh[quick] desktop: 3 passed, 0 failed, 15 skipped, 0 test-skips @00f89e93b 2026-12-29T15:45:08+01:00
Review: approve (.ah-out/review/kern-desktopui-8/T6.verdict.json)
Änderung: `check_server_cert`, `start_tunnel`, die Monitoring-Filter, `isAuthenticated` und `@tauri-apps/plugin-shell` (JS) entfallen; der Inventartest zählt nur Aufrufer außerhalb von `bridge/`.
Verify: bash scripts/dev/verify.sh desktop --strict
Beweis: apps/desktop/ui/src/lib/bridge/index.ts:160 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:desktop:bridge:dead-ipc-commands
Doku: docs/developer/desktop.html (DE und EN), Kommandotabelle; THIRD_PARTY_LICENSES.md
Test-Löschung: apps/desktop/ui/src/lib/models/monitoring.test.ts::filters by server — `filterChecks` entfällt, der Filter hatte keinen Setzer; apps/desktop/ui/src/lib/models/monitoring.test.ts::filters by type — ebenso; apps/desktop/ui/src/lib/models/monitoring.test.ts::filters by status — ebenso; apps/desktop/ui/src/lib/models/monitoring.test.ts::free-text search is case insensitive and matches name — ebenso; apps/desktop/src-tauri/src/commands.rs::login_binding_the_pin_reset_and_the_cert_check_name_the_server_of_the_workspace — umbenannt in login_binding_the_pin_reset_names_the_server_of_the_workspace, den Zertifikats-Check gibt es nicht mehr

## Entscheidungen
- Kevin 2026-12-29: alle Zeilen angenommen.
- 2026-12-29: `Login` und `RdpSession` bleiben: die Anmeldung ist eine Seite, die Sitzung nutzt `Modal` schon.
- 2026-12-29: Die Zeilen `Test-Löschung:` in T1, T3 und T6 sind ein Nachtrag aus der Abschlussprüfung; beim Bauen
  fehlten sie. Kein Risikopfad.
- Kevin 2026-12-29: die nachgetragenen Test-Löschungen bestätigt.
