<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-1 — Monitoring im Desktop-UI: Daten bleiben stehen, Bedienung sicher — Task-Ledger
Status: erledigt · Branch: feature/kern-desktopui-1 · Review: pro Task
Spec: docs/features/kern-desktopui-1.md (Roadmap R-1974, R-1975, R-1976, R-1977, R-2075, R-2076, R-2077, R-2078, R-2079, R-2080, R-2081, R-2082)
Heavy: none — nur UI unter apps/desktop/ui, hermetisch (jsdom); kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1974 — Vorlagen-Zuweisung erst nach Rückfrage entfernen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2b756b95d 2026-12-14T10:59:59+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T1.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIC-01 (MonitoringTab.svelte:144-157, 317-323) · Dedup-Key: bug:desktop-ui:monitoringtab.svelte:audit-2026-12-09-uic-01
Änderung: Das `×` der Vorlagen-Zuweisung öffnet eine Bestätigung, die nennt, dass Checks und Alarmregeln der Vorlage für den Server gelöscht werden; erst die Bestätigung ruft die Entfernung; der Knopf bekommt einen Namen und eine bedienbare Größe. Test: Klick ohne Bestätigung ruft die API nicht, mit Bestätigung genau einmal (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/tabs/MonitoringTab.test.ts
Doku: → T12

### T2 — R-1975 — Gescheiterter Status-Poll behält die letzten Checks  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringOverview.svelte, apps/desktop/ui/src/components/monitoring/MonitoringOverview.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7f8da19df 2026-12-14T11:06:46+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T2.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-01 (MonitoringOverview.svelte:170-174, pages/Monitoring.svelte:102-116, Ursache lib/stores/monitoring.ts:295-301) · Dedup-Key: bug:desktop-ui:monitoringoverview.svelte:audit-2026-12-09-uim-01
Änderung: Nach einem gescheiterten Poll bleiben `checks` (und die Auswahl) stehen, nur `error` wird gesetzt; vor dem ersten Erfolg bleibt der heutige Fehlerzustand. Die Übersicht zeigt den Fehler als Hinweis mit Wiederholen über den alten Daten statt sie abzubauen. Test: Store nach Erfolg + Fehler behält Checks; Übersicht zeigt Hinweis und Daten (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitoring.test.ts src/components/monitoring/MonitoringOverview.test.ts src/components/monitoring/MonitoringOverview.firstload.test.ts
Doku: → T12

### T3 — R-2075 — Alerts, Log, Vorlagen: Laden und Ladefehler statt „Keine …“  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.svelte, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringLog.svelte, apps/desktop/ui/src/components/monitoring/MonitoringLog.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringTemplates.svelte, apps/desktop/ui/src/components/monitoring/MonitoringTemplates.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @4b8d00adb 2026-12-14T11:22:45+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T3.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-05 (MonitoringAlerts.svelte:39-40, MonitoringLog.svelte:18-19, MonitoringTemplates.svelte:43-44) · Dedup-Key: bug:desktop-ui:monitoringalerts.svelte:audit-2026-12-09-uim-05
Änderung: Der Store führt je Liste (Regeln, Log, Vorlagen) geladen/Fehler; die drei Ansichten zeigen „Lädt …“ vor der ersten Antwort, einen Fehler mit Wiederholen nach einem Ladefehler und „Keine …“ nur bei leerer Antwort. Neue Testdatei `MonitoringTemplates.test.ts` mit SPDX-Header. Test je Ansicht: laden, Fehler, leer (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitoring.test.ts src/components/monitoring/MonitoringAlerts.test.ts src/components/monitoring/MonitoringLog.test.ts src/components/monitoring/MonitoringTemplates.test.ts
Doku: keine (kein dokumentiertes Verhalten betroffen; Eintrag in T12)
Abhängt von: T2

### T4 — R-1976 — Kosten-Karte lädt nur bei neuem Server neu  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/card/MonCosts.svelte, apps/desktop/ui/src/components/monitoring/card/MonCosts.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @1935bee6a 2026-12-14T11:12:48+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T4.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-02 (ServerObjectsPage.svelte:88,484-486, MonCosts.svelte:44-59) · Dedup-Key: bug:desktop-ui:serverobjectspage.svelte:audit-2026-12-09-uim-02
Änderung: Die Kosten-Karte hängt nur an der Server-ID, nicht an jeder Emission des Objekt-Stores; aufgeklappt bleibt aufgeklappt, geladene Kosten bleiben stehen. Test: zwei Emissionen mit derselben Server-ID lösen keinen zweiten Abruf aus und lassen die Karte offen; ein Serverwechsel lädt neu (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/card/MonCosts.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts
Doku: keine (Eintrag in T12)

### T5 — R-1977 — Heartbeat, Sparklines, Detailgrafik: nicht mit jedem Poll leeren und neu laden  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.svelte, apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.test.ts, apps/desktop/ui/src/components/monitoring/MonServerGrid.svelte, apps/desktop/ui/src/components/monitoring/MonServerGrid.test.ts, apps/desktop/ui/src/components/monitoring/MonSparkline.svelte, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts, apps/desktop/ui/src/components/monitoring/section/ExpandChart.svelte, apps/desktop/ui/src/components/monitoring/section/ExpandChart.test.ts, apps/desktop/ui/src/components/monitoring/MonServerDashboard.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/lib/charts.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @c76328914 2026-12-14T11:46:55+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T5.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-03 (MonHeartbeatBar.svelte:28-48, MonServerGrid.svelte:64-66, ServerObjectsPage.svelte:313, MonServerDashboard.svelte:379, MonSparkline.svelte:34-58, ExpandChart.svelte:33-59) · Dedup-Key: bug:desktop-ui:monheartbeatbar.svelte:audit-2026-12-09-uim-03
Änderung: Die Grafiken laden nur bei neuer Check-ID oder neuem Zeitraum oder wenn ihre Daten älter als ihr Raster sind, und zeigen bis zur Antwort die alten Punkte; ein Generationszähler je Komponente verwirft späte Antworten (auch in der Heartbeat-Leiste). Zehn Dateien, weil dasselbe Muster in sechs Komponenten steckt. Neue Testdatei `ExpandChart.test.ts` mit SPDX-Header. Test: ein Poll mit unveränderten Eingaben ruft keine Metriken ab und behält die Punkte; eine späte Antwort überschreibt keine neuere (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/MonServerGrid.test.ts src/components/monitoring/MonSparkline.test.ts src/components/monitoring/section/ExpandChart.test.ts src/components/monitoring/MonServerDashboard.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts
Doku: keine (Eintrag in T12)
Abhängt von: T4

### T6 — R-2076 — Alert-Log nennt Check, Server und Regel; Regelliste zeigt den Server-Bezug  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringLog.svelte, apps/desktop/ui/src/components/monitoring/MonitoringLog.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.svelte, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @b1e3339d8 2026-12-14T11:58:55+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T6.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-06 (MonitoringLog.svelte:21-30, MonitoringAlerts.svelte:45-51) · Dedup-Key: bug:desktop-ui:monitoringlog.svelte:audit-2026-12-09-uim-06
Änderung: Jede Log-Zeile löst `checkId` und `alertRuleId` über die geladenen Checks, Server und Regeln auf und zeigt Check, Server und Regel (unbekannte als gekürzte ID); jede Regel zeigt, ob sie global, an einem Server oder aus einer Vorlage gilt. Keine API-Änderung. Test: Zeile mit bekannten und unbekannten IDs, Regel mit und ohne Server (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitoringLog.test.ts src/components/monitoring/MonitoringAlerts.test.ts src/lib/i18n/i18n.test.ts
Doku: keine (Eintrag in T12)
Abhängt von: T3

### T7 — R-2077 — Compose-Gruppen behalten offen/zu über Polls  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/section/SecDocker.svelte, apps/desktop/ui/src/components/monitoring/section/SecDocker.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2d3b9ef51 2026-12-14T12:06:12+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T7.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-07 (SecDocker.svelte:262-268) · Dedup-Key: bug:desktop-ui:secdocker.svelte:audit-2026-12-09-uim-07
Änderung: Der Offen-Zustand jeder Compose-Gruppe liegt in einem Zustand je Gruppenname (wie bei R-1918), der Ausgangswert gilt nur beim ersten Erscheinen. Test: Gruppe zuklappen, neue Daten reichen, sie bleibt zu (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/section/SecDocker.test.ts
Doku: keine (Eintrag in T12)

### T8 — R-2078, R-2082 — Check-Zeile: Umschalter gesperrt, Tastatur und Screenreader  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/section/MonCheckLine.svelte, apps/desktop/ui/src/components/monitoring/section/MonCheckLine.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.svelte, apps/desktop/ui/src/components/monitoring/MonitoringAlerts.test.ts, apps/desktop/ui/src/components/monitoring/MonCheckLine.template.test.ts, apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/monitoring/card/ModuleCard.test.ts, apps/desktop/e2e/test/specs/monitoring-server-page.live.js
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7ef8e4a75 2026-12-14T12:50:36+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T8.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-08 (MonCheckLine.svelte:85-88, MonitoringAlerts.svelte:53-58), UIM-12 (MonCheckLine.svelte:81-83,112-120) · Dedup-Key: bug:desktop-ui:moncheckline.svelte:audit-2026-12-09-uim-08, bug:desktop-ui:moncheckline.svelte:audit-2026-12-09-uim-12
Änderung: Ein Umschalter ist gesperrt, bis die Antwort von `/toggle` da ist (Check-Zeile und Regelliste). Die Zeile wird ein eigener Knopf für das Aufklappen neben den Aktionsknöpfen (keine verschachtelten Knöpfe), mit `aria-expanded`, Enter und Leertaste; der Statuspunkt bekommt einen Namen. Test: Doppelklick ruft `/toggle` einmal; Leertaste klappt auf, `aria-expanded` folgt; Statuspunkt hat einen Namen (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/section/MonCheckLine.test.ts src/components/monitoring/MonCheckLine.edit.test.ts src/components/monitoring/MonCheckLine.run.test.ts src/components/monitoring/MonCheckLine.template.test.ts src/components/monitoring/MonitoringAlerts.test.ts src/styles/tokens.test.ts src/components/monitoring/card/ModuleCard.test.ts src/components/monitoring/section/SecBackups.test.ts src/components/monitoring/section/SecDocker.test.ts src/components/monitoring/section/SecForecast.test.ts src/components/monitoring/section/SecHeartbeat.test.ts src/components/monitoring/section/SecLive.test.ts src/components/monitoring/section/SecServices.test.ts src/components/monitoring/section/SecSmart.test.ts src/components/monitoring/section/SecSystem.test.ts src/components/monitoring/section/SecZfs.test.ts
Doku: keine (Eintrag in T12)
Abhängt von: T6

### T9 — R-2079 — Einheit und Achse je Reihe  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonCurrentValues.svelte, apps/desktop/ui/src/components/monitoring/MonCurrentValues.test.ts, apps/desktop/ui/src/components/monitoring/MonChart.svelte, apps/desktop/ui/src/components/monitoring/MonChart.test.ts, apps/desktop/ui/src/lib/models/monitoring.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @38b1616a7 2026-12-14T12:20:27+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T9.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-09 (MonCurrentValues.svelte:25,35, MonChart.svelte:93-94,115,121) · Dedup-Key: bug:desktop-ui:moncurrentvalues.svelte:audit-2026-12-09-uim-09
Änderung: Einheit und Achsenbereich kommen aus der Reihe (Metrikname bzw. ihre Einheit), nicht aus dem Check-Typ: eine Temperatur zeigt °C auf einer Achse nach ihren Werten, ein Prozentwert bleibt 0–100. Neue Testdateien mit SPDX-Header. Test: Temperaturreihe zeigt °C und keine feste 100-Grenze; Prozentreihe bleibt 0–100 (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonCurrentValues.test.ts src/components/monitoring/MonChart.test.ts src/lib/models/monitoring.test.ts
Doku: keine (Eintrag in T12)

### T10 — R-2080 — Fehlende SMART-Temperatur als „—“  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/section/SecSmart.svelte, apps/desktop/ui/src/components/monitoring/section/SecSmart.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @eae975fcf 2026-12-14T12:13:21+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T10.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-10 (SecSmart.svelte:31-38,101,110,131) · Dedup-Key: bug:desktop-ui:secsmart.svelte:audit-2026-12-09-uim-10
Änderung: Ohne Temperaturwert zeigt die Platte „—“ statt „0°C“ und lässt „max“ weg; 0 °C als echter Wert bleibt sichtbar. Test: Platte ohne Temperatur, mit 0 und mit Wert (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/section/SecSmart.test.ts
Doku: keine (Eintrag in T12)

### T11 — R-2081 — Statusleiste nach Zeit, mit Lücken und Textersatz  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonStatusTimeline.svelte, apps/desktop/ui/src/components/monitoring/MonStatusTimeline.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.svelte, apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.test.ts, apps/desktop/ui/src/components/monitoring/section/ExpandChart.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @472101d1c 2026-12-14T12:33:53+01:00
Review: approve (.ah-out/review/kern-desktopui-1/T11.verdict.json)
Beweis: Projekt-Audit 2026-12-09 UIM-11 (MonStatusTimeline.svelte:31-52,55-66) · Dedup-Key: bug:desktop-ui:monstatustimeline.svelte:audit-2026-12-09-uim-11
Änderung: Jeder Abschnitt ist so breit wie sein Zeitanteil am Fenster; eine Lücke ohne Stichprobe (länger als das erwartete Intervall) wird ein neutraler Abschnitt; jeder Abschnitt trägt Zustand und Zeitraum als Text (`aria-label`/`title`), die Leiste eine Beschreibung. Neue Testdatei mit SPDX-Header. Test: ungleich verteilte Stichproben ergeben zeitproportionale Breiten, eine Lücke erscheint, Abschnitte haben Text (erst rot).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonStatusTimeline.test.ts src/lib/i18n/i18n.test.ts src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/section/ExpandChart.test.ts
Doku: → T12

### T12 — Doku und Changelog  [x]
Komponente: scripts · Dateien: changelog.d/kern-desktopui-1.md, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @8f216593f 2026-12-14T12:53:16+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `docs/admin/monitoring.html` DE+EN, wo sich sichtbares Verhalten ändert (Rückfrage beim Entfernen einer Vorlage, Fehlerhinweis über alten Daten, Statusleiste nach Zeit); Changelog-Fragment umlautfrei; Seiten per set-files.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html DE+EN · changelog.d/kern-desktopui-1.md
Task-Review: am Ende

## Entscheidungen
- 2026-12-14 T5: Raster je Zeitraum aus apps/monitoring period_map (1h 1 min, 6h 5 min, 24h 15 min, 7d 1 h) als METRICS_RASTER_MS in lib/charts.ts; jede Grafik lädt in diesem Takt neu und behält bis zur Antwort ihre Punkte, ein Wechsel auf einen anderen Check leert sie (fremde Punkte wären irreführend). Der Raster-Reload setzt bei verdecktem Fenster (wie der Seiten-Poll) und außerhalb des sichtbaren Bereichs aus, der nächste Takt holt nach; die Sparkline beobachtet dafür weiter. Eine Antwort ohne Kurve leert die Sparkline wie beim ersten Laden. Die Seiten bleiben unverändert: die Ursache war die Prop-Abhängigkeit am ganzen Check-Objekt.
- 2026-12-14 T6: Die Log-Ansicht lädt die Regeln, die Regelliste die Vorlagen nach, wenn sie noch nicht geladen sind; ohne sie fiele der Name auf die gekürzte ID zurück. Neue Texte (Regel, Vorlage, Alle Server) über das Wörterbuch, daher i18n.test.ts im Verify.
- 2026-12-14 T7: Offen/zu je Compose-Gruppe (Schlüssel Check-ID und Projekt) in einem nicht-reaktiven Objekt: der erste Zustand gilt beim ersten Erscheinen (offen bei warn/crit), danach nur das Toggle des Nutzers; eine später kritische Gruppe öffnet sich nicht von selbst (wie R-1918).
- 2026-12-14 T10: Abweichung vom Task-Text: 0 °C gilt als keine Messung und zeigt „—“. Der Agent sendet temp_c immer (0, wenn smartctl nichts meldet, smart.go), der Checker liest 0 ebenso (smart.py, Metrik nur bei temp_c > 0); eine echte Anzeige von 0 °C kommt bei laufenden Platten nicht vor. Den Wire-Vertrag (Pointer/None) zu ändern wäre eine API-Frage an Kevin und nicht nötig.
- 2026-12-14 T9: Die Einheit kommt aus dem Metriknamen (metricUnit in lib/models/monitoring.ts: _percent/_pct/_capacity_ → %, _temp → °C, _ms → ms, _seconds → s); je Einheit eine eigene Skala, die zweite und jede weitere mit Achse rechts, nur % fest 0–100. checkTypeUnit und isPercentCheck sind danach ohne Aufrufer, bleiben aber stehen: sie sind in monitoring.test.ts getestet, und das Löschen der Tests müsste der Plan ankündigen (Roadmap-Zeile).
- 2026-12-14 T11: Das erwartete Intervall ist der kleinste Abstand zweier Stichproben (die Historie trägt kein Intervall); das Fenster reicht von der ersten bis eine Intervalllänge nach der letzten Stichprobe, ein Abstand über dem Doppelten wird ein grauer Abschnitt „Keine Daten“, gleiche Nachbarn werden zusammengelegt. Leiste role=list mit Namen, Abschnitte role=listitem mit Zustand und Zeitraum; neue Texte über das Wörterbuch, daher i18n.test.ts im Verify.
- 2026-12-14 T11: Die Leiste spannt den angefragten Zeitraum bis jetzt (Prop `period`, Uhr als Prop `now`); fehlende Stichproben vorn und hinten werden Lücken, weniger als ein Schritt am Rand gilt als Rasterversatz. ExpandChart reicht den Zeitraum der gezeigten Daten weiter, nicht den gerade gewählten, damit die Leiste bis zur Antwort im alten Fenster bleibt.
- 2026-12-14 T8: Der Aufklapp-Knopf liegt absolut unter dem Zeileninhalt, die Aktionsknöpfe darüber daneben (keine verschachtelten Knöpfe); Enter und Leertaste kommen nativ vom Knopf. Der Umschalter ist bis zur Antwort gesperrt, in der Zeile über einen Zustand, in der Regelliste je Regel über ein SvelteSet. Die Aktionen erscheinen über `:focus-within` statt `:focus-visible` der Zeile. Knöpfe und Elemente mit `title` in der Zeile sind positioniert und liegen damit über dem Aufklapp-Knopf (Klick und Tooltip bleiben ihre, in Chromium mit Gegenprobe geprüft); ein Klick auf sie klappt nicht auf. Der Live-Spec klickt den Aufklapp-Knopf.
