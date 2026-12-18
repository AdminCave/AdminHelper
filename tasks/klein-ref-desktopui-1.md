<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ref-desktopui-1 — Kleines im Desktop-UI, Teil 1 — Task-Ledger
Status: erledigt · Branch: feature/klein-ref-desktopui-1 · Review: pro Task
Spec: docs/features/klein-ref-desktopui-1.md (Roadmap R-2065, R-2083, R-2084, R-2187, R-2188, R-2189, R-2191, R-2193, R-2194, R-2195, R-2197)
Heavy: none — nur UI unter apps/desktop/ui, hermetisch (jsdom); kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2065, R-2191 — Ein Zeit-Helfer für Zeitstempel ohne Zone, Zukunft als „gerade eben“  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/utils/timestamp.ts, apps/desktop/ui/src/lib/utils/timestamp.test.ts, apps/desktop/ui/src/lib/utils/timeAgo.ts, apps/desktop/ui/src/lib/utils/timeAgo.test.ts, apps/desktop/ui/src/lib/models/monitoring.ts, apps/desktop/ui/src/lib/models/maintenance.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitoringText.ts, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/monitoring/MaintenanceModal.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a90a5d52b 2026-12-10T14:09:55+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T1.verdict.json)
Änderung: `parseServerTime(iso)` (UTC, wenn keine Zone; `Z`, `+hh:mm`, `+hhmm` bleiben) ersetzt die sechs Kopien; `timeAgo` zeigt einen Zeitstempel in der Zukunft als `timeAgo.justNow`. Test: `+00:00`, ohne Zone, ungültig, Zukunft. Gegenprobe: Helfer wieder auf `endsWith('Z')`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/utils/timestamp.test.ts src/lib/utils/timeAgo.test.ts src/lib/models
Doku: keine (Eintrag in T8)

### T2 — R-2187, R-2188 — Antworten prüfen, Timeout macht den Ausgang sichtbar  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/request.ts, apps/desktop/ui/src/lib/api/request.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @c73faa4e2 2026-12-10T14:18:29+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T2.verdict.json)
Änderung: Ein Schreibaufruf (`POST/PUT/PATCH/DELETE`), der den Timeout erreicht, wirft einen Fehler „Ergebnis unbekannt, Liste neu laden“, die späte Antwort wird verworfen; die Listen-Leser (`fetchStatus` & Co.) prüfen `Array.isArray` einheitlich in einem Helfer statt je Stelle. Test: Timeout bei GET und POST, falsche Form → leere Liste. Gegenprobe je Zweig.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/api/request.test.ts src/lib/stores/monitoring.test.ts
Doku: keine (Eintrag in T8)

### T3 — R-2189 — Gekappte Objektliste wird gemeldet  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/monitoring.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @06ac87e5d 2026-12-10T14:32:00+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T3.verdict.json)
Änderung: `objectsCapped` (Seitengrenze erreicht) neben den Seitenkonstanten im Modell; der Store führt `truncated`, die Server-Seite zeigt dann einen Hinweis (neuer i18n-Schlüssel DE+EN). Die Signatur von `fetchObjects` bleibt (acht Testdateien mocken sie mit Array). Gegenprobe je Zweig.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorObjects.test.ts src/lib/stores/monitorObjects.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts src/lib/api/monitoring.test.ts
Doku: keine (Eintrag in T8)

### T4 — R-2193, R-2195 — Refresh pausiert bei verborgenem Fenster, runCheck-Timer, loadDiscovery-Reihenfolge  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.lifecycle.test.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @11bd947bb 2026-12-10T14:41:03+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T4.verdict.json)
Änderung: Der 30-s-Tick überspringt, solange `document.hidden`, und lädt beim Sichtbarwerden einmal nach; `runCheck` setzt den Nachlade-Timer nur bei aktivem Monitoring; `loadDiscovery` trägt eine Generation je Server wie `statusGen`, `requestScan` zählt sie hoch. Test je Punkt, Gegenprobe je Punkt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitoring.lifecycle.test.ts src/lib/stores/monitoring.test.ts
Doku: keine (Eintrag in T8)

### T5 — R-2194 — Benachrichtigungsseite: Mitgliedschaft über Set statt includes  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/pages/Notifications.svelte, apps/desktop/ui/src/pages/Notifications.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @78d1fe9b6 2026-12-10T14:49:58+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T5.verdict.json)
Änderung: `fresh`, `picked` und die Zählungen nutzen `SvelteSet`/`Map` statt `includes` in Schleifen; Verhalten gleich, Virtualisierung nicht Teil (Spec). Test: 500 Zeilen mit 500 gewählten rendern ohne Zeitüberschreitung und Auswahl/Zähler stimmen. Gegenprobe: die Ableitung auf `includes` zurück, der Test bleibt bei Zählung rot nur bei falscher Menge; Laufzeit wird nicht behauptet.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/pages/Notifications.test.ts
Doku: keine (Eintrag in T8)

### T6 — R-2197 — Massenaktionen: ein Reload statt je Element  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connections.ts, apps/desktop/ui/src/lib/stores/connections.server.test.ts, apps/desktop/ui/src/pages/Connections.svelte, apps/desktop/ui/src/pages/Connections.test.ts, apps/desktop/ui/src/lib/stores/connections.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @9591280c7 2026-12-10T15:07:16+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T6.verdict.json)
Änderung: `upsertMany`/`removeMany` schreiben je Element und laden danach genau einmal neu; `retag` und `deleteChecked` nutzen sie. Local/Sync-Modus bleibt ein `saveAll`. Test: 5 Elemente → 5 Schreibaufrufe, 1 Reload. Gegenprobe: Schleife über `upsert`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/connections.server.test.ts src/lib/stores/connections.test.ts src/pages/Connections.test.ts
Doku: keine (Eintrag in T8)

### T7 — R-2084 — Test: Poll erzeugt keine neuen Objekte; Tests für drei Komponenten ohne Datei  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/MonSummaryCards.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringLog.test.ts, apps/desktop/ui/src/components/monitoring/MonServerListItem.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @d777ac645 2026-12-10T15:29:22+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T7.verdict.json)
Änderung: Test der Fehlerklasse: ein zweiter Poll mit gleichen Objekten ändert Liste, Auswahl und geöffnete Gruppen nicht; dazu je ein Testfile für drei der Komponenten ohne Test (Auswahl beim Bauen, die mit dem größten Verhaltensanteil). Gegenprobe je Test.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring
Doku: keine (Eintrag in T8)

### T8 — Changelog-Fragment  [x]
Komponente: desktop-ui · Dateien: changelog.d/klein-ref-desktopui-1.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f37facc72 2026-12-10T15:35:56+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `### Fixed`/`### Changed`-Einträge für die Tasks T1–T7, umlautfrei (ae/oe/ue), nach `changelog.d/README.md`.
Verify: python3 scripts/release/changelog-assemble.py --check
Doku: changelog.d/klein-ref-desktopui-1.md
Task-Review: am Ende

### T9 — R-2187 — Restliche Listen-Leser über asList (Abschlussprüfung)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, changelog.d/klein-ref-desktopui-1.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @ca0218704 2026-12-10T16:00:39+01:00
Review: approve (.ah-out/review/klein-ref-desktopui-1/T9.verdict.json)
Änderung: `loadMonitoring`, `loadFindings`, `loadAlerts` und `loadAlertLog` führen die Antwort über `asList`, wie T2 es für servers/maintenance/templates tat; eine falsch geformte Antwort ergibt eine leere Liste statt eines Absturzes in `.map`. Test je Leser mit Gegenprobe. Changelog: Zeitstempel-Eintrag auf den wahren Fehler (Offset `+00:00` ergab ein ungültiges Datum, Zukunft erschien als "nie") korrigiert.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitoring.test.ts
Doku: changelog.d/klein-ref-desktopui-1.md

## Entscheidungen
- 2026-12-10 (Session, T6): `deleteChecked` löscht die RDP-Passwörter erst nach `removeMany`. Scheitert ein Request mitten in der Liste, bleiben die Keyring-Einträge der schon gelöschten Verbindungen stehen (vorher je Element direkt nach dem Remove). Bewusster Kompromiss, der Reload zeigt den wahren Stand; Nit des Prüfers.
- 2026-12-10 (Session): R-2206, R-2190 und R-2074 fahren nicht mit, Gründe in der Spec („Zurückgestellt“).
- Kevin-Bereich (2026-12-10, Session): R-2083 (Ausnahme-Dialog lädt nur den Server des Ankers) fährt nicht mit: die Zählung "betrifft N Objekte" aller Geltungen stünde nicht mehr sofort da, das ändert sichtbares Verhalten. Zeile in `klein-tests-skripte-2`. R-2189: `fetchObjects` behält seine Signatur, der Store leitet die Kappung aus der Länge ab.
