<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ref-desktopui-2 — Kleines im Desktop-UI, Teil 2 — Task-Ledger
Status: erledigt · Branch: feature/klein-ref-desktopui-2 · Review: pro Task
Spec: docs/features/klein-ref-desktopui-2.md (Roadmap R-2198, R-2199, R-2200, R-2201, R-2202, R-2204, R-2205, R-2207, R-2209)
Heavy: none — nur UI unter apps/desktop/ui, hermetisch (jsdom); kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2198 — Ansible: Wiederholen nach Ladefehler, „Lädt“ nur ohne Daten  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/pages/Ansible.svelte, apps/desktop/ui/src/pages/Ansible.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @38f7b7628 2026-12-10T10:57:39+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T1.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIL-25 · Dedup-Key: ref:desktop-ui:ansible.svelte:audit-2026-12-09-uil-25
Änderung: Der Fehlerzustand bekommt `role="alert"` und einen Knopf `action.retry`, der `activateAnsible` aufruft; „Lädt“ ersetzt die Seite nur, solange weder Playbooks noch Server geladen sind. Test: Fehler zeigt den Knopf, ein Klick lädt neu; ein zweites Betreten mit vorhandenen Daten zeigt keinen Ladetext. Gegenprobe: Knopf bzw. Bedingung entfernen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/pages/Ansible.test.ts
Doku: keine (kein dokumentiertes Verhalten betroffen; Eintrag in T10)

### T2 — R-2199 — Kopfzeile von Terminal und RDP schrumpft das Ziel statt Knöpfe abzuschneiden  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/terminal/SshTerminal.svelte, apps/desktop/ui/src/components/terminal/RdpSession.svelte, apps/desktop/ui/src/components/terminal/SshTerminal.test.ts, apps/desktop/ui/src/components/terminal/RdpSession.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @fbdad6cde 2026-12-10T11:06:39+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T2.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-13 · Dedup-Key: ref:desktop-ui:sshterminal.svelte:audit-2026-12-09-uic-13
Änderung: `.term-target`/`.rdp-target` bekommen `min-width: 0; overflow: hidden; text-overflow: ellipsis`, die Knöpfe der Kopfzeile `flex: 0 0 auto`. jsdom rechnet kein Layout: der Test liest die Komponenten-Quelle und prüft diese Deklarationen (als Quelltext-Test benannt); die optische Abnahme fehlt (kein Display) und steht im PR. Mindestfenstergröße ist nicht Teil (Frage 2 der Spec).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/terminal/SshTerminal.test.ts src/components/terminal/RdpSession.test.ts
Doku: keine (reine Stilkorrektur; Eintrag in T10)

### T3 — R-2200 — Ablösen eines Sitzungs-Tabs per Tastatur  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/terminal/SessionTabs.svelte, apps/desktop/ui/src/components/terminal/SessionTabs.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2eee887c5 2026-12-10T11:17:04+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T3.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-14 · Dedup-Key: ref:desktop-ui:sessiontabs.svelte:audit-2026-12-09-uic-14
Änderung: `Umschalt+D` im `onkeydown` des Tabs löst die Sitzung ab (nur wenn `canDetach`), der Hinweis steht im `title` von „Ablösen“ und „Schließen“ (Entf). Test: Kürzel ruft `onDetach`, ohne Umschalt nicht, bei nicht ablösbarer Sitzung nicht. Gegenprobe: Zweig entfernen. Neue Schlüssel in DE und EN.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/terminal/SessionTabs.test.ts src/lib/i18n
Doku: keine (kein Dokuabschnitt zu Tastenkürzeln; Eintrag in T10)

### T4 — R-2201 — Busy-Sperre für „Token erzeugen“ und je Check-Lauf  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/provisioning/ProvisioningDialog.svelte, apps/desktop/ui/src/components/infra/provisioning/ProvisioningDialog.test.ts, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e9e8fd6fd 2026-12-10T11:29:19+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T4.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-15 · Dedup-Key: ref:desktop-ui:provisioningdialog.svelte:audit-2026-12-09-uic-15
Änderung: `createToken` trägt ein `minting`-Flag (zweiter Aufruf kehrt zurück, Knopf `loading`); `running` im Monitoring-Tab wird eine Menge von Check-IDs, das `finally` löscht nur die eigene. Tests: zwei Klicks vor der Antwort ergeben einen API-Aufruf; zwei parallele Check-Läufe zeigen beide „läuft“, und der erste Abschluss lässt den zweiten laufen. Gegenprobe je Test.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/provisioning/ProvisioningDialog.test.ts src/components/infra/tabs/MonitoringTab.test.ts
Doku: keine (Eintrag in T10)

### T5 — R-2202 — Build-Hygiene: toter Alias, Coverage über Komponenten, Sourcemaps nur im Debug-Build  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/vite.config.ts, apps/desktop/ui/vitest.config.ts, apps/desktop/ui/tsconfig.json
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @91b12fb8c 2026-12-10T11:42:07+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T5.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-16 · Dedup-Key: ref:desktop-ui:vite.config.ts:audit-2026-12-09-uic-16
Änderung: Alias `$modals` raus (0 Verwendungen, `grep` vorher); `coverage.include` zusätzlich `src/components/**/*.svelte` ohne Schwelle; `build.sourcemap` nur im Debug-Build, die Variable (`TAURI_ENV_DEBUG`) vorher in der Tauri-2-Doku nachlesen und die Quelle in den Commit-Body. `package.json` bleibt (Frage 1 der Spec). Beweis: `npm run build` einmal mit und ohne die Variable, `.map`-Dateien in `dist/` gezählt; die Zahlen in den Commit-Body.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (Build-Konfiguration; Eintrag in T10)

### T6 — R-2205 — Zugängliche Namen und Randkollision: Sprachauswahl, Tabs, Menu  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/settings/GeneralSection.svelte, apps/desktop/ui/src/components/ui/Tabs.svelte, apps/desktop/ui/src/components/ui/Menu.svelte, apps/desktop/ui/src/components/ui/nav.test.ts, apps/desktop/ui/src/components/ui/Tabs.test.ts, apps/desktop/ui/src/components/settings/GeneralSection.test.ts, apps/desktop/ui/src/components/ui/__fixtures__/NavHarness.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @38fbe4d78 2026-12-10T11:50:41+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T6.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-20 · Dedup-Key: ref:desktop-ui:generalsection.svelte:audit-2026-12-09-uic-20
Änderung: Die Sprachauswahl trägt einen Namen (`getByRole('combobox', { name })` findet sie); `Tabs` bekommt optionale Panel-IDs (`aria-controls`), ohne sie bleibt das Verhalten; `Menu` misst beim Öffnen und kippt nach oben bzw. rechtsbündig, wenn es den Fensterrand überschritte. jsdom hat keine Maße: der Menu-Test stubbt `getBoundingClientRect`/`innerWidth`. Gegenprobe je Zweig.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ui/nav.test.ts src/components/ui/Tabs.test.ts src/components/settings
Doku: keine (Eintrag in T10)

### T7 — R-2207 — Port und Sync-Intervall mit Bereichsprüfung am Feld  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/portInterval.ts, apps/desktop/ui/src/lib/models/portInterval.test.ts, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/settings/WorkspaceSection.svelte, apps/desktop/ui/src/components/infra/ServerConnectionModal.test.ts, apps/desktop/ui/src/components/infra/TunnelModal.test.ts, apps/desktop/ui/src/lib/models/settings.ts, apps/desktop/ui/src/lib/models/settings.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/settings/WorkspaceSection.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2d1ce74a6 2026-12-10T12:04:57+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T7.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-22 · Dedup-Key: ref:desktop-ui:serverconnectionmodal.svelte:audit-2026-12-09-uic-22
Änderung: Neue Datei mit zwei Prüfern (Port ganzzahlig im Bereich, Intervall ganzzahlig im Bereich; Grenzen vorher gegen `apps/server` und `src-tauri` nachlesen, nicht übernehmen), SPDX-Header. Die drei Formulare zeigen den Fehler am Feld (`FormField`) und senden nichts bei ungültigem Wert; `null`, 0, Obergrenze+1 und 1.5 werden abgelehnt. Das Verhalten für den Launcher-Pfad (R-0716) bleibt unberührt. Gegenprobe: Prüfer auf `Number.isFinite` zurücksetzen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/portInterval.test.ts src/components/infra/ServerConnectionModal.test.ts src/components/infra/TunnelModal.test.ts src/components/settings src/lib/models/settings.test.ts src/components/SettingsModal.workspace.test.ts
Doku: keine (Eintrag in T10)

### T8 — R-2209 — Einzelner Messpunkt im TimeChart sichtbar  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/charts/TimeChart.svelte, apps/desktop/ui/src/components/charts/TimeChart.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e22124e47 2026-12-10T12:12:49+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T8.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-17 · Dedup-Key: ref:desktop-ui:timechart.svelte:audit-2026-12-09-uim-17
Änderung: Ein Segment der Länge 1 erzeugt einen sichtbaren Pfadteil (`M x y h0.01` oder ein Punkt); Test: ein Wert zwischen zwei Lücken liefert einen Pfad mit Linienbefehl. Gegenprobe: Zweig entfernen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/charts/TimeChart.test.ts
Doku: keine (Eintrag in T10)

### T9 — R-2204 — Schriftgrößen und Farben aus Tokens: terminal, settings, connections  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/styles/tokens.source.test.ts, apps/desktop/ui/src/components/connections/BulkBar.svelte, apps/desktop/ui/src/components/connections/ConnectionInspector.svelte, apps/desktop/ui/src/components/connections/ConnectionSidebar.svelte, apps/desktop/ui/src/components/connections/ConnectionTable.svelte, apps/desktop/ui/src/components/connections/QuickAccess.svelte, apps/desktop/ui/src/components/settings/CertificateSection.svelte, apps/desktop/ui/src/components/settings/DeviceSection.svelte, apps/desktop/ui/src/components/settings/DiagnosticsSection.svelte, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/components/settings/WorkspaceSection.svelte, apps/desktop/ui/src/components/terminal/DetachedRdp.svelte, apps/desktop/ui/src/components/terminal/DetachedTerminal.svelte, apps/desktop/ui/src/components/terminal/FilesPanel.svelte, apps/desktop/ui/src/components/terminal/RdpSession.svelte, apps/desktop/ui/src/components/terminal/SessionTabs.svelte, apps/desktop/ui/src/components/terminal/SnippetsPanel.svelte, apps/desktop/ui/src/components/terminal/SshTerminal.svelte, apps/desktop/ui/src/components/terminal/TerminalOptions.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @09cec930d 2026-12-10T12:35:08+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T9.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-18 · Dedup-Key: ref:desktop-ui:.svelte:audit-2026-12-09-uic-18
Änderung: Die 56 px-`font-size` in den drei Verzeichnissen werden auf die nächste `--text-*`-Stufe abgebildet (Zuordnungstabelle im Commit-Body), Farb-Literale in `RdpSession`, `DeviceSection`, `SettingsDialog` und `app.css` (`.btn.accent`) durch Tokens ersetzt (fehlt eins, kommt es in beiden Themen in `app.css` hinzu), das Emoji in `TunnelModal` wird `Eye`/`EyeOff`. Dazu ein Quelltext-Test (`styles/tokens.source.test.ts`, neue Datei mit SPDX): kein px-`font-size`, kein Hex-/rgb-Literal in den drei Verzeichnissen außerhalb einer begründeten Erlaubnisliste; Gegenprobe: ein Literal einfügen. Dateien > 8: ein Zuschnitt, weil eine Abbildungstabelle für alle gilt. `--sp-5` bleibt (Frage 3 der Spec). Optik nicht abgenommen (kein Display), im PR genannt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (Eintrag in T10)

### T10 — Changelog-Fragment  [x]
Komponente: desktop-ui · Dateien: changelog.d/klein-ref-desktopui-2.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @48cc117e9 2026-12-10T12:40:37+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `### Fixed`/`### Changed`-Einträge für R-2198, R-2199, R-2200, R-2201, R-2205, R-2207, R-2209 und die Build-Hygiene, umlautfrei (ae/oe/ue), nach `changelog.d/README.md`.
Verify: python3 scripts/release/changelog-assemble.py --check
Doku: changelog.d/klein-ref-desktopui-2.md
Task-Review: am Ende

### T11 — R-2205/R-2200 — Funde der Abschlussprüfung: Tab-Panels im Editor verdrahten, Doku zu Umschalt+D  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/components/ConnectionEditor.tabs.test.ts, changelog.d/klein-ref-desktopui-2.md, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7873f6df8 2026-12-10T13:02:53+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-2/T11.verdict.json)
Änderung: Der Verbindungs-Editor setzt `panels` an `Tabs` und gibt seinem Panel die id (Test: jedes `aria-controls` löst auf ein `tabpanel` auf); Changelog nennt nur den Editor; Umschalt+D in der Entwicklerdoku DE+EN. Die übrigen `Tabs`-Aufrufer (ServerDetail, Monitoring, Benachrichtigungen, Provisioning) bleiben ohne `panels`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ConnectionEditor.tabs.test.ts
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/klein-ref-desktopui-2.md

## Entscheidungen
- 2026-12-10 (Session): R-2203, R-2206, R-2208, R-2210, R-2211, R-2212 fahren nicht mit, Gründe in der Spec („Zurückgestellt“).
- 2026-12-10 (Session): R-2202 ohne `package.json`-Version, R-2199 ohne Mindestfenstergröße, R-2204 ohne `--sp-5`; die drei Fragen stehen in der Spec.
