# Monitoring: eindeutige Template-Objekte, Regel-Overrides, Dämpfung je Stufe, SMART-Basis — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-67 · Review: pro Task
Spec: docs/features/kern-monitoring-67.md (Roadmap R-2003, R-2007, R-2013, R-2145)
Heavy: linux-full — zwei Alembic-Revisionen des Monitoring-Dienstes, die der Stack beim Start fährt
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2003: Unique-Constraint je Template, Server und def_id  [x]
Komponente: monitoring · Dateien: apps/monitoring/alembic/versions/b3d5f7a9c1e4_template_unique.py, apps/monitoring/app/models.py, apps/monitoring/app/template_sync.py, apps/monitoring/tests/test_template_unique.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 14 test-skips (-- tests/test_template_unique.py tests/test_template_sync.py tests/test_migrations_smoke.py) @0b4a039a0 2026-12-23T09:20:10+01:00
Review: approve (.ah-out/review/kern-monitoring-67/T1.verdict.json)
Änderung: Revision auf a2c4e6f8b0d2 löscht je (Template, Server, def_id) alle Checks und Regeln außer der ältesten und legt die beiden Unique-Constraints an; Modell trägt sie in `__table_args__`; `_sync_checks_for_server`/`_sync_alerts_for_server` legen neue Zeilen in einem Savepoint an und nehmen bei IntegrityError die vorhandene.
Beweis: Audit 2026-12-09, main@970875b74 models.py:132-133, template_sync.py:452-457, 515 · Dedup-Key: bug:monitoring:template_sync.py:audit-2026-12-09
Test: zwei Inserts derselben Definition → IntegrityError (erst rot); Migration auf einer DB mit Dubletten behält die älteste; Sync mit vorab angelegter Zeile legt keine zweite an.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_unique.py tests/test_template_sync.py tests/test_migrations_smoke.py
Doku: → T6

### T2 — R-2007: Overrides und Tombstones für Template-Regeln  [x]
Komponente: monitoring · Dateien: apps/monitoring/alembic/versions/c4e6a8b0d2f5_rule_overrides_raw_status.py, apps/monitoring/app/models.py, apps/monitoring/app/template_sync.py, apps/monitoring/app/routers/alerts.py, apps/monitoring/tests/test_alert_rule_overrides.py, apps/monitoring/app/server_cleanup.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_alert_rule_overrides.py tests/test_template_sync.py tests/test_alert_secrets.py) @deb007dc3 2026-12-23T09:27:30+01:00
Review: approve (.ah-out/review/kern-monitoring-67/T2.verdict.json)
Änderung: Revision auf T1 legt `monitor_alert_rules.overridden_fields`, die Tabelle `monitor_alert_rule_tombstones` und `monitor_states.last_raw_status` (für T3) an; PUT und toggle markieren geänderte Felder einer Template-Regel, DELETE legt einen Tombstone an; `_sync_alerts_for_server` überschreibt markierte Felder nicht und legt getombstonte Regeln nicht neu an.
Beweis: Audit 2026-12-09, template_sync.py `_sync_alerts_for_server` · Dedup-Key: bug:monitoring:template_sync.py:audit-2026-12-09-rules
Test: abgeschaltete Template-Regel bleibt nach Sync aus, geänderter Name bleibt, gelöschte kommt nicht wieder (erst rot); ungeänderte Felder folgen dem Template weiter.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alert_rule_overrides.py tests/test_template_sync.py tests/test_alert_secrets.py
Doku: → T6
Abhängt von: T1

### T3 — R-2013: Dämpfung je Stufe  [~] (verschoben in kern-monitoring-68: Dämpfung je Stufe in zwei Prüfrunden nicht freigegeben (wirksames unknown hält Pendeln still, warning/critical eskaliert nie); braucht Entwurf mit Stufenzähler oder Grenze)
Komponente: monitoring · Dateien: apps/monitoring/app/models.py, apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_damping_per_stage.py
Änderung: `_damp` liest `state.last_raw_status`; wechselt der Rohstatus die Nicht-OK-Stufe, beginnt der Zähler bei 1, sonst wie heute; `_write_state` schreibt den Rohstatus. Objekte (`damp_object`) bleiben unverändert (Spec, Nicht-Ziele).
Beweis: Audit 2026-12-09, main@970875b74 check_engine.py:103-105, 111 · Dedup-Key: bug:monitoring:check_engine.py:audit-2026-12-09
Test: 3× warning, dann 1× critical → bleibt warning „(failure 1/3)“ (erst rot); 3× critical → critical; unknown → critical ebenso; NULL in last_raw_status verhält sich wie heute.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_damping_per_stage.py tests/test_check_engine.py
Doku: → T6
Abhängt von: T2

### T4 — R-2145: SMART-Lebenszeitzähler gegen eine Basis je Datenträger  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/smart.py, apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_smart_baseline.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/tests/test_central_rebaseline.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_smart_baseline.py tests/test_smart_checker.py tests/test_openapi_snapshot.py tests/test_central_rebaseline.py) @1cc17ec42 2026-12-23T09:46:28+01:00
Review: approve (.ah-out/review/kern-monitoring-67/T4.verdict.json)
Änderung: `reported_uncorrect`, `udma_crc_errors` und NVMe `media_errors` bewerten nur den Anstieg über `details["baseline"][<disk>][<zähler>]` (fehlt: 0); die Details tragen die Basis weiter; `POST /checks/{id}/rebaseline` setzt sie für `smart_health` auf die zuletzt gelesenen Werte.
Beweis: Audit 2026-12-09 MOE-20, main@970875b74 checkers/smart.py:122-125, 544-546 · Dedup-Key: ref:monitoring:smart.py:audit-2026-12-09-moe-20
Test: CRC 5 ohne Basis → warning; nach rebaseline ok; Anstieg auf 6 → warning (erst rot); andere Check-Typen weiter 400.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_smart_baseline.py tests/test_smart_checker.py tests/test_openapi_snapshot.py tests/test_central_rebaseline.py
Doku: → T6

### T5 — R-2145: Knopf „Basislinie neu lernen“ für SMART im Desktop  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorCheck.ts, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/models/monitorCheck.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorCheck.test.ts) @da149254c 2026-12-23T09:55:30+01:00
Review: approve (.ah-out/review/kern-monitoring-67/T5.verdict.json)
Änderung: `learnsBaseline` gilt auch für `smart_health`; Bestätigung und Statusmeldung je Sensor (SMART: „die aktuellen Zählerstände werden die neue Basis“).
Test: `learnsBaseline` für smart_health wahr, für andere Agent-Checks falsch.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorCheck.test.ts
Doku: → T6
Abhängt von: T4

### T6 — Doku und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-67.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @064f93139 2026-12-23T10:01:22+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: SMART-Basis und Rebaseline, eindeutige Template-Objekte, Template-Regeln behalten Änderungen und gelöschte bleiben gelöscht; Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-23: Empfehlungen zu R-2003, R-2007, R-2013 und R-2145 angenommen (Spec, Entscheidungen).
- Zähler mit Basis: nur die Lebenszeitzähler, die heute jeden Wert über 0 bewerten (`reported_uncorrect`, `udma_crc_errors`, `media_errors`); Reallocated und Pending haben Schwellen und bleiben.
- T2: `overridden_fields` der Regeln steht nicht in der API (kein Vertragswechsel); Bestandsregeln starten mit `[]`, weil der Sync bis R-2007 alle Felder schrieb (keine Baseline nötig).
- T3 (R-2013) in kern-monitoring-68 verschoben: die Spalte `monitor_states.last_raw_status` aus der Migration von T2 bleibt bis dahin ungenutzt (eine zweite Migration nur fürs Entfernen und Wiederanlegen lohnt nicht); T6 dokumentiert die Dämpfung je Stufe nicht.
- T2: `restore_checks` holt auch gelöschte Template-Regeln zurück, sein Zähler zählt weiter Checks; `channel` und `channel_config` gelten nur gemeinsam als überschrieben (security T2).
