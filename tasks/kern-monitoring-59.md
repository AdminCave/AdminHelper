# kern-monitoring-59 — Nachbesserungen der neuen Server-Seite (0.48.1) — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-59 · Review: pro Task
Spec: docs/features/kern-monitoring-59.md (Roadmap R-1917, R-1918, R-1919, R-1920, R-1921, R-1922, R-1923, R-1924)
Heavy: linux-full — Plan-Vertrag Monitoring → Agent (`apps/agent`) und neue Monitoring-Route; kein Install-, PKI- oder FRP-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Nicht unterstützter Sensor wird „Nicht erhoben“ statt „Unbekannt“ (R-1922)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/probe.py, apps/monitoring/tests/test_probe_checker.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/objects.py, apps/monitoring/app/catalog/modules/mariadb.py, apps/monitoring/tests/test_object_state.py, apps/monitoring/tests/test_catalog_bigbluebutton.py, apps/monitoring/tests/test_catalog_dns.py, apps/monitoring/tests/test_catalog_nextcloud_aio.py, apps/monitoring/tests/test_catalog_openldap.py, apps/monitoring/tests/test_catalog_unifi.py, apps/monitoring/tests/test_catalog_wordpress.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @f281cd066 2026-12-02T11:59:57+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T1.verdict.json)
Beweis: Kevin 2026-12-02, Galera-Check eines Hosts ohne Galera zeigt „Unbekannt / Sensor not supported on this host“; `_NOT_RUN["unsupported"]` = `unknown` in `app/checkers/probe.py`
Änderung: `unsupported` ergibt am Objekt `not_collected` und am Check den Status `ok` mit der Meldung „Sensor not supported on this host“, ohne Alarm, ohne Damping-Zählung. Die übrigen `_NOT_RUN`-Gründe bleiben. Test erst rot: ein Probe-Ergebnis `unsupported` → Check `ok`, Objekt `not_collected`; `not_allowed` bleibt `unknown`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_probe_checker.py tests/test_object_state.py tests/test_catalog_bigbluebutton.py tests/test_catalog_dns.py tests/test_catalog_nextcloud_aio.py tests/test_catalog_openldap.py tests/test_catalog_unifi.py tests/test_catalog_wordpress.py tests/test_check_engine.py
Doku: → T9

### T2 — Ausnahmen wirken sofort (R-1917)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/routers/objects.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/app/routers/agent.py, apps/monitoring/tests/conftest.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @874f5b289 2026-12-02T12:11:47+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T2.verdict.json)
Beweis: Kevin 2026-12-02, Objekt bleibt nach „Ausnahme“ gelb; `create_exception` zieht nur `skip` auf Check-Ebene nach (`_follow`), die Objekt-Marke gilt erst „at its last run“
Änderung: Anlegen, Ändern und Beenden einer Ausnahme bewerten jeden betroffenen Check sofort neu: die Objekte aus dem gespeicherten letzten Ergebnis werden neu markiert, Check- und Server-Status ohne Erholungs-Haltezeit neu berechnet. Ein so beendetes Problem benachrichtigt nicht. Ohne gespeichertes Ergebnis läuft ein zentraler Check im Hintergrund neu. Tests erst rot: Objekt-Ausnahme `skip` und `no_rating` auf einem warnenden Objekt → `GET /objects` und Check-Status sofort ohne Problem; Beenden der Ausnahme → Problem sofort zurück; keine Benachrichtigung beim Verschwinden.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_module_boundaries.py tests/test_agent_report_services.py
Doku: → T9

### T3 — Route „Alles jetzt prüfen“ und Plan-Feld für den Agent (R-1920, Monitoring)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/findings.py, apps/monitoring/app/module_plan.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_findings_api.py, apps/monitoring/tests/test_agent_plan.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/tests/conftest.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @d81577f62 2026-12-02T13:03:41+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T3.verdict.json)
Änderung: `POST /discovery/{server_id}/check-all` (intern) setzt `scan_requested_at`, stößt jeden aktiven zentralen Check des Servers im Hintergrund an und antwortet mit `DiscoveryOut`. Solange die Anforderung ansteht, trägt der Agent-Plan zusätzlich `rerun: true`; der nächste Bericht setzt sie zurück wie heute den Scan. Tests: Route setzt Anforderung und startet nur zentrale, aktive Checks des Servers; Plan trägt `rerun` genau während der Anforderung; unbekannter Server 404.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_findings_api.py tests/test_agent_plan.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py
Doku: → T9

### T4 — Agent fährt bei `rerun` jede Probe sofort (R-1920, Agent)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/probe.go, apps/agent/internal/monitor/plan.go, apps/agent/internal/monitor/plan_test.go, apps/agent/internal/monitor/report.go, apps/agent/internal/monitor/cycle.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @47390b132 2026-12-02T12:22:48+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T4.verdict.json)
Änderung: `Plan` bekommt `Rerun bool` (`json:"rerun"`); ist es gesetzt, gilt in diesem Zyklus jede Probe als fällig, unabhängig von Intervall und letztem Lauf. Ein Plan ohne das Feld verhält sich wie bisher. Test: Probe mit frischem Ergebnis ist ohne `rerun` nicht fällig, mit `rerun` fällig.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/...
Doku: → T9
Abhängt von: T3

### T5 — Objektgruppen bleiben beim Auto-Refresh offen (R-1918)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/KindGroups.svelte, apps/desktop/ui/src/components/monitoring/objects/KindGroups.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @9fda0cdb4 2026-12-02T12:36:36+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T5.verdict.json)
Beweis: Kevin 2026-12-02, „alle 30sek klappt alles zu“
Änderung: Der Offen-Zustand je Gruppe lebt über einen Reload derselben Seite hinweg; nur ein Server-Wechsel setzt ihn zurück. Test erst rot: Gruppe öffnen, Store mit neuen Objekten desselben Servers laden → Gruppe bleibt offen.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects
Doku: keine (Fehlerbehebung ohne dokumentiertes Verhalten)

### T6 — Neu gefunden, Jetzt scannen und Alles jetzt prüfen auf der Server-Seite (R-1919, R-1920 UI)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/lib/api/monitoring.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/api/monitoring.test.ts, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @5da671839 2026-12-02T13:00:16+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T6.verdict.json)
Änderung: Die neue Seite zeigt die Karte „Neu gefunden (n)“ mit `FindingsInbox` (annehmen, verwerfen, alle annehmen) wie die alte Ansicht, dazu im Kopf „Jetzt scannen“ und „Alles jetzt prüfen“ (`checkAll` → `POST /discovery/{id}/check-all`, danach Reload). Tests: Karte erscheint mit Funden und ruft die Aktionen; beide Knöpfe rufen ihre Route.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/i18n src/lib/stores/monitoring.test.ts src/lib/api/monitoring.test.ts
Doku: → T9
Abhängt von: T3, T5

### T7 — Kopf und Schublade: Wartung, Check hinzufügen, Heartbeat, Kosten, Check-Aktionen (R-1923)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @ffe2333a0 2026-12-02T13:26:35+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T7.verdict.json)
Änderung: Kopf der neuen Seite mit „Wartung“ (`MaintenanceModal`), „Check hinzufügen“ (`MonitorCheckModal`), Heartbeat-Leiste und Kosten wie die alte Ansicht. Die Schublade bekommt für den Check des Objekts „Jetzt prüfen“, „Bearbeiten“ und „Löschen“ (mit Bestätigung). Tests je Knopf.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/i18n
Doku: → T9
Abhängt von: T6

### T8 — Taskleiste zeigt das neue Logo (R-1921)  [~] (verschoben in kern-desktop-8: alle Icon-Dateien in 0.48.0 sind neu (Paket und Fenster-Icon main.rs), im Code keine alte Quelle; vermutlich KDE-Icon-Cache auf Fedora KDE, Kevins Gegenprobe steht aus)
Komponente: desktop · Dateien: apps/desktop/src-tauri/tauri.conf.json, apps/desktop/src-tauri/src/main.rs
Beweis: Kevin 2026-12-02, „immer noch in meiner Taskliste das alte Logo“ nach Update auf 0.48.0
Änderung: Ursache finden (Laufzeit-Icon `icons/icon.png`, Paket-Icons, `.desktop`-Eintrag/`StartupWMClass`, Windows-Ressource) und beheben; Test, der die ausgelieferten Icon-Dateien gegen `icons/source.svg` bzw. die erwarteten Größen prüft, wo möglich. Weitere Dateien per `set-files`.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: keine (Fehlerbehebung)

### T10 — Ausgeschaltete Checks auf der neuen Server-Seite einschalten (R-1924)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f0c739b8b 2026-12-02T14:19:03+01:00
Review: approve (.ah-out/review/kern-monitoring-59/T10.verdict.json)
Beweis: Kevin 2026-12-02, „checks aktivieren … finde ich nur in der alten Ansicht, Nextcloud z. B.“; ein ausgeschalteter Check hat keine Objekte und fehlt deshalb auf der neuen Seite
Änderung: Die neue Seite zeigt die ausgeschalteten Checks des Servers als Karte „Ausgeschaltet (n)“, je mit Name, Typ und dem Knopf „Einschalten“ (`toggleCheck` wie in der alten Ansicht), danach Reload. Test erst rot: ausgeschalteter Check erscheint, Knopf ruft das Einschalten.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/i18n
Doku: → T9
Abhängt von: T7

### T9 — Doku und Changelog (R-1917, R-1919, R-1920, R-1922, R-1923, R-1924)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-59.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @504c34e22 2026-12-02T14:21:33+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: DE+EN: Ausnahmen wirken sofort; nicht unterstützte Sensoren „Nicht erhoben“; „Alles jetzt prüfen“ mit seiner Grenze (Agent-Proben im nächsten Zyklus, ab Agent 0.48.1); Server-Seite mit Neu gefunden, Scan, Wartung, Check hinzufügen, ausgeschaltete Checks einschalten. Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-59.md
Task-Review: am Ende
Abhängt von: T1, T2, T3, T4, T6, T7, T10

### T11 — Doku-Nachzug aus der Abschlussprüfung (R-1920, R-1922, R-1919)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @046dbb83a 2026-12-02T14:37:08+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Admin DE+EN: FreeBSD, OPNsense und Windows beschreiben einen nicht unterstützten Sensor als `ok`/nicht erhoben statt `unknown`; der Rat, die mariadb-Checks ohne Replikation/Galera abzuschalten, entfällt; Funde stehen auch auf der neuen Server-Seite. Entwickler DE+EN: Plan-Feld `rerun` (Dauer `RERUN_FOR`, alle Proben fällig, gespeichert ohne `rerun`) und Route `POST /discovery/{server_id}/check-all`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html
Task-Review: am Ende
Abhängt von: T9

## Entscheidungen
- Session 2026-12-02: „Alles jetzt prüfen“ wirkt auf Agent-Proben mit dem nächsten Agent-Zyklus (≤ 5 min) über ein Plan-Feld; ein Sofort-Kanal zum Agent ist Architektur und nicht Teil des Nachrelease.
- Session 2026-12-02 (T2): Die Neubewertung nimmt den letzten Agent-Bericht des Servers aus einem Speicher-Cache (`routers/agent.py`, `_last_reports`; der Dienst läuft als ein Prozess). Nur Push-Checks tragen Objekte und Regeln, die eine `no_rating`-Ausnahme nennt; eine `skip`-Ausnahme zieht schon `_follow` nach. Nach einem Neustart des Dienstes wirkt eine Ausnahme mit dem nächsten Bericht (≤ 5 min), dann mit der normalen Haltezeit. Der Lesepfad `routers/objects.py` bleibt unverändert, der Plan-Punkt „zentraler Check im Hintergrund“ entfällt (zentrale Checks haben keine Objekt-Ausnahmen).
- Session 2026-12-02 (T2): Die Neubewertung zählt im Damping als ein Lauf. Ein Problem, das eine Ausnahme beendet, gilt still als gemeldet (`silent_ack`), die Glocke räumt `bell_catch_up` ab. Ein Problem, das durch Beenden der Ausnahme zurückkehrt, folgt dem normalen Damping und benachrichtigt normal.
- Session 2026-12-02 (T3): `rerun` hängt an der wartenden Scan-Anforderung (`scan_requested_at`, keine Migration); auch „Jetzt scannen“ macht damit im nächsten Agent-Lauf jede Probe fällig. `check-all` antwortet wie `/scan` ohne 404: der Monitoring-Dienst führt kein Server-Verzeichnis, und `/scan` legt die Anforderung für jede ID ebenso an. `rerun` gilt höchstens `RERUN_FOR` (3 Agent-Läufe): eine zurückgehaltene oder nicht speicherbare Discovery ließe die Anforderung sonst stehen und jeden Lauf alle Proben fahren. Ein erneuter „Alles jetzt prüfen“ innerhalb dieser Frist stößt nichts an; die Sperre dafür ist eine eigene Zeit je Server im Speicher (`_check_all_at`), nicht `scan_requested_at`, damit ein vorheriges „Jetzt scannen“ die zentralen Checks nicht verschluckt (Runde-2-Fund). Eine Anforderung älter als die Frist beginnt neu. Die Checks laufen nach der Antwort nacheinander; die Anfrage-Session gibt ihre Transaktion vorher frei (R-0615).
- Kevin 2026-12-02: dritte Prüfrunde für T3 erlaubt („ja und merge“).
- Session 2026-12-02: „Nicht anwendbar“ (R-1922) wird das vorhandene `not_collected`, kein neuer Status (Vokabular-Entscheidung Kevin 2026-11-19).
