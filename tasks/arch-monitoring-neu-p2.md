<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-monitoring-neu-p2 — Task-Ledger
Status: erledigt · Branch: feature/arch-monitoring-neu-p2 · Review: pro Task
Spec: docs/features/arch-monitoring-neu-p2.md (Roadmap R-1560)
Heavy: linux-full — Monitoring-Migration (`monitor_states.object_values`), erweiterte Monitoring-API hinter dem Server-Proxy und eine neue Desktop-Journey; dazu vor dem Merge die Live-Spec auf der warmen Desktop-VM mit Screenshots hell und dunkel für Kevin (T13); kein Gateway-, PKI-, Agent-, FRP- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Stand `origin/main@b51e961fe`, Alembic-Kopf `c8e0a2b4d6f8`. P2a der Monitoring-Neuordnung (ADR 0004 §2, §3.1, §5,
§15; Zuschnitt Kevin 2026-11-30 in der Spec). Gebaut wird die neue Server-Seite mit Kennzahlen und Attributen je
Objekt, dazu eine Schublade, die nur liest.

Invariante über alle Tasks: Status, Grund, Dämpfung und Benachrichtigung jedes Checks und Objekts bleiben Bit für Bit
die heutigen. Kennzahlen sind Anzeige. `/status`, `MonitorStateOut` und die alte Server-Seite bleiben unverändert.

Regeln für den Bau:
- Neue Quelldateien bekommen den SPDX-Header (`reuse annotate --copyright "Kevin Stenzel" --license
  GPL-3.0-or-later <datei>`).
- Produktcode importiert nichts aus `src/mockups/` (`isolation.test.ts`). Bausteine werden portiert, das Mockup
  bleibt unverändert.
- Postgres-Tests (`tests/test_migrations_smoke.py`) laufen ohne Postgres in `DATABASE_URL` als test-skip. T1 fährt
  sie zusätzlich gegen die Test-DB des Worktrees und nennt die Summary-Zeile im Commit-Body.
- Risikopfade (`alembic/versions/*`, `app/schemas.py`, `apps/desktop/ui/src/lib/api/types.ts`): `security` je Task
  dazu.
- Alembic-Kopf: vor jedem Push `origin/main` hereinmergen und `scripts/dev/overlap.sh` fahren. Wer als Zweiter auf
  `c8e0a2b4d6f8` aufsetzt, hängt seine Revision um.
- Belegte Fehler außerhalb des Auftrags werden Roadmap-Zeilen (`roadmap.py add`).

### T1 — Spalte `monitor_states.object_values` mit Migration (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/models.py, apps/monitoring/alembic/versions/d0f2a4c6e8b0_object_values.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @93d1a644f 2026-11-30T11:46:34+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T1.verdict.json)
Änderung:
- `MonitorState.object_values` (`models.py:189`): Text, NULL erlaubt, nicht in `to_dict`.
- Revision `d0f2a4c6e8b0` (SPDX) nach `c8e0a2b4d6f8`: fügt nur die Spalte an und nimmt sie zurück.
- Tests: Upgrade und Downgrade in `test_migrations_smoke.py`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_models_timestamps.py tests/test_object_state.py
Doku: → T14

### T2 — Item-Format `metrics`/`attributes` lesen und je Lauf ablegen (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/objects.py, apps/monitoring/tests/test_object_state.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @171413f24 2026-11-30T11:50:57+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T2.verdict.json)
Änderung:
- `_entry` (`objects.py:114`) liest `metrics` (höchstens 4) und `attributes` (höchstens 8), Format wie in der Spec.
  - Es kappt `key` auf 40 Zeichen, `unit` auf 12, Textwerte auf 200.
  - Zahlen nur endlich, `status` nur aus `SEVERITY`, `below` nur als bool.
  - Ein ungültiger Eintrag fällt einzeln weg und macht das Ergebnis nicht unvollständig.
- `apply_objects` (`:163`) schreibt bei jedem Ergebnis `state.object_values`.
  - Inhalt: JSON `{object_key: {"metrics", "attributes"}}` nur der Objekte mit Werten, sonst NULL.
  - Über 256 KiB je Check fallen die Werte weg, mit Log-Warnung.
  - Zustand, Dämpfung und Log-Zeilen bleiben unverändert. Ein unverändertes Objekt kostet weiter kein UPDATE an
    `monitor_object_state`.
- Tests:
  - Kappen und Wegfallen je Feld; ein ungültiger Eintrag macht nichts unvollständig.
  - Werte des letzten Ergebnisses; NULL ohne Werte.
  - Obergrenze.
  - Rückfall-Objekt ohne Werte.
  - Ein Objekt ohne Statuswechsel schreibt keine Zeile in `monitor_object_state`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_object_state.py tests/test_check_engine.py tests/test_agent_report.py
Doku: → T14
Abhängt von: T1

### T3 — Objekt-API: Kennzahlen, Attribute und Verlauf je Objekt (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/objects.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/tests/test_response_shapes.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @dc663e3e9 2026-11-30T11:57:06+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T3.verdict.json)
Änderung:
- `GET /objects` liest `MonitorState.object_values` in der bestehenden Abfrage mit, einmal je Check der Seite. Jeder
  Eintrag bekommt `metrics` und `attributes`, leere Listen ohne Werte. Unlesbares JSON gibt leere Listen, keinen 500.
- Neu `GET /objects/history?check_id=&key=&days=`:
  - `days` 1–90, Default 30; `require_internal`.
  - Statuswechsel des Objekts aus `monitor_status_log`, neueste zuerst, höchstens 500: `[{at, oldStatus,
    newStatus}]`.
  - Ein unbekanntes Objekt liefert eine leere Liste.
- Schemas `ObjectMetricOut`, `ObjectAttributeOut`, `ObjectHistoryOut`; `MonitorObjectOut` (`schemas.py:530`) um die
  beiden Listen erweitert.
- OpenAPI-Snapshot neu.
- Tests:
  - Werte je Objekt; leere Listen; unlesbares JSON.
  - Verlauf mit Zeitraum, Grenze, Reihenfolge und fremdem Check.
  - Antwortform.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_objects_api.py tests/test_openapi_snapshot.py tests/test_response_shapes.py tests/test_openapi_integer_bounds.py
Doku: → T14
Abhängt von: T2

### T4 — Kennzahlen der Host-Objekte aus `agent_resources` (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/agent.py, apps/monitoring/tests/test_agent_resources_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @13a593ecc 2026-11-30T12:05:39+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T4.verdict.json)
Änderung:
- `_Grader.grade` (`agent.py:362`) merkt sich je bewerteter Größe Wert, Warn- und Kritisch-Schwelle und Einheit. Die
  Hysterese wirkt nur auf die Bewertung, gemerkt wird die eingestellte Schwelle.
- `_host_object` (`:584`) und `_resource_objects` (`:599`) geben mit, wobei jeder Wert nur erscheint, wenn der Agent
  ihn meldet:
  - `cpu`: `usage` %, `load` je CPU;
  - `memory`: `used` %, `swap` %;
  - `mount`: `used` %, `free` GB mit `below` bei `disk_free_gb`, `inodes` %; Attribute Dateisystem und Größe;
  - `sensor`: `temp` °C.
- Die Schwelle ist die, mit der bewertet wird, auch die Überschreibung je Mount und je Sensor. Ein ausgenommener
  Mount trägt Werte ohne Schwelle.
- Tests:
  - Kennzahlen und Schwellen je Objektart.
  - Überschreibung je Mount.
  - Fehlende Agent-Werte.
  - Hysterese ändert die gemeldete Schwelle nicht.
  - Status und Grund unverändert.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_resources_checker.py tests/test_agent_report.py tests/test_checker_messages.py
Doku: → T14
Abhängt von: T2

### T5 — Kennzahlen und Attribute: Platten (SMART) und Systemzustand (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/smart.py, apps/monitoring/app/checkers/system.py, apps/monitoring/tests/test_smart_checker.py, apps/monitoring/tests/test_system_state_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @3a2600195 2026-11-30T12:12:42+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T5.verdict.json)
Änderung:
- `_disk_object` (`smart.py:235`):
  - Kennzahlen, soweit gemeldet: `temp` °C mit den Temperatur-Schwellen der Klasse, `realloc`, `pending`, `hours`;
    bei NVMe/SSD `wear` %.
  - Attribute Modell, Seriennummer, Gerät, Kapazität.
- `_system_objects` (`system.py:95`):
  - `updates`: `pending`, `security` mit den Schwellen des Checks;
  - `reboot`: `required`;
  - `clock`: `offset` s mit Schwellen, Attribut Zeitquelle, wenn gemeldet.
- Tests: Kennzahlen je Fall (ATA, NVMe, ohne Werte), Schwellen; Status und Grund unverändert.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_smart_checker.py tests/test_system_state_checker.py tests/test_checker_messages.py
Doku: → T14
Abhängt von: T2

### T6 — Kennzahlen und Attribute: Pools, Container, Gast-Backups (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/plugins.py, apps/monitoring/tests/test_plugin_checkers.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @d1112b6f9 2026-11-30T12:23:53+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T6.verdict.json)
Änderung:
- `pool` (`plugins.py:441`): `used` % mit den Pool-Schwellen, `errors`; Attribute Zustand und Größe.
- `_container_object` (`:570`): `state`, `restarts` (wenn gemeldet); Attribute Image und Compose-Projekt.
- `_guest_object` (`:103`): `age` h mit warn/crit des Checks; Attribute VMID, Cluster, Knoten.
- Tests je Objektart, auch ohne Werte; Status und Grund unverändert.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_plugin_checkers.py tests/test_checker_messages.py
Doku: → T14
Abhängt von: T2

### T7 — Desktop: Typen und API-Aufrufe der Objekt-API (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/api/monitoring.ts, apps/desktop/ui/src/lib/api/monitoring.test.ts, apps/desktop/ui/src/lib/api/types.contract.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @821cd027a 2026-11-30T12:34:50+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T7.verdict.json)
Änderung:
- Neue Typen, im Contract-Test auf die Schemas des Monitoring-Snapshots abgebildet (`MAPPINGS` wächst
  entsprechend):
  - `MonitorObject`, `MonitorObjectMetric`, `MonitorObjectAttribute`, `MonitorObjectException`;
  - `MonitorObjectHistoryEvent`;
  - `MonitorCheckRules` mit `RuleConflict`, wenn nötig.
- `monitoringApi`:
  - `fetchObjects(serverId)`: Seiten zu 1000, bis eine Seite kürzer ist, höchstens zehn;
  - `fetchObjectHistory(checkId, key, days)`;
  - `fetchCheckRules(checkId)`.
- Tests: Pfade, Parameter-Kodierung (Schlüssel mit `/`), Seiten-Schleife und ihre Grenze.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/api/monitoring.test.ts src/lib/api/types.contract.test.ts
Doku: keine (interne Client-Typen; die API dokumentiert T14)
Abhängt von: T3

### T8 — Desktop: Objektmodell, Sortierung und Sitzungswahl (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f245b7608 2026-11-30T12:53:10+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T8.verdict.json)
Änderung:
- `models/monitorObjects.ts` (SPDX), portiert aus `mockups/monitoring-neu/grammar.ts`, `views/sorting.ts`,
  `views/lists.ts` und `views/servers.ts`:
  - Statusrang nach ADR §2 mit den Statuswerten des Servers;
  - feste Ordnung der Objektarten, Gruppen mit Problemen zuerst;
  - Sortierung nach Zustand oder Name; Probleme; Abdeckung; Kacheln (`cpu`, `memory`, `updates`, `reboot`);
  - Zählung für den Zustandsbalken;
  - Formatierung von Wert und Schwellen-Kontext;
  - i18n-Schlüssel je Kennzahl und Attribut, mit dem Server-Schlüssel als Rückfall.
- `stores/monitorObjects.ts` (SPDX):
  - Objekte des gewählten Servers, neu geladen mit der Auto-Aktualisierung der Übersicht;
  - Ladefehler als Zustand;
  - Sitzungswahl (im Speicher, nicht persistiert) für Server-Seite neu/bisherig, Sortierung der Serverliste und der
    Gruppen.
- Tests je Funktion, Store mit gestubbter API.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorObjects.test.ts src/lib/stores/monitorObjects.test.ts
Doku: → T14
Abhängt von: T7

### T9 — Desktop: Bausteine Kennzahl-Balken, Objektzeile, Statusbalken (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/Meter.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.svelte, apps/desktop/ui/src/components/monitoring/objects/StatusBar.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.test.ts, apps/desktop/ui/src/components/monitoring/objects/Meter.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/components/monitoring/objects/StatusBar.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @b4580a4ba 2026-11-30T13:08:09+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T9.verdict.json)
Änderung:
- Drei Komponenten (SPDX), portiert aus `Meter.svelte`, `ObjectRow.svelte` und `views/StatusBar.svelte` des
  Mockups, auf API-Typen und i18n:
  - Balken mit Warn- und Kritisch-Marke, `below`;
  - Objektzeile mit Zustand, Name, Grund, erster Kennzahl und Schwelle, Ausnahme-Marke, „seit“;
  - Statusbalken.
- `prefers-reduced-motion` schaltet die Animationen ab. Die CSS-Variablen kommen nur aus den Tokens
  (`tokens.test.ts`).
- Schlüssel DE und EN.
- Tests: Marken und Richtung, Text des Schwellen-Kontexts, Ausnahme-Marke, Tastatur.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects/ObjectRow.test.ts src/components/monitoring/objects/Meter.test.ts src/components/monitoring/objects/StatusBar.test.ts src/lib/models/monitorObjects.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T14
Abhängt von: T8

### T10 — Desktop: die neue Server-Seite (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/KindGroups.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/KindGroups.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @1842205e1 2026-11-30T13:27:04+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T10.verdict.json)
Änderung:
- `ServerObjectsPage` (SPDX), nach `views/ServerView.svelte` des Mockups:
  - Kopf mit Name, Identitätszeile aus den Server-Daten der heutigen Seite, Zustandsbalken und Abdeckung
    (überwacht · ausgeblendet · nicht erhoben);
  - Kacheln mit erster Kennzahl und Balken;
  - offene Probleme;
  - Lade- und Fehlerzustand.
- `KindGroups` (SPDX), nach `views/KindGroups.svelte`:
  - feste Ordnung, Gruppen mit Problemen zuerst;
  - geschlossen als Punkte, ab mehr als 42 Objekten ein Statusbalken;
  - Zeilen erst beim Öffnen gezeichnet, in Seiten zu 60 mit „N weitere anzeigen“;
  - Sortierung nach Zustand oder Name, Sitzungswahl aus T8.
- Eine Zeile öffnet die Schublade (Ereignis an die Seite).
- Tests: Ordnung, Lazy-Zeichnen, Seiten, Grenze 42, Sortierung, Kacheln, leerer Server, Ladefehler.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects/ServerObjectsPage.test.ts src/components/monitoring/objects/KindGroups.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T14
Abhängt von: T9

### T11 — Desktop: Schublade, nur lesend (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a5ccb0e47 2026-11-30T13:48:38+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T11.verdict.json)
Änderung:
- `ObjectDrawer` (SPDX), nach `ObjectDrawer.svelte` des Mockups. Abschnitte:
  - Identität und Attribute;
  - Kennzahlen mit Schwellen-Kontext und Balken;
  - Verlauf: `fetchObjectHistory`, 30 Tage, Statuswechsel mit Zeit;
  - Regeln: beim Modul-Check die wirksamen Regeln aus `fetchCheckRules` in Worten, mit Herkunft (Katalog, geändert);
    beim eingebauten Check die Schwellen der Kennzahlen;
  - Ausnahme aus `exception` (Quelle, Wirkung, Grund);
  - Rohdaten: Schlüssel, Check, zuletzt geprüft.
- Kein Bearbeiten, keine Fernaktion.
- Escape schließt, der Fokus kehrt zur Zeile zurück. Lade- und Fehlerzustand je Abschnitt.
- Einbau in `ServerObjectsPage`.
- Tests: jeder Abschnitt, Modul- und eingebauter Check, Fehler je Abschnitt, Fokus, Escape; keine Schaltfläche, die
  schreibt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects/ObjectDrawer.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T14
Abhängt von: T10

### T12 — Desktop: Einbau in die Übersicht mit Umschalter, sortierbarer Serverliste und Handy-Ansicht (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringOverview.svelte, apps/desktop/ui/src/components/monitoring/MonServerList.svelte, apps/desktop/ui/src/lib/models/monitoring.ts, apps/desktop/ui/src/lib/models/monitoring.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringOverview.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @715e7a3b7 2026-11-30T14:15:47+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T12.verdict.json)
Änderung:
- In der Listen-Ansicht zeigt der Hauptbereich (`MonitoringOverview.svelte:169`) standardmäßig `ServerObjectsPage`.
- Der Umschalter „Bisherige Ansicht“ zeigt `MonServerDashboard`, Wahl für die Sitzung (T8).
- `MonServerList` sortiert nach Zustand oder Name, Sitzungswahl. Dafür bekommt
  `groupChecksByServerWithSummary` einen Sortier-Parameter; der heutige Default bleibt.
- Bis 760 px wird die Serverliste eine Schublade mit Knopf.
- Die Kachel-Ansicht (`grid`) bleibt unverändert.
- Bestehende Tests, die die alte Seite erwarten, wählen „bisherig“. Ihre Prüfungen bleiben, nichts wird gelöscht.
- Neue Tests: Standard neu, Umschalter, Sortierung der Serverliste, schmale Ansicht.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitoringOverview.test.ts src/lib/models/monitoring.test.ts src/components/monitoring/MonServerDashboard.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T14
Abhängt von: T11

### T13 — Desktop-E2E: Live-Spec der neuen Server-Seite mit Screenshots (R-1560)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-objects.live.js, apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/e2e/test/specs/monitoring-services.live.js, apps/desktop/e2e/test/specs/monitoring-check.live.js, scripts/tests/desktop_e2e_monitoring.sh, apps/desktop/e2e/test/lib/monitoring-live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped @9d29d2e0d 2026-11-30T15:24:22+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T13.verdict.json)
Änderung:
- Neue Spec (SPDX) gegen den Stack aus `desktop_e2e_monitoring.sh` mit dem Agenten und dem Fixture-Server der
  bestehenden Specs:
  - Server-Seite neu als Standard;
  - Kacheln mit Kennzahl, Gruppen öffnen, „weitere anzeigen“;
  - Schublade mit Attributen, Kennzahlen, Verlauf und Regeln; Escape;
  - Umschalter zur bisherigen Ansicht und zurück;
  - Serverliste nach Name.
  - Je Schritt ein Bild hell und dunkel unter `.ah-out/screenshots/`.
- Die bestehenden Specs, die die alte Server-Seite öffnen, schalten vorher auf „Bisherige Ansicht“. Ihre Prüfungen
  bleiben.
- Läuft auf der warmen Desktop-VM (`Heavy:`). Die Bilder gehen an Kevin.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: → T14
Abhängt von: T12

### T15 — Monitoring: Verlauf des Ersatz-Objekts eines Checks (R-1560)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/objects.py, apps/monitoring/app/history.py, apps/monitoring/tests/test_objects_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @dec3a8254 2026-11-30T15:27:39+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T15.verdict.json)
Änderung:
- Fund beim Schreiben von T14: `GET /objects/history` liest nur die Zeilen mit dem `object_key` des Objekts. Das
  Ersatz-Objekt eines Checks ohne eigene Objekte (`<server>/check/<check>`, Art `check`) schreibt keine: seine
  Wechsel sind die Zeilen des Checks (`object_key` NULL, `app.objects._apply_fallback`). Die Schublade zeigt bei
  jedem solchen Check „Kein Statuswechsel“.
- Für ein Objekt der Art `check` liest die Route die Zeilen des Checks. Die aus dem Alert-Log übernommenen Zeilen
  eines Wechsels (eine je gemeldeter Regel) zählen einmal wie in den Ereignissen der Server-Seite; die Regel zieht
  aus `server_events` in einen gemeinsamen Helfer.
- Test zuerst rot; der Docstring der Route bleibt (OpenAPI-Snapshot unverändert).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_objects_api.py tests/test_status_history.py tests/test_openapi_snapshot.py
Doku: → T14
Abhängt von: T3

### T14 — Doku DE+EN und CHANGELOG-Fragment (R-1560)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/arch-monitoring-neu-p2.md, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @2e553e18a 2026-11-30T15:53:48+01:00
Review: am Ende (nur Doku, Branch-Review)
Task-Review: am Ende
Änderung:
- **Admin-Doku**, Abschnitt „Server-Seite“ (`#server-seite`):
  - die neue Seite mit Kacheln, Problemen und Gruppen;
  - Kennzahlen mit Schwelle;
  - Schublade nur lesend;
  - Sortierung, Umschalter „Bisherige Ansicht“ bis P2c, Handy.
- **Entwickler-Doku:** Item-Format `metrics`/`attributes`, Spalte `object_values`, `GET /objects` (neue Felder),
  `GET /objects/history`.
- **Fragment** umlautfrei.
- Lokal `doc-smoke` fahren.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/arch-monitoring-neu-p2.md

### T16 — Desktop: Zeilen der neuen Server-Seite nach Check und Schlüssel (R-1560)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.test.ts, apps/desktop/ui/src/components/monitoring/objects/KindGroups.svelte, apps/desktop/ui/src/components/monitoring/objects/KindGroups.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @bbb98e956 2026-11-30T16:26:03+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2/T16.verdict.json)
Änderung:
- Fund der Abschlussprüfung: der Objekt-Schlüssel `<server>/<kind>/<id>` trägt keine Check-ID. Zwei Checks derselben
  Art auf einem Server liefern Objekte mit gleichem `key`; Kacheln, Probleme und Gruppen keyen ihr `each` danach
  (Svelte `each_key_duplicate`), Auswahl und Schublade suchen danach (falsches Objekt). Dazu kann das Offset-Paging
  von `fetchObjects` (sortiert nach Zustand) eine Zeile doppelt liefern.
- Eine Zeile heißt im Modell nach Check und Schlüssel (`objectId`); `each`, Auswahl und Schublade nehmen sie, die
  Zeile reicht sie an die Seite. Der Store behält je Zeile einen Eintrag (den späteren). `data-key` bleibt der
  Schlüssel (Live-Spec).
- Test zuerst rot: zwei Objekte mit gleichem `key` aus verschiedenen Checks. Zehn Dateien: ein Fund, der durch Modell,
  Store und die drei Bausteine geht.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorObjects.test.ts src/lib/stores/monitorObjects.test.ts src/components/monitoring/objects/ObjectRow.test.ts src/components/monitoring/objects/KindGroups.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts
Doku: keine (Zeilenidentität im Client, kein dokumentiertes Verhalten)
Abhängt von: T11

## Entscheidungen
- Kevin 2026-11-30: P2 in sechs Schritte, UI zuerst. Dieses Ledger ist P2a. P2b bis P2f bekommen eigene Zeilen und
  Ledger (Spec, Abschnitt Zuschnitt).
- Kevin 2026-11-30: Die neue Server-Seite ist Standard. Der Umschalter „Bisherige Ansicht“ gilt bis zur Parität
  (P2c), die Wahl für die Sitzung.
- Kevin 2026-11-30: R-1826 fährt mit dem Ausnahme-Dialog (P2b), nicht hier.
- Plan 2026-11-30: Die Werte liegen in `monitor_states.object_values`. Das ist eine additive Spalte ohne Umschreibung
  gespeicherter Daten, wie bei P1, P1b und P1d. Nicht gewählt:
  - `details`: ginge mit jedem `/status` an jeden Desktop.
  - `monitor_object_state`: ein UPDATE je Objekt und Lauf, gegen ADR §5.
  - Trade-off 1 der Spec.
- T2 2026-11-30: `_entry` liest nur die ersten 4 Kennzahlen und 8 Attribute; ein schlechter Eintrag darunter belegt
  seinen Platz (Arbeit begrenzt bei Agent-Daten). Ein schon vergebener `key` fällt weg (die UI unterscheidet nach
  ihm), ein ungültiges optionales Feld (`unit`, `warn`, `crit`, `below`, `status`) fällt allein weg, die Kennzahl
  bleibt. Ganzzahlen nur bis 2^53 (JavaScript zeigt größere nicht genau), `bool` ist keine Zahl, leere Textwerte fallen
  weg.
- T3 2026-11-30: `GET /objects` lässt die Werte weg, solange ein Skip den Check anhält: das Objekt zeigt dann „nicht
  erhoben“, Werte des eingefrorenen Ergebnisses passten nicht dazu (wie Status und Grund, ADR 0004 §12.2). Eine
  Kennzahl trägt alle sieben Felder, ein ungesetztes als `null` (ein fester Typ im Desktop). Der Verlauf nimmt jede
  Zeile des Objekts unabhängig von `origin`; bei gleicher Zeit kommt die zuletzt geschriebene zuerst (`id`).
- T4 2026-11-30: Eine Kennzahl der Host-Objekte zeigt den bewerteten Wert mit den eingestellten Schwellen (nicht den
  von der Hysterese verschobenen) und seinen Status; ohne Bewertung den gemeldeten Wert ohne Schwellen (Prozent über
  dem Frei-Tor, ausgenommener Mount, Last im Container). `free` trägt das Tor als `warn` mit `below`, ohne eigenen
  Status (es bewertet nicht selbst); Tor 0 zeigt keine Schwelle. `swap` nur bewertet: ein Host ohne Swap-Gerät meldet
  0 %. Ein vom Agenten ausgelassener Wert, der als 0 bewertet wird, ist keine Kennzahl. Zwei Sensoren eines Namens
  zeigen den schlechteren Wert, bei gleicher Stufe den höheren. Einheiten setzt der Checker; Attribute eines Mounts
  sind `fstype` und `size` („<n> GB“).
- T5 2026-11-30: Platten und Systemzustand zeigen nur, was der Agent meldet (Spec: „Eine Kennzahl, deren Wert der
  Agent nicht meldet, fehlt“). Der Agent sendet keine Kapazität, keinen Zeitversatz, keine Zeitquelle und keine
  Zahl aller Updates: es fehlen also das Attribut Kapazität, `offset`, die Zeitquelle und `pending`; die Uhr zeigt
  `synced`, der Neustart `required`, je „yes“/„no“ (die UI übersetzt sie, T9). Sicherheitsupdates tragen `warn` 1
  (`_SECURITY_UPDATES_WARN`, dieselbe Konstante bewertet). `temp` und `hours` nur über 0 (smartctl ohne Wert meldet
  0); ATA zeigt `realloc`/`pending`, NVMe `wear`, eine SATA-SSD keinen `wear` (der Agent liest ihn nur für NVMe),
  ein anderes Protokoll nur `temp`/`hours`. Der Temperaturstatus folgt der ganzzahligen Bewertung, der Wert bleibt
  der gemeldete. Ausgenommene Platten und abgeschaltete Punkte zeigen den Wert ohne Schwelle und Status, schlafende
  Platten keine Werte.
- T6 2026-11-30: Ein Pool zeigt `used` mit den Pool-Schwellen und dem Status derselben `>=`-Stufe; ein nicht als
  Zahl gesendeter Füllstand (als 0 bewertet) ist keine Kennzahl. `errors` ist die Summe der read-, write- und
  checksum-Zähler der gemeldeten vdevs (`warn` 1, Status wie die vdev-Bewertung), nur wenn `zpool status` die Details
  gab (Scrub oder vdev-Fehler): ohne beides sendet der Agent einen Pool wie einen unlesbaren. Fehler des letzten Scrubs
  bewerten den Pool weiter selbst, zählen aber nicht in `errors` (eine andere Größe als die Gerätezähler). Attribute
  `health` und `size` (Text des Agenten). Ein Gast zeigt `age` in ganzen Stunden wie die Meldung, 0 für eine Zeit vor
  der Server-Uhr, mit `warn` = `max_backup_age_hours` (der Check kennt kein crit); ohne Backup keine Kennzahl;
  ausgenommen oder nicht laufend das Alter ohne Schwelle und Status. Attribute `vmid` und `cluster`, kein Knoten: der
  Agent meldet ihn je Gast nicht. Ein Container zeigt `state` und `restarts` ohne Schwelle und Status (bewertet werden
  Zustand, Exit-Code, Policy und Health zusammen bzw. der Anstieg des Zählers), ausgenommen ebenso; Attribute `image`
  und `compose_project`.
- T7 2026-11-30: `fetchObjects` hängt die Seiten in Server-Reihenfolge an und bricht bei der ersten kürzeren Seite
  ab; eine scheiternde Seite lässt den ganzen Abruf scheitern (keine halbe Objektliste). `MonitorCheckRule` und
  `MonitorRuleOverride` stehen als freie Form in `EXEMPT` des Contract-Tests: `CheckRulesOut` beschreibt `catalog`,
  `effective` und `overrides` nur als `dict`; `RuleConflict` und die übrigen Antworten sind abgebildet (`MAPPINGS`
  75 → 82).
- T8 2026-11-30: Ausgeblendet ist ein Objekt mit Ausnahme außer `no_notify` (wie `_EXCLUDED_LAST`): es zählt
  weder in Probleme, Balken noch Kacheln und steht in jeder Liste am Ende; „nicht melden“ bewertet weiter und behält
  seinen Platz. Ein unbekannter Status rangiert wie kritisch (`app.objects._rank`) und zählt im Balken als kritisch.
  Der schlechteste Zustand einer Gruppe ist der ihres schlechtesten bewerteten Objekts (`not_collected` zählt mit,
  wie im Mockup), „ok“, wenn alle ausgeblendet sind; Gleichstand nach der festen Artenfolge, unbekannte Arten
  danach alphabetisch. Labels kommen aus ausgeschriebenen Maps (Wächter „no unused keys“) mit Rückfall auf den
  Server-Schlüssel, solange kein Wörterbucheintrag besteht (die Einträge zieht T9 nach). Der Store lädt erst nach
  dem ersten Status-Load der Übersicht und dann bei jeder neuen `checks`-Identität oder Serverwahl; die Sortierung
  der Serverliste selbst baut T12 (`groupChecksByServerWithSummary`).
- T9 2026-11-30: Skala, „seit“ und Ausnahme-Marke sind reine Funktionen im Modell (`meterOf`, `sinceText`,
  `badSinceText`, `exceptionMark`), damit Zeile und Schublade (T11) dieselben Texte zeigen; deshalb nimmt T9 das Modell,
  seinen Test und einen eigenen Test des Statusbalkens in `Dateien:` und `Verify:` auf. Eine Prozent-Kennzahl läuft bis
  100, jede andere bis 125 % des größten Werts aus Wert und Marken (Mockup); die getönte Zone zeigt die schlechte
  Seite, bei `below` links. Die Zeile ist ein `<button>` (Tab, Enter, Leertaste); ein unbekannter Status sieht aus
  wie der, als der er rangiert. Die Objektart `mount` heißt „Mount“, weil „Dateisystem“ schon das Attribut `fstype`
  beschriftet.
- T10 2026-11-30: Bis zum Host-Objekt aus P2e kommt die Identitätszeile aus den Server-Daten der Übersicht
  (Hostname, wenn er vom Namen abweicht, und Plattform). Die Gruppe ohne Server (`__none`) hat keine Objekte: die
  Seite wird für sie nicht gezeigt, das regelt T12. Gruppen sind native `<details>`; ihr Zustand und „Alle
  aufklappen“ gelten für den Server, auf dem sie gesetzt wurden (`{#key}` beim Serverwechsel). Die Auswahl hält die
  Seite, damit T11 die Schublade daran hängt; eine Kachel wählt wie eine Zeile.
- T11 2026-11-30: Die Schublade ist nicht modal (`aria-modal="false"`): die Seite bleibt bedienbar, eine andere Zeile
  tauscht die Schublade (`{#key}` je Objekt, frischer Verlauf), z-index 40 unter den Dialogen (50). Den Fokus gibt die
  Seite an das Element zurück, dessen Klick sie geöffnet hat (Klick-Capture auf `[data-key]`; Kacheln tragen jetzt
  `data-key`), denn die Zeile meldet nur ihren Schlüssel. Ob Katalog-Regeln geladen werden, entscheidet die Seite aus
  `$monitoring.checks` (`moduleId` und `checkType` `probe`, wie die Route); kommen die Checks erst später, lädt die
  Schublade die Regeln dann nach. Regeln stehen in Katalog-Reihenfolge mit Herkunft Katalog, geändert (Override mit
  Teilen) oder abgeschaltet (`enabled` false, durchgestrichen); ein eingefrorener Check zeigt `effective` als „eigene“.
  Konflikte zeigt erst P2d. Verschwindet das Objekt beim Aktualisieren, schließt die Schublade.
- T12 2026-11-30: Die neue Seite braucht einen Server: die Gruppe ohne Server (`__none`) und keine Auswahl zeigen
  weiter `MonServerDashboard`, ohne Umschalter. Die Handy-Schublade ist reines CSS (bis 760 px; `visibility` hält die
  geschlossene Liste nach dem Hinausgleiten aus der Tab-Reihenfolge) statt `MediaQuery` und `inert` wie im Mockup:
  so braucht jsdom kein `matchMedia`, und die Breite selbst prüft die Live-Spec (T13). Öffnen setzt den Fokus auf den
  gezeigten Server, Schließen (Escape, Hintergrund, Wahl) gibt ihn an den Knopf zurück. Escape nimmt die offene Liste
  vor der Objekt-Schublade: der Fenster-Listener der Übersicht ist zuerst registriert und setzt `preventDefault`.
  „Mit Problemen“ zählt Server mit schlechtestem Zustand unknown, warning oder critical; pending zählt nicht.
- T15 2026-11-30: Fund beim Schreiben der Doku (T14), als eigene Task gebaut statt als Roadmap-Zeile: ohne ihn zeigt
  die Schublade der neuen Seite bei jedem Check ohne eigene Objekte „Kein Statuswechsel“. Die Art steht im
  `MonitorObjectState` (`check`, `FALLBACK_KIND`); ein Schlüssel ohne Zustand liest wie bisher nach Schlüssel. Vor dem
  Filtern der Alert-Log-Wiederholungen liest die Route höchstens `HISTORY_MAX * 5` Zeilen, wie `server_events` mit
  `EVENT_LIMIT * 5`.
