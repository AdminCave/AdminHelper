# Nachlese 50 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-50 · Review: pro Task
Spec: docs/features/klein-nachlese-50.md (Roadmap R-2645, R-2664, R-2660, R-0719)
Heavy: linux-full — Desktop-UI (Dialog-Fokus, Texte), Journeys im Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Changelog: Widerruf eingeloester Provision-Token in den Added-Eintrag (R-2645)  [x]
Komponente: scripts · Dateien: changelog.d/kern-frp-15.md, changelog.d/kern-provision-3.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a4beb6a9f 2026-12-29T23:31:53+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der 409-Fall wird ein Satz des Added-Eintrags in kern-frp-15.md; das Fragment kern-provision-3.md entfällt.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/kern-frp-15.md
Task-Review: am Ende

### T2 — diagnostics_test: quotierte Namen in environment: (R-2664)  [x]
Komponente: scripts · Dateien: scripts/tests/diagnostics_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- diagnostics_test) @86f8dc662 2026-12-29T23:35:53+01:00
Review: approve (.ah-out/review/klein-nachlese-50/T2.verdict.json)
Änderung: Das Muster erkennt den Namen auch in einfachen und doppelten Anfuehrungszeichen.
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: keine (nur Test)

### T3 — Desktop-UI: Reste, Zoom-Tests, benannte Ausnahme (R-2660)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/ui/discard.ts, apps/desktop/ui/src/components/monitoring/HistoryPanel.test.ts, docs/features/kern-desktopui-8.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @c29b65e70 2026-12-29T23:45:36+01:00
Review: approve (.ah-out/review/klein-nachlese-50/T3.verdict.json)
Änderung: `.panel-actions` und `DiscardGuard.busy` samt veraltetem Kommentar entfallen; je ein Test fuer die beiden Zoom-Zweige des Verlaufs; die Spec benennt den Workspace-Editor als Ausnahme.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: docs/features/kern-desktopui-8.md

### T4 — Desktop-UI: Fokus nach ersetzter Passwort-Abfrage (R-2660)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/ui/Modal.svelte, apps/desktop/ui/src/components/PasswordPrompt.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @15cafee0c 2026-12-30T00:03:05+01:00
Review: approve (.ah-out/review/klein-nachlese-50/T4.verdict.json)
Änderung: Eine Passwort-Abfrage, die eine andere ersetzt, gibt den Fokus an deren Herkunft zurueck. Erst der rote Test.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (Fehler aus kern-desktopui-8, noch in keinem Release)

### T5 — Desktop-UI: Texte und Datumsformate folgen der Sprache (R-0719)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connectFlow.ts, apps/desktop/ui/src/components/monitoring/MonChart.svelte, apps/desktop/ui/src/components/monitoring/CheckConfigFields.svelte, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/ConnectionEditorForm.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, changelog.d/klein-nachlese-50.md, apps/desktop/ui/src/lib/stores/connectFlow.test.ts, apps/desktop/ui/src/components/monitoring/MonChart.test.ts, apps/desktop/ui/src/components/monitoring/CheckConfigFields.test.ts, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.test.ts, apps/desktop/ui/src/components/ConnectionEditor.lastused.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @ca53efa96 2026-12-30T00:22:07+01:00
Review: approve (.ah-out/review/klein-nachlese-50/T5.verdict.json)
Änderung: Feste Strings bekommen Schluessel (bzw. den vorhandenen `error.passwordStore`), `toLocaleString()` bekommt `currentLocale()`; Test dazu, wo eine Testdatei die Stelle traegt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: changelog.d/klein-nachlese-50.md
