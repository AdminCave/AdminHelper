<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-monitoring-neu-p2c — Task-Ledger
Status: erledigt · Branch: feature/arch-monitoring-neu-p2c · Review: pro Task
Spec: docs/features/arch-monitoring-neu-p2c.md (Roadmap R-1886, R-1534, R-1535, R-1536, R-1537, R-1538, R-1544)
Heavy: linux-full — Monitoring-Migration (`monitor_exceptions.cluster`), geänderter Push-Bewertungspfad, erweiterte Ausnahme-API hinter dem Server-Proxy und geänderte Desktop-Journeys; dazu vor dem Merge die Live-Specs auf der warmen Desktop-VM mit Screenshots hell und dunkel (T14); kein Gateway-, PKI-, Agent-, FRP- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Stand `origin/main@f7e54e4a5`, Alembic-Kopf `d5f7a9c1e3b6`. P2c der Monitoring-Neuordnung (ADR 0004 §3, §3.1, §7,
§13; Zuschnitt Kevin 2026-11-30): Reiter Objekte, neun Querschnitte, Detailblöcke der Schublade, Cluster-Ausnahme für
Backups, „Verbinden“ auf der Serverseite; danach fällt die alte Server-Ansicht nach der Paritätsliste der Spec.

Invarianten über alle Tasks: Die Oberfläche bewertet nie selbst (Status, Grund und Schwellen kommen vom Server).
Nicht Gemessenes heißt „nicht erhoben“. Jede bestehende Ausnahme wirkt wie heute.

Regeln für den Bau:
- Neue Quelldateien bekommen den SPDX-Header (`reuse annotate --copyright "Kevin Stenzel" --license
  GPL-3.0-or-later <datei>`).
- Produktcode importiert nichts aus `src/mockups/` (`isolation.test.ts`); das Mockup bleibt unverändert.
- Bis T13 bleibt die alte Ansicht lauffähig: T3 bis T12 bauen neben ihr, nicht auf ihr.
- Risikopfade (`alembic/versions/*`, `app/schemas.py`, `app/routers/agent.py`, `ui/src/lib/api/types.ts`): `security`
  je Task dazu.
- `tests/test_migrations_smoke.py` läuft ohne Postgres als test-skip: T2 fährt es zusätzlich gegen die Test-DB des
  Worktrees und nennt die Summary-Zeile im Commit-Body.
- Alembic-Kopf: vor jedem Push `origin/main` hereinmergen; wer als Zweiter auf `d5f7a9c1e3b6` aufsetzt, hängt um.
- `feature/klein-nachlese-35` (R-2074, R-2437) ändert dieselben E2E-Specs wie T14; alle anderen Dateien sind frei.
- Belegte Fehler außerhalb des Auftrags werden Roadmap-Zeilen (`roadmap.py add`).

### T1 — Checker: letztes Backup und nicht bewertete Gäste im Ergebnis (R-1534, R-1536)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/plugins.py, apps/monitoring/tests/test_plugin_checkers.py, apps/monitoring/app/routers/checks.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_plugin_checkers.py tests/test_catalog_proxmox.py tests/test_catalog_backup.py) @59d30e550 2026-12-25T09:08:44+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T1.verdict.json)
Änderung:
- `ProxmoxBackupChecker` gibt je Gast in `_details.vms` zusätzlich `lastBackupTs` aus (Unix-Sekunden oder `null`).
- Ausgenommene und gestoppte Gäste stehen neu in `_details.unrated` mit denselben Feldern und `reason` (`excluded`,
  `stopped`), nicht in `vms`: ein Desktop bis 0.48.x läse dort einen unbekannten Zustand als „ok“.
- Metriken `proxmox_backup_excluded` und `proxmox_backup_stopped`; Status, Meldung und die drei vorhandenen Metriken
  bleiben gleich.
- Tests: beide Gründe, Gast ohne Backup, Status unverändert gegenüber heute.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_plugin_checkers.py tests/test_catalog_proxmox.py tests/test_catalog_backup.py
Doku: → T15

### T2 — Geltung Cluster für Backup-Ausnahmen: Migration, API, Bewertung (R-1535)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/models.py, apps/monitoring/alembic/versions/e7a9c1d3f5b8_exception_cluster.py, apps/monitoring/app/schemas.py, apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/routers/objects.py, apps/monitoring/tests/test_migrations_smoke.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 23 test-skips (-- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_exception_scope.py tests/test_exceptions_api.py tests/test_agent_report.py tests/test_objects_api.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_plugin_checkers.py tests/test_openapi_snapshot.py tests/test_openapi_integer_bounds.py tests/test_response_shapes.py tests/test_module_boundaries.py) @36467b275 2026-12-25T09:32:54+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T2.verdict.json)
Änderung:
- Spalte `cluster` (nullable) in `monitor_exceptions`; Downgrade löscht erst die Zeilen dieser Geltung, dann die
  Spalte.
- `scope_kind = "cluster"` mit `scope_value` = Cluster-Name, `object_kind = "guest-backup"` und `object_pattern`; nur
  Wirkung `no_rating`, ohne Wertbindung und Bedingung, sonst 422. Rang nach Tag, vor „alle“ (ADR 0004 §7).
- Der Push-Pfad lädt zu den Ausnahmen des Checks die seines Clusters aus dem Report (`cluster_name`); ohne Namen
  greift keine. Zählung, `covers`, „kein Objekt mehr“ und Prüfhinweis lesen das Attribut `cluster` der Objekte.
- Anlegen, Ändern und Beenden bewerten jeden betroffenen `proxmox_backup`-Check neu; scheitert einer, laufen die
  übrigen weiter.
- Mehr als acht Dateien, weil Schema, Bewertung und API nur zusammen einen stimmigen Stand ergeben.
- Tests: zwei Knoten eines Clusters, anderer Cluster mit gleicher VMID, neuer Knoten nach dem Anlegen, Report ohne
  Cluster-Name, Aufheben, Upgrade und Downgrade.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_exception_scope.py tests/test_exceptions_api.py tests/test_agent_report.py tests/test_objects_api.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_plugin_checkers.py tests/test_openapi_snapshot.py tests/test_openapi_integer_bounds.py tests/test_response_shapes.py tests/test_module_boundaries.py
Doku: → T15
Abhängt von: T1

### T3 — Desktop: Cluster im Ausnahme-Dialog und in „Ausgeblendet“, Ausnahme-Knopf (R-1535, R-1538)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringHidden.svelte, apps/desktop/ui/src/components/monitoring/MonitoringHidden.test.ts, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.svelte, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorExceptions.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/objects/ExceptionButton.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/api/types.contract.test.ts src/lib/api/monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @e679ea353 2026-12-25T09:56:44+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T3.verdict.json)
Änderung:
- `MonitorExceptionScope` kennt `cluster`; `covers()` und die Anzeige folgen dem Server.
- Für ein Backup-Objekt mit Cluster ist „ganzer Cluster“ die Vorgabe; der Dialog nennt vor dem Speichern die
  betroffenen Server. Ohne Cluster bleibt die Objekt-Ausnahme.
- `ExceptionButton`: nur für Admins; an einem bewerteten Objekt „Ausnahme hinzufügen“ (öffnet den Dialog), an einem
  ausgenommenen „aufheben“ mit Rückfrage; bei einer Einstellung des Checks oder der Vorlage der Verweis dorthin.
- Der Dialog nennt das Wartungsfenster als Weg für „vorübergehend nicht melden“.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorExceptions.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/objects/ExceptionButton.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/api/types.contract.test.ts src/lib/api/monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T2

### T4 — Desktop: Bestand über alle Server und Reiter „Objekte“ (R-1886, R-1538)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitorFleet.ts, apps/desktop/ui/src/lib/stores/monitorFleet.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetTable.svelte, apps/desktop/ui/src/components/monitoring/fleet/FleetTable.test.ts, apps/desktop/ui/src/components/monitoring/fleet/ObjectsView.svelte, apps/desktop/ui/src/components/monitoring/fleet/ObjectsView.test.ts, apps/desktop/ui/src/pages/Monitoring.svelte, apps/desktop/ui/src/pages/Monitoring.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetFrame.svelte, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.svelte, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.svelte, apps/desktop/ui/src/components/monitoring/objects/StatusBadge.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/monitorFleet.test.ts src/components/monitoring/fleet src/pages/Monitoring.test.ts src/lib/stores/monitoring.test.ts src/lib/stores/monitoring.lifecycle.test.ts src/lib/models/monitorObjects.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts src/lib/stores/monitorObjects.test.ts src/lib/models/monitorExceptions.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/objects) @0a0a48192 2026-12-25T10:29:35+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T4.verdict.json)
Änderung:
- `monitorFleet`: lädt alle Objekte seitenweise, nur solange ein Reiter ihn braucht, mit dem Refresh der Seite; eine
  veraltete Antwort zählt nicht; Fehler und erreichte Grenze sind sichtbar.
- `FleetTable`: Sortieren per Spaltenkopf (zweiter Klick dreht, `aria-sort`), leere Werte in beiden Richtungen hinten,
  Ausgeblendete am Ende, „N weitere anzeigen“, Zeilenklick und Tastatur, Wahl gilt für die Sitzung, scrollt im Kasten.
- Reiter „Objekte“ mit den Filtern der Spec, Zähler, 200 Zeilen, Schublade und `ExceptionButton`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitorFleet.test.ts src/components/monitoring/fleet src/pages/Monitoring.test.ts src/lib/stores/monitoring.test.ts src/lib/stores/monitoring.lifecycle.test.ts src/lib/models/monitorObjects.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts src/lib/stores/monitorObjects.test.ts src/lib/models/monitorExceptions.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/objects
Doku: → T15
Abhängt von: T3

### T5 — Desktop: Reiter „Querschnitte“ mit Platten, Pools, Mounts, Container, Dienste (R-1886, R-1537, R-1538)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorCross.ts, apps/desktop/ui/src/lib/models/monitorCross.test.ts, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/models/checkDetails.test.ts, apps/desktop/ui/src/components/monitoring/fleet/CrossView.svelte, apps/desktop/ui/src/components/monitoring/fleet/CrossView.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/pages/Monitoring.svelte, apps/desktop/ui/src/pages/Monitoring.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetTable.svelte, apps/desktop/ui/src/components/monitoring/fleet/ObjectsView.svelte, apps/desktop/ui/src/lib/i18n/i18n.test.ts, apps/desktop/ui/src/lib/stores/monitorFleet.test.ts, apps/desktop/ui/src/lib/stores/monitorFleet.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorCross.test.ts src/lib/models/checkDetails.test.ts src/components/monitoring/fleet src/lib/stores/monitorFleet.test.ts src/lib/stores/monitorObjects.test.ts src/pages/Monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @9a77a6a67 2026-12-25T10:57:54+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T5.verdict.json)
Änderung:
- Rahmen mit Umschalter der Sichten (Wahl gilt für die Sitzung), 150 Zeilen, erste Spalte Zustand mit Grund und
  „seit“ bzw. Ausnahme, dann höchstens vier Kennzahlen mit Schwelle.
- Platten: Temperatur, defekte Sektoren bzw. Verschleiß, Laufzeit; der Leser der SMART-Details liest dazu
  `reported_uncorrect`, `udma_crc_errors`, `media_errors`, `smart_passed` (Anzeige in T8).
- Pools: Belegung, Fehler, Zustand. Mounts: Belegung, frei, Inodes, Prognose. Container: Zustand, Neustarts, Projekt.
  Dienste: nur nicht laufende und ausgenommene.
- `ExceptionButton` in Platten, Mounts, Container und Diensten; ein Pool hat keine Objekt-Ausnahme.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorCross.test.ts src/lib/models/checkDetails.test.ts src/components/monitoring/fleet src/lib/stores/monitorFleet.test.ts src/lib/stores/monitorObjects.test.ts src/pages/Monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T4

### T6 — Desktop: Querschnitt Backups (R-1534, R-1535, R-1536)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorCross.ts, apps/desktop/ui/src/lib/models/monitorCross.test.ts, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/models/checkDetails.test.ts, apps/desktop/ui/src/components/monitoring/fleet/BackupsCross.svelte, apps/desktop/ui/src/components/monitoring/fleet/BackupsCross.test.ts, apps/desktop/ui/src/components/monitoring/fleet/CrossView.svelte, apps/desktop/ui/src/components/monitoring/cross/BackupsView.svelte, apps/desktop/ui/src/components/monitoring/cross/BackupsView.test.ts, apps/desktop/ui/src/pages/Monitoring.svelte, apps/desktop/ui/src/pages/Monitoring.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/models/monitorBackups.ts, apps/desktop/ui/src/lib/models/monitorBackups.test.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetTable.svelte, apps/desktop/ui/src/lib/stores/monitorFleet.ts, apps/desktop/ui/src/lib/stores/monitorFleet.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/i18n/i18n.test.ts, apps/desktop/ui/src/components/monitoring/fleet/CrossView.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorCross.test.ts src/lib/models/checkDetails.test.ts src/lib/models/monitorBackups.test.ts src/lib/stores/monitorFleet.test.ts src/components/monitoring/fleet src/pages/Monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @4d26d48c9 2026-12-25T11:33:50+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T6.verdict.json)
Änderung:
- Je Cluster und VMID eine Zeile mit dem schlechtesten Zustand der Knoten und der Liste der meldenden Server; ohne
  Cluster je Objekt eine Zeile.
- Zeit des letzten Backups (absolut und relativ), Größe, Ziel, Prüfung; Zusammenfassung ok, veraltet, fehlt,
  ausgenommen, gestoppt als Filter; Gruppen nach Cluster bzw. Server, Probleme zuerst.
- Ausgenommene grau mit „Ausnahme“, gestoppte mit „gestoppt, nicht bewertet“; `ExceptionButton` je Zeile.
- Ein Server ohne `unrated` (Monitoring vor diesem Stand) zeigt dieselben Zeilen aus den Objekten, ohne Zeitangabe.
- Der Reiter „Backups“ entfällt.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorCross.test.ts src/lib/models/checkDetails.test.ts src/lib/models/monitorBackups.test.ts src/lib/stores/monitorFleet.test.ts src/components/monitoring/fleet src/pages/Monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T3, T5
Test-Löschung: apps/desktop/ui/src/components/monitoring/cross/BackupsView.test.ts::* — die Ansicht entfällt; ersetzt durch BackupsCross.test.ts und monitorCross.test.ts im selben Commit

### T7 — Desktop: Querschnitte Zertifikate, Domains, Updates (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorCross.ts, apps/desktop/ui/src/lib/models/monitorCross.test.ts, apps/desktop/ui/src/components/monitoring/fleet/CrossView.svelte, apps/desktop/ui/src/components/monitoring/fleet/CrossView.test.ts, apps/desktop/ui/src/components/monitoring/cross/CertsView.svelte, apps/desktop/ui/src/components/monitoring/cross/CertsView.test.ts, apps/desktop/ui/src/components/monitoring/cross/UpdatesView.svelte, apps/desktop/ui/src/components/monitoring/cross/UpdatesView.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/pages/Monitoring.svelte, apps/desktop/ui/src/pages/Monitoring.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/models/monitorExpiry.ts, apps/desktop/ui/src/lib/models/monitorExpiry.test.ts, apps/desktop/ui/src/lib/models/monitorUpdates.ts, apps/desktop/ui/src/lib/models/monitorUpdates.test.ts, apps/desktop/ui/src/lib/models/monitoringText.ts, apps/desktop/ui/src/lib/models/monitoringText.test.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, apps/desktop/ui/src/components/monitoring/fleet/UpdatesCross.svelte, apps/desktop/ui/src/components/monitoring/fleet/UpdatesCross.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorCross.test.ts src/lib/models/monitorExpiry.test.ts src/lib/models/monitorUpdates.test.ts src/lib/models/monitoringText.test.ts src/components/monitoring/fleet src/components/monitoring/cross src/pages/Monitoring.test.ts src/lib/stores/monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @b1139e591 2026-12-25T12:01:18+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T7.verdict.json)
Änderung:
- Zertifikate (HTTP, `tls`, Zertifikatsdateien der Module) und Domains (`rdap`): Zustand vom Objekt des Checks; Ablauf,
  Resttage, Aussteller und Name aus seinen Details.
- Updates: Sicherheitsupdates, ausstehende Pakete, Neustart nötig, Stand der Paketliste je Server.
- Die Reiter „Zertifikate“ und „Updates“ entfallen; `FindingsView` und `CrossTable` bleiben.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorCross.test.ts src/lib/models/monitorExpiry.test.ts src/lib/models/monitorUpdates.test.ts src/lib/models/monitoringText.test.ts src/components/monitoring/fleet src/components/monitoring/cross src/pages/Monitoring.test.ts src/lib/stores/monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T5
Test-Löschung: apps/desktop/ui/src/components/monitoring/cross/CertsView.test.ts::* — die Ansicht entfällt; ersetzt durch monitorExpiry.test.ts, monitorCross.test.ts und CrossView.test.ts im selben Commit; apps/desktop/ui/src/components/monitoring/cross/UpdatesView.test.ts::* — die Ansicht entfällt; ersetzt durch monitorUpdates.test.ts und UpdatesCross.test.ts im selben Commit; apps/desktop/ui/src/lib/models/monitoringText.test.ts::expiryLevel (concept §5) — die Funktion entfällt mit CertsView, die Oberfläche stuft den Ablauf nicht mehr selbst ein; apps/desktop/ui/src/pages/Monitoring.test.ts::switches to the certificate and update tabs through the store — die Reiter entfallen; ersetzt durch „switches to the findings through the store, without a tab for a cross view“; apps/desktop/ui/src/pages/Monitoring.test.ts::gives the %s tab the checks, the servers and the server link — die Reiter entfallen; ersetzt durch CrossView.test.ts und UpdatesCross.test.ts

### T8 — Desktop: Detailblöcke SMART, Pool, Backup (R-1886, R-1537, R-1536)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/detail/SmartDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/PoolDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/BackupDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/detail.test.ts, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/models/checkDetails.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/objects src/lib/models/checkDetails.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @f5faa5e22 2026-12-25T12:18:54+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T8.verdict.json)
Änderung:
- SMART: Urteil des Laufwerks, Temperatur mit Schwellen, Laufzeit; HDD und SSD defekte, wartende und nicht
  korrigierbare Sektoren und CRC-Fehler; NVMe Reserve, Verschleiß, Media-Errors, kritische Warnungen im Klartext.
- Pool: Zustand, Belegung, vdevs mit Fehlerzählern, letzter Scrub. Backup: letztes Backup, Größe, Ziel, Prüfung,
  Auftrag, letzter Fehler.
- Die Zuordnung läuft über das Attribut des Objekts (Gerät, Pool-Name, VMID); ohne Treffer steht „nicht erhoben“.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/models/checkDetails.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T5

### T9 — Desktop: Detailblöcke Prozesse, Container, Pakete, Prognose, Regeln, Diagramm (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/detail/ProcessDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/ContainerDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/PackagesDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/ForecastDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/RulesDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/detail.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/__fixtures__/ChartStub.svelte, apps/desktop/ui/src/components/monitoring/fleet/CrossView.svelte, apps/desktop/ui/src/components/monitoring/fleet/FleetFrame.svelte, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/models/checkDetails.test.ts, apps/desktop/ui/src/lib/models/monitorCross.ts, apps/desktop/ui/src/lib/models/monitorCross.test.ts, apps/desktop/ui/src/lib/models/monitorBackups.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/objects src/components/monitoring/section/ExpandChart.test.ts src/components/monitoring/fleet src/lib/models/checkDetails.test.ts src/lib/models/monitorCross.test.ts src/lib/models/monitorBackups.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @0975925c7 2026-12-25T12:52:46+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T9.verdict.json)
Änderung:
- CPU und Speicher: Prozesse mit dem höchsten Verbrauch. Container: Compose-Projekt und -Dienst, Abbild, Ports,
  Neustarts. Updates: ausstehende Pakete. Mount: Prognose des Vorhersage-Checks desselben Servers.
- Modul-Check: Werte und Zustand seiner Regeln mit Klartext, ausgenommene markiert.
- Diagramm des Checks über `ExpandChart`, erst beim Aufklappen geladen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/components/monitoring/section/ExpandChart.test.ts src/components/monitoring/fleet src/lib/models/checkDetails.test.ts src/lib/models/monitorCross.test.ts src/lib/models/monitorBackups.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T8

### T16 — Monitoring: Ein Problem, das kein Objekt trägt, steht als Objekt des Checks da (R-1886)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/objects.py, apps/monitoring/app/checkers/system.py, apps/monitoring/app/routers/objects.py, apps/monitoring/tests/test_object_state.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_system_state_checker.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/app/checkers/smart.py, apps/monitoring/app/checkers/agent.py, apps/monitoring/tests/test_smart_checker.py, apps/monitoring/tests/test_agent_resources_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_object_state.py tests/test_objects_api.py tests/test_system_state_checker.py tests/test_smart_checker.py tests/test_agent_resources_checker.py tests/test_check_engine.py tests/test_module_boundaries.py tests/test_openapi_snapshot.py) @62b3642c3 2026-12-25T13:41:07+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T16.verdict.json)
Änderung:
- Ist ein Ergebnis schlecht und keines seiner Objekte so schlecht wie der Check (Docker-Daemon nicht erreichbar,
  Proxmox- oder ZFS-Abfrage gescheitert, kein Block im Report), steht das Objekt der Art `check` neben den übrigen, bis ein Ergebnis
  es nicht mehr braucht. Die Erholungsphase allein legt keines an, ein stehendes erholt sich mit dem Check.
- Ein Checker nennt mit `rest` den Teil seines Problems, den kein Objekt trägt: `system_state` die OOM-Kills, auch neben
  einem offenen Neustart, `agent_resources` das Load-Gate des Agents.
- Mit `kept` nennt er Objekte, deren letzten Stand er weiter zählt, ohne sie zu messen (SMART: eine schlafende Platte):
  ihr Problem steht nur an ihnen.
- Der Verlauf eines solchen Objekts sind die Wechsel des Checks, seit es dasteht.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_object_state.py tests/test_objects_api.py tests/test_system_state_checker.py tests/test_smart_checker.py tests/test_agent_resources_checker.py tests/test_check_engine.py tests/test_module_boundaries.py tests/test_openapi_snapshot.py
Doku: → T15

### T10 — Desktop: Aktionen am Check in der Schublade (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/CheckActions.svelte, apps/desktop/ui/src/components/monitoring/objects/CheckActions.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/objects src/components/monitoring/card/CredentialDialog.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @450c963bb 2026-12-25T13:58:53+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T10.verdict.json)
Änderung:
- Ein- und Ausschalten (mit der Sperre gegen Doppelklicks aus `MonCheckLine`), Auf Vorlage zurücksetzen mit Rückfrage,
  Hinweis auf abweichende Felder, Zugangsdaten eines Moduls (`CredentialDialog`); Bearbeiten und Jetzt prüfen bleiben.
- Nur für Admins; die Fälle aus `MonCheckLine.{edit,run,template}.test.ts` gelten hier weiter.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/components/monitoring/card/CredentialDialog.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T9

### T11 — Desktop: Verlauf und alle Dienste auf der Serverseite (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/objects src/components/monitoring/HistoryPanel.test.ts src/components/monitoring/section/ServiceList.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @a8e3904e5 2026-12-25T14:11:16+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T11.verdict.json)
Änderung:
- Abschnitt „Verlauf“ mit `HistoryPanel` (Latenz aus den Netzwerk-Checks), erst beim Aufklappen geladen, und
  Aktion „Alle Dienste“ mit `ServiceList` im Dialog, der sich vor dem Sprung ins Journal schließt.
- Die Schublade des Check-Objekts von `system_state` (T16) nennt die wegen Speichermangel beendeten Prozesse.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/components/monitoring/HistoryPanel.test.ts src/components/monitoring/section/ServiceList.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T16

### T12 — Desktop: „Verbinden“ auf der Serverseite (R-1544)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerConnect.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerConnect.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/objects src/lib/stores/connectFlow.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @0e77eac55 2026-12-25T14:28:07+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T12.verdict.json)
Änderung:
- Hauptteil startet die zuletzt benutzte Verbindung mit `serverId` dieses Servers über `initiateConnect`; der Pfeil
  öffnet alle (SSH, RDP, Web, Tunnel) mit Symbol und Ziel. Ohne benutzte Verbindung öffnet auch der Hauptteil die Liste,
  bei genau einer startet er sie.
- Ohne Verbindung: Admins „Verbindung anlegen“ (`ServerConnectionModal` mit vorbelegtem Server), andere nichts; nur für
  Inventar-Server.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/stores/connectFlow.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T15
Abhängt von: T11

### T13 — Desktop: Checks ohne Server auf der neuen Seite, die alte Ansicht fällt (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringOverview.svelte, apps/desktop/ui/src/components/monitoring/MonitoringOverview.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringOverview.firstload.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/MonServerDashboard.svelte, apps/desktop/ui/src/components/monitoring/MonServerDashboard.test.ts, apps/desktop/ui/src/components/monitoring/MonCheckLine.edit.test.ts, apps/desktop/ui/src/components/monitoring/MonCheckLine.run.test.ts, apps/desktop/ui/src/components/monitoring/MonCheckLine.template.test.ts, apps/desktop/ui/src/components/monitoring/card/ModuleCard.svelte, apps/desktop/ui/src/components/monitoring/card/ModuleCard.test.ts, apps/desktop/ui/src/components/monitoring/section/MonCheckLine.svelte, apps/desktop/ui/src/components/monitoring/section/MonCheckLine.test.ts, apps/desktop/ui/src/components/monitoring/section/MonSectionHeader.svelte, apps/desktop/ui/src/components/monitoring/section/SecBackups.svelte, apps/desktop/ui/src/components/monitoring/section/SecBackups.test.ts, apps/desktop/ui/src/components/monitoring/section/SecDocker.svelte, apps/desktop/ui/src/components/monitoring/section/SecDocker.test.ts, apps/desktop/ui/src/components/monitoring/section/SecForecast.svelte, apps/desktop/ui/src/components/monitoring/section/SecForecast.test.ts, apps/desktop/ui/src/components/monitoring/section/SecHeartbeat.svelte, apps/desktop/ui/src/components/monitoring/section/SecHeartbeat.test.ts, apps/desktop/ui/src/components/monitoring/section/SecLive.svelte, apps/desktop/ui/src/components/monitoring/section/SecLive.test.ts, apps/desktop/ui/src/components/monitoring/section/SecNetwork.svelte, apps/desktop/ui/src/components/monitoring/section/SecServices.svelte, apps/desktop/ui/src/components/monitoring/section/SecServices.test.ts, apps/desktop/ui/src/components/monitoring/section/SecSmart.svelte, apps/desktop/ui/src/components/monitoring/section/SecSmart.test.ts, apps/desktop/ui/src/components/monitoring/section/SecSystem.svelte, apps/desktop/ui/src/components/monitoring/section/SecSystem.test.ts, apps/desktop/ui/src/components/monitoring/section/SecZfs.svelte, apps/desktop/ui/src/components/monitoring/section/SecZfs.test.ts, apps/desktop/ui/src/components/monitoring/CheckConfigFields.svelte, apps/desktop/ui/src/components/monitoring/CheckConfigFields.test.ts, apps/desktop/ui/src/components/monitoring/HistoryPanel.svelte, apps/desktop/ui/src/components/monitoring/HistoryPanel.test.ts, apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.svelte, apps/desktop/ui/src/components/monitoring/MonServerGrid.svelte, apps/desktop/ui/src/components/monitoring/MonServerGrid.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerConnect.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerConnect.test.ts, apps/desktop/ui/src/components/monitoring/objects/detail/RulesDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/detail.test.ts, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/infra/tabs/MonitoringTab.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/models/monitoringText.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @3280df454 2026-12-25T15:22:06+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T13.verdict.json)
Änderung:
- „Ohne Server“ nutzt die Serverseite mit den Objekten der Checks ohne Server; Scan, Wartung, Verlauf, Dienste und
  „Verbinden“ entfallen dort.
- Schalter „Bisherige Ansicht“, `objectsChoice.page`, `MonServerDashboard`, `ModuleCard`, `MonCheckLine`,
  `MonSectionHeader` und die `Sec*`-Abschnitte entfallen, dazu verwaiste Texte und Helfer. `ServiceList`, `ExpandChart`,
  `MonSectionIcon`, `MonCard`, `CredentialDialog`, `HistoryPanel` bleiben.
- Vor dem Löschen: Paritätsliste der Spec Zeile für Zeile am Code belegt, Ergebnis im Commit-Body. Mehr als acht
  Dateien, weil fast alle nur entfallen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T15
Abhängt von: T7, T10, T12, T16
Test-Löschung: apps/desktop/ui/src/components/monitoring/MonServerDashboard.test.ts::* — die Ansicht entfällt; ihre Fälle prüfen ServerObjectsPage.test.ts und ObjectDrawer.test.ts; apps/desktop/ui/src/components/monitoring/MonCheckLine.edit.test.ts::* — ersetzt durch CheckActions.test.ts (T10); apps/desktop/ui/src/components/monitoring/MonCheckLine.run.test.ts::* — ersetzt durch CheckActions.test.ts und ObjectDrawer.test.ts (T10); apps/desktop/ui/src/components/monitoring/MonCheckLine.template.test.ts::* — ersetzt durch CheckActions.test.ts (T10); apps/desktop/ui/src/components/monitoring/card/ModuleCard.test.ts::* — ersetzt durch detail.test.ts (T9) und CheckActions.test.ts (T10); apps/desktop/ui/src/components/monitoring/section/MonCheckLine.test.ts::* — ersetzt durch CheckActions.test.ts (T10); apps/desktop/ui/src/components/monitoring/section/SecBackups.test.ts::* — ersetzt durch detail.test.ts (T8) und BackupsCross.test.ts (T6); apps/desktop/ui/src/components/monitoring/section/SecDocker.test.ts::* — ersetzt durch detail.test.ts (T9); apps/desktop/ui/src/components/monitoring/section/SecForecast.test.ts::* — ersetzt durch detail.test.ts (T9); apps/desktop/ui/src/components/monitoring/section/SecHeartbeat.test.ts::* — die Totmann-Leiste prüft MonHeartbeatBar.test.ts; apps/desktop/ui/src/components/monitoring/section/SecLive.test.ts::* — ersetzt durch detail.test.ts (T9); apps/desktop/ui/src/components/monitoring/section/SecServices.test.ts::* — ersetzt durch CrossView.test.ts (T5) und ServerObjectsPage.test.ts (T11); apps/desktop/ui/src/components/monitoring/section/SecSmart.test.ts::* — ersetzt durch detail.test.ts (T8); apps/desktop/ui/src/components/monitoring/section/SecSystem.test.ts::* — ersetzt durch detail.test.ts (T9); apps/desktop/ui/src/components/monitoring/section/SecZfs.test.ts::* — ersetzt durch detail.test.ts (T8)

### T17 — Monitoring: Eine Ausnahme an einem Dienst gilt auch im Modus `list` (R-1538)  [~] (verschoben in kern-monitoring-70: Prüfrunde 3 und Restrisiko brauchen Kevins Wort)
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/agent.py, apps/monitoring/tests/test_service_process_checker.py, apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_exception_migration.py, apps/monitoring/app/template_sync.py, apps/monitoring/tests/test_template_sync.py
Änderung:
- `_evaluate_list` wendet die `no_rating`-Ausnahmen des Checks an wie der Modus `auto`: der Dienst zählt nicht mehr, sein
  Objekt ist ausgenommen und nennt die Ausnahme. Sind alle Dienste ausgenommen, ist der Check „ok“, nicht „unbekannt“.
- Der letzte Stand eines ausgenommenen Dienstes bleibt in den Details, damit er nach dem Ende der Ausnahme sofort gilt.
- Die Einstellung `ignore` wirkt weiter nur im Modus `auto`: im Modus `list` streicht man den Namen. Damit sie auch über
  die API nichts bewirkt, macht der Dienst im Modus `list` keine Ausnahmen daraus, und der Wechsel von `auto` nach `list`
  legt die geltenden in die Liste zurück. Stellt ein Template den Check um, enden sie, ohne in die Liste zu gehen.
Beweis: `_evaluate_list` mit `services: ["cron"]`, inaktivem `cron.service` und einer Ausnahme liefert `critical` und ein
kritisches Objekt; die API nimmt die Ausnahme an, Schublade und Querschnitt „Dienste“ bieten den Knopf dazu. Zuerst rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_service_process_checker.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_exception_scope.py tests/test_object_state.py tests/test_check_engine.py tests/test_module_boundaries.py tests/test_template_sync.py tests/test_template_overrides.py
Doku: → T15

### T18 — Tests: Der Abgleich mit der gelöschten Dienste-Karte entfällt (R-1886)  [x]
Komponente: server · Dateien: apps/monitoring/tests/test_unit_types_ui_sync.py, apps/monitoring/tests/test_agent_ping_checker.py, .github/scripts/ci_changes.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_changes.py tests/test_ci_workflow.py) @4aed12879 2026-12-25T16:18:44+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T18.verdict.json)
Änderung:
- T13 hat `SecServices.svelte` gelöscht, die einzige Kopie von `_UNIT_TYPES` in der Oberfläche. Der Test, der beide
  gleich hielt, liest die Datei noch und ist rot; er hat keinen Gegenstand mehr, weil der Zustand vom Objekt kommt.
- `ci_changes.py` nennt die Datei nicht mehr im Scope `monitoring`; ein Kommentar in `test_agent_ping_checker.py` nennt
  `SecHeartbeat.svelte` nicht mehr, die den Meldungstext zerlegte.
Beweis: auf `dc582577f` fällt `test_ui_unit_types_match_checker` mit `FileNotFoundError` (1 failed, 2 passed).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_changes.py tests/test_ci_workflow.py
Doku: → T15
Test-Löschung: apps/monitoring/tests/test_unit_types_ui_sync.py::* — die Kopie der Endungen in der Oberfläche ist mit der alten Ansicht entfallen (Kevin 2026-11-30); kein Ersatz nötig, die Oberfläche stuft Dienste nicht mehr selbst ein

### T19 — Desktop: Nachlese aus den Screenshots der neuen Ansichten (R-1886)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/components/ui/globalcss.test.ts, apps/desktop/ui/src/components/monitoring/fleet/ObjectsView.svelte, apps/desktop/ui/src/components/monitoring/fleet/ObjectsView.test.ts, apps/desktop/ui/src/components/monitoring/fleet/CrossView.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.test.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/lib/models/monitorUpdates.ts, apps/desktop/ui/src/lib/models/monitorUpdates.test.ts, apps/desktop/ui/src/components/monitoring/fleet/UpdatesCross.test.ts, apps/desktop/ui/src/components/monitoring/fleet/FleetTable.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorObjects.test.ts src/lib/models/monitorUpdates.test.ts src/components/monitoring/objects src/components/monitoring/fleet src/components/ui/globalcss.test.ts src/styles) @e18913490 2026-12-25T17:23:43+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T19.verdict.json)
Änderung:
- Reiter „Objekte“: die Filter tragen die globale Klasse `.field` aus `app.css` (Beschriftung in Großbuchstaben mittig über
  dem Feld, zweiter Pfeil im Auswahlfeld); sie bekommen einen eigenen Namen.
- `::-webkit-scrollbar` setzt nur die Breite: ein waagerechter Balken bekommt die Höhe 6 px, statt die letzte Zeile
  einer Tabelle zu verdecken. Köpfe von Zahlenspalten stehen in der Schrift der anderen Köpfe. Die Schwellentexte der
  Querschnitte brechen um, damit die Tabelle bei 1440 px passt.
- Kopf der Serverseite: der Stand des Scans steht in eigener Zeile, die Knöpfe passen in eine.
- Zeile und Kachel eines Objekts zeigen die Kennzahl, die den Zustand auslöst (`leadMetric`: der schlechteste Zustand vom
  Server, sonst die erste), nicht immer die erste; eine Platte mit Pending Sectors zeigte ihre Temperatur.
- Querschnitt „Updates“: sind Updates und Neustart gleich schlecht, führt das Objekt der Updates die Zeile; ein Klick
  zeigt dann die Pakete.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorObjects.test.ts src/lib/models/monitorUpdates.test.ts src/components/monitoring/objects src/components/monitoring/fleet src/components/ui/globalcss.test.ts src/styles
Doku: keine (Darstellung, kein dokumentiertes Verhalten)

### T14 — Desktop-E2E: Journeys auf den neuen Ansichten, Screenshots für Kevin (R-1886, R-1535, R-1544)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-check.live.js, apps/desktop/e2e/test/specs/monitoring-services.live.js, apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/e2e/test/specs/monitoring-objects.live.js, apps/desktop/e2e/test/specs/monitoring-exceptions.live.js, apps/desktop/e2e/test/specs/monitoring-cross.live.js, apps/desktop/e2e/test/lib/monitoring-live.js, scripts/tests/desktop_e2e_monitoring.sh
Evidenz: run.sh[quick] desktop-e2e scripts: 7 passed, 0 failed, 11 skipped, 0 test-skips @eb9ba468f 2026-12-25T19:33:41+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2c/T14.verdict.json)
Änderung:
- Zuerst `origin/main` hereinmergen (`feature/klein-nachlese-35` ändert dieselben Specs).
- Die Specs verlassen „Bisherige Ansicht“ und prüfen dieselben Aussagen auf der neuen Seite, in der Schublade und in
  den Querschnitten; der Fall „switches to the previous server page and back“ weicht „no previous view is offered“.
- Neu `monitoring-cross.live.js`: Reiter Objekte (Filter, Sortieren, Schublade), neun Sichten, VM im Cluster ausnehmen
  und aufheben, „Verbinden“.
- Lauf auf der warmen Desktop-VM (`/vm`, Lane des Worktrees); Evidenz ist die Summary-Zeile im Commit-Body.
  Screenshots jeder Zeile der Paritätsliste, hell und dunkel, gehen an Kevin.
Verify: bash scripts/dev/verify.sh desktop-e2e scripts --strict
Doku: keine (nur Tests)
Abhängt von: T13
Test-Löschung: apps/desktop/e2e/test/specs/monitoring-objects.live.js::switches to the previous server page and back — die bisherige Ansicht entfällt (Kevin 2026-11-30); ersetzt durch „no previous view is offered“ im selben Commit

### T15 — Doku DE und EN, ADR, CHANGELOG (alle Zeilen)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/adr/0004-monitoring-neuordnung.md, changelog.d/arch-monitoring-neu-p2c.md, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @3b8980f22 2026-12-25T19:50:16+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung:
- Admin: Server-Seite mit Verlauf, Diensten und „Verbinden“, Reiter Objekte, neun Querschnitte, Cluster-Ausnahme und
  Ausnahme-Knopf, SMART in der Schublade; der Abschnitt „Bisherige Ansicht“ entfällt.
- Entwickler: Geltung `cluster`, `lastBackupTs`, `unrated`, zwei Metriken; das Objekt des Checks neben anderen (T16)
  mit `rest`, `kept` und seinem Verlauf, auch in der API-Referenz. ADR: §7 und §13 auf den Stand P2c.
- Dienste: T17 ist verschoben. Die Doku sagt, dass eine Ausnahme an einem Dienst im Modus `list` noch nicht wirkt und
  man dort den Namen aus „Dienste“ streicht.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: diese Task
Task-Review: am Ende
Abhängt von: T14

### T20 — Doku: Korrekturen aus der Abschlussprüfung (R-1886, R-1538)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/arch-monitoring-neu-p2c.md, docs/features/arch-monitoring-neu-p2c.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @1f104f2a3 2026-12-25T20:33:33+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung:
- CHANGELOG: Pools haben keinen Ausnahme-Knopf (T5), sie fallen aus der Aufzählung.
- Querschnitt „Updates“: ausstehende Pakete und Prüfzeit kommen aus den Modulen `windows-host`, `opnsense` und
  `proxmox-ve`, nicht aus `system_state`. „Zertifikate“: es zählt das Zertifikat des ersten HTTPS-Hops.
- Die Hinweise zu den Backup-Checks stehen über der Tabelle, der Stand des Scans steht über den Knöpfen, und die
  Schublade lässt nur die Eigenschaften weg, wenn es keine gibt.
- Spec: Ziel 5 und die Paritätsliste verweisen für den Modus `list` auf `kern-monitoring-70`.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: diese Task
Task-Review: am Ende
Abhängt von: T15

## Entscheidungen
- Kevin 2026-11-30: P2-Zuschnitt in sechs Schritte, die alte Ansicht fällt mit P2c; R-1535, R-1536, R-1537 und R-1544
  fahren mit. Kevin 2026-12-07: R-1534 und R-1538 fahren mit.
- Kevin 2026-11-17: Eine Backup-Ausnahme gilt für den ganzen Cluster, der Grund ist optional, wer und wann stehen dabei.
- Plan: Cluster als eigene Geltung (ADR 0004 §7), nicht eine Zeile je Check. Der Report liefert `cluster_name`
  inzwischen; die Übergangslösung über ein Tag (§14 Frage 10) bleibt daneben gültig.
- Plan: Ausgenommene und gestoppte Gäste in `_details.unrated` statt in `vms`, weil ältere Desktops dort „ok“ läsen.
- T5: In einer Querschnitts-Tabelle ist ein nicht erhobener Wert ein Strich, „nicht erhoben“ sagen Badge und Schublade;
  null schlechte Sektoren sind eine „0“ ohne Schwelle, damit die Zeile einer gesunden Platte kurz bleibt.
- T6: Backups bekommen ein eigenes Modell (`monitorBackups.ts`), weil eine Zeile mehrere Objekte zusammenfasst. Der
  Zustand kommt immer aus dem Objekt, Zeit, Ablage und Prüfung aus den Check-Details; ohne `lastBackupTs` bleibt die Zeit
  ein Strich und wird nicht aus der gerundeten Metrik `age` abgeleitet.
- T7: Der Ablauf steht ohne Schwelle da, solange zentrale und Modul-Checks keine Kennzahl am Objekt tragen (P2e, R-1888):
  die Oberfläche stuft ihn nicht selbst ein, der Zustand kommt vom Objekt. Sammelprüfungen der Module fahren mit ihren
  Resttagen mit; `windows_rds.min_days_left` (Lizenzen) und `file_days_left` zählen nicht. Die Spalte „Quelle“ entfällt.
- T7: Updates sind eine Zeile je Server, ihr Zustand ist das schlechteste Update- oder Neustart-Objekt.
- T7: Meldet eine Prüfung nur ganze Resttage, zeigt die Oberfläche diese Tage, bis seit der Messung ein ganzer Tag
  vergangen ist, nie Stunden: 0 Tage heißt noch gültig, erst darunter abgelaufen.
- T8: Ein Laufwerk ohne Attribut `device` (seit dem Start des Agenten im Schlaf) findet der Block über seinen Namen.
  Schwellen stehen als Text neben dem Wert, eine eigene Einstufung gibt es nicht.
- T9: Der Zustand einer Regel kommt nur aus dem Check (`firing`, `resting`, `unless`). Ein Lauf ohne Bewertung heißt
  „unbekannt“ für jede Regel, auch wenn der Check nur an einem Wert scheitert: die Details trennen beides nicht.
- T9: Prozesse nennt die Schublade nur neben einem Zustand, der nicht „OK“ ist; sonst steht dort, wann der Agent sie
  erhebt. Eine Prognose, deren Check eine Ausnahme stoppt, gilt überall als nicht erhoben (Schublade und Ansicht).
- T16 (Nachtrag): Die neue Serverseite rechnet nur aus Objekten. Ein Check, dessen Problem keines seiner Objekte trägt,
  verschwände dort, sobald die alte Ansicht fällt. Der Dienst liefert es als Objekt des Checks, nicht die Oberfläche: so
  stimmen Kopf, Problemliste, Zähler und der Reiter Objekte zugleich (ADR 0004: die Oberfläche bewertet nie selbst).
- T17 (Nachtrag): R-1538 verlangt den Ausnahme-Knopf auch für Dienste. Im Modus `list` nahm der Dienst die Ausnahme an,
  der Check wertete den Dienst aber weiter; ein Knopf ohne Wirkung wäre schlechter als keiner.
- T17 (Prüfrunde 1): `ignore` wird seit R-1637 beim Speichern zur Ausnahme, auch im Modus `list`, in dem es nie wirkte;
  mit T17 hätte es einen gelisteten Dienst still genommen. Ausnahmen, die die Übernahme (R-1637) aus einem solchen
  `ignore` gemacht hat, gelten im Modus `list` erst, wenn jemand sie bestätigt hat (Gruppe „Zur Prüfung“ in „Ausgeblendet“).
  Nicht unterscheidbar bleibt eine seit 0.48.0 über `ignore` gespeicherte Ausnahme von einer aus dem Dialog: sie gilt
  nach dem Update; das CHANGELOG nennt es. Keine Migration der Bestandsdaten.
- T17 (Prüfrunde 2): Der Abgleich eines Templates setzt die Config an `_store_list` vorbei. Stellt er einen Dienst-Check
  von `auto` auf `list` um, enden die schlichten Ausnahmen (`endedBy` „system“). In die Liste zurück gehen sie dort nicht:
  der Check wiche sonst vom Template ab, und dessen Änderungen kämen nicht mehr an.
- T17 (2026-12-25, verschoben): Gebaut und grün, aber nach zwei Prüfrunden ohne `approve`. Eine dritte Runde und das
  Restrisiko der seit 0.48.0 über `ignore` entstandenen Ausnahmen entscheidet Kevin; ohne Antwort bis zum Abschluss fährt
  R-1538 mit dem Rest in `kern-monitoring-70` („Ein Zug wartet nicht“). Bis dahin bleibt es wie in 0.48.x: der Dienst
  nimmt die Ausnahme im Modus `list` an, der Check bewertet weiter.
- T13: „Ohne Server“ lädt die Objekte der Flotte und behält die ohne Server: der Dienst kennt dafür keinen Filter, und es
  sind wenige. Checks, die noch kein Objekt haben (nie gelaufen), stehen als eigener Block „Noch nicht geprüft“ auf der
  Seite, mit Bearbeiten und „Jetzt prüfen“; bisher zeigte sie nur die alte Ansicht.
- T13: Drei Tests in `MonitoringOverview.test.ts` prüften den Schalter „Bisherige Ansicht“; sie prüfen jetzt an derselben
  Stelle, dass die Serverseite ohne Schalter erscheint, auch nach den Kacheln und für Checks ohne Server.
- T13: Verwaist, aber mit eigenen Tests und daher nicht gelöscht: `MonSparkline`, `ignoreService`, `serviceDetails`,
  `backupGuestDetails`, `cardStatus`, `statusClass`, `cardSummary`, `note` von `MonCard`. Ihren Wegfall trägt eine
  eigene Roadmap-Zeile, ebenso die schon vorher ungenutzten Klassen `.mon-chip-row`, `.mon-hero-badge-row`,
  `.mon-period-selector`.
- T18 (Nachtrag): `ci_changes.py` ist CI-Harness; geändert wird nur der Eintrag, dessen Datei T13 gelöscht hat, als eigene
  Task wegen des roten Produkttests (CLAUDE.md §4).
- T13: Warum ein Check nicht meldet (`mutedReason`: Host down, Wartungsfenster, stiller Check), stand an den Karten der
  alten Ansicht. Es steht jetzt im Kopf der Schublade, für den ganzen Server im Kopf der Serverseite.
- T13: Der Hauptteil von „Verbinden“ steht außerhalb des Menüs, damit ein Klick darauf die offene Liste schließt (Hinweis
  aus der Prüfung von T12).
