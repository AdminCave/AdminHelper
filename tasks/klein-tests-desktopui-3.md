<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-3 — Testcode-Audit Desktop-UI, Teil C — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-desktopui-3 · Review: am Ende
Spec: docs/features/klein-tests-desktopui-3.md (Roadmap R-2362, R-2364, R-2419)
Heavy: none — nur vitest-Testcode unter apps/desktop/ui/src, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2362 — Testzeitlimit passt zu den 30-s-Fristen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/tabs/TunnelsTab.test.ts, apps/desktop/ui/src/components/monitoring/section/SecServices.test.ts, apps/desktop/ui/src/components/connections/ConnectionInspector.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f401df78b 2026-12-10T02:00:23+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TUB-10 · TunnelsTab.test.ts:92-94, SecServices.test.ts:607-609, ConnectionInspector.test.ts:256-282 · Dedup-Key: ref:desktop-ui:tunnelstab.test.ts:testaudit-2026-12-09-tub-10
Änderung: Jede der drei Dateien hebt `testTimeout` mit `vi.setConfig({ testTimeout: 60_000 })` (Kommentar wie in `ServiceList.test.ts`), damit die 30-s-Frist der Wartebedingung vor dem Testzeitlimit endet. Gegenprobe: ein Wegwerf-Test, der 6 s wartet, wird ohne die Zeile nach 5 s abgebrochen, mit ihr nicht.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/tabs/TunnelsTab.test.ts src/components/monitoring/section/SecServices.test.ts src/components/connections/ConnectionInspector.test.ts
Doku: keine (nur Tests)

### T2 — R-2364 — Der Observer-Stub kann das Laden verzögern  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.test.ts, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @3376e3d1f 2026-12-10T02:03:32+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TUB-13 · MonHeartbeatBar.test.ts:25-39, 72-77; MonSparkline.test.ts:41-54, 72-80 · Dedup-Key: ref:desktop-ui:monheartbeatbar.test.ts:testaudit-2026-12-09-tub-13
Änderung: Der Stub meldet „sichtbar“ erst auf Abruf (`reveal()`); ein Test je Komponente prüft, dass vorher kein Abruf läuft und nachher genau einer. Der Fehlerfall prüft die Leere erst, nachdem der Abruf abgelehnt wurde und die Komponente ihn verarbeitet hat. Gegenprobe: lädt das Produkt sofort statt am Observer, wird der Vorher-Test rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/MonSparkline.test.ts
Doku: keine (nur Tests)

### T3 — R-2419 — Reihenfolgeunabhängige Tests in Overview und Alerts  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringOverview.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringOverview.firstload.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f96ede809 2026-12-10T02:11:08+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TUB-18 · MonitoringOverview.test.ts:104-106; MonitoringAlerts.test.ts:76 · Dedup-Key: ref:desktop-ui:monitoringoverview.test.ts:testaudit-2026-12-09-tub-18
Änderung: Der Skeleton-Test zieht aus `MonitoringOverview.test.ts` in die neue Datei `MonitoringOverview.firstload.test.ts` (eigenes Modul, `hasLoaded` startet frisch, der Hinweis auf die Reihenfolge entfällt; SPDX-Header). `MonitoringAlerts.test.ts` stellt die gemockten Regeln nach dem Leeren in `afterEach` wieder her. Gegenprobe: der Skeleton-Test läuft einzeln und mit `--sequence.shuffle` grün; ein Lauf der Alerts-Datei in umgekehrter Reihenfolge ist grün.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitoringOverview.test.ts src/components/monitoring/MonitoringOverview.firstload.test.ts src/components/monitoring/MonitoringAlerts.test.ts
Doku: keine (nur Tests)

### T4 — R-2364 — Fristen der neuen Lazy-Load-Tests  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.test.ts, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @73e609cf4 2026-12-10T02:37:37+01:00
Review: am Ende (Branch-Review)
Beweis: Abschlussprüfung 2026-12-10: die neuen `waitFor` ohne `timeout` haben nur 1 s (testing.md „Fristen“)
Änderung: `const WAIT = { timeout: 30_000 }` an jedes in T2 neue `waitFor` und `vi.setConfig({ testTimeout: 60_000 })` in beiden Dateien, wie `ServiceList.test.ts`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/MonSparkline.test.ts
Doku: keine (nur Tests)

## Entscheidungen
