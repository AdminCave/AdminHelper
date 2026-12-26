<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-7 — Nachlese des Monitorings, Farben der Texte — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-7 · Review: am Ende
Spec: docs/features/kern-desktopui-7.md (Roadmap R-2488, R-2567)
Heavy: none — nur UI unter apps/desktop/ui, hermetisch (jsdom); kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Monitoring: Grafik bleibt stehen, ein Fehler wird einmal gemeldet (R-2488)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/section/ExpandChart.svelte, apps/desktop/ui/src/components/monitoring/section/ExpandChart.test.ts, apps/desktop/ui/src/components/monitoring/MonCurrentValues.svelte, apps/desktop/ui/src/components/monitoring/MonCurrentValues.test.ts, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringTemplates.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringLog.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, apps/desktop/ui/src/lib/models/monitoring.test.ts, apps/desktop/ui/src/lib/i18n/i18n.test.ts, changelog.d/kern-desktopui-7.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring src/lib/stores/monitoring.test.ts src/lib/models/monitoring.test.ts src/lib/i18n/i18n.test.ts) @ca767fb14 2026-12-25T23:25:59+01:00
Review: am Ende (Branch-Review)
Änderung: Ein gescheitertes Nachladen lässt die Detailgrafik stehen, solange sie zu Check und Zeitraum gehört. Das Log meldet einen Ladefehler nur in der Liste. `MonCurrentValues` verliert die ungelesene Prop; die Testlücken aus der Spec sind geschlossen. Mehr als acht Dateien, weil jede Lücke in der Testdatei ihrer Komponente liegt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring src/lib/stores/monitoring.test.ts src/lib/models/monitoring.test.ts src/lib/i18n/i18n.test.ts
Doku: changelog.d/kern-desktopui-7.md

### T2 — `--text-subtle` und `--warning` erreichen den Kontrast für Text (R-2567)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/styles/tokens.test.ts, changelog.d/kern-desktopui-7.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/styles/tokens.test.ts) @680ecc0e3 2026-12-25T23:32:56+01:00
Review: am Ende (Branch-Review)
Änderung: Die drei Werte aus dem Web-Frontend; ein Test rechnet 4,5:1 auf jeder Fläche nach.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/styles/tokens.test.ts
Doku: changelog.d/kern-desktopui-7.md

## Entscheidungen
- Der Branch steht auf feature/arch-monitoring-neu-p2c: Er ändert dieselben Dateien. Der PR folgt nach dessen Merge.
- Merge 2026-12-26: `main` hat `MonSparkline` samt Test entfernt (klein-Zug); die Einrückung in T1 entfällt damit.
