# Monitoring: Check-Update, Objektliste, Ausnahmen, Waisen, Listen, Entwarnung, Wettläufe — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-66 · Review: pro Task
Spec: docs/features/kern-monitoring-66.md (Roadmap R-1955, R-1956, R-2004, R-2005, R-2135, R-2136, R-2137)
Heavy: none — Logik und Routen des Monitoring-Dienstes; kein Stack-, Gateway-, PKI- oder Install-Pfad, keine Migration
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1955: explizites null im Check- und Template-Update  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/schemas.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_templates_router.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @da03159cb 2026-12-14T23:25:25+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T1.verdict.json)
Änderung: `CheckUpdate` weist `null` für `name`, `config`, `consecutive_fails` ab (422, wie schon `consecutive_oks`), das Template-Update `null` für `check_definitions`; Weglassen lässt den Wert wie heute.
Beweis: Audit 2026-12-09 MON-01, main@970875b74 schemas.py:85,89, routers/checks.py:603-604,614-615 · Dedup-Key: bug:monitoring:schemas.py:audit-2026-12-09-mon-01
Test: PUT mit je einem null-Feld → 422, der Check bleibt unverändert (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_checks_crud.py tests/test_templates_router.py tests/test_openapi_snapshot.py
Doku: → T8

### T2 — R-1956: object_values einmal je Check  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/objects.py, apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_objects_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @c47464a19 2026-12-14T23:31:22+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T2.verdict.json)
Änderung: `GET /objects` lädt `object_values` je Check der Seite in einer Abfrage statt je Objektzeile; `_serialize_with_states` und `/status` laden die Spalte nicht (deferred).
Beweis: Audit 2026-12-09 MON-02, main@970875b74 routers/objects.py:176-187, routers/checks.py:106-110 · Dedup-Key: bug:monitoring:objects.py:audit-2026-12-09-mon-02
Test: Seite mit mehreren Objekten eines Checks: die Spalte wird einmal je Check gelesen (Abfrage-Zähler), Antwort unverändert (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_objects_api.py tests/test_checks_crud.py
Doku: keine (Leistung)

### T3 — R-2005: abgelaufene einmalige Ausnahmen und Wartungen enden und verfallen  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/scheduler.py, apps/monitoring/tests/test_scheduler.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @b5ac973e5 2026-12-14T23:36:29+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T3.verdict.json)
Änderung: Die Aufräumung setzt `ended_at = ends_at` und `ended_reason = "expired"` bei einmaligen Ausnahmen nach ihrem Ende; einmalige Wartungen löscht sie 90 Tage nach `ends_at`.
Beweis: Audit 2026-12-09 MON-05, main@970875b74 scheduler.py:264-269, exception_scope.py:291-293 · Dedup-Key: bug:monitoring:scheduler.py:audit-2026-12-09-mon-05
Test: abgelaufene Ausnahme trägt nach dem Lauf `ended_at`, eine 91 Tage alte wird gelöscht, eine laufende bleibt (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_scheduler.py tests/test_exceptions_api.py
Doku: → T8

### T4 — R-2004: Karenz vor dem Aufräumen fehlender Server  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/tag_sync.py, apps/monitoring/tests/test_tag_sync.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @ce5300c20 2026-12-14T23:37:58+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T4.verdict.json)
Änderung: `_cleanup_orphans` löscht eine `server_id` erst, wenn sie 24 Stunden lang in jedem nicht leeren Inventar fehlte (Zeitpunkt im Speicher des Dienstes); taucht sie wieder auf, verfällt die Uhr.
Beweis: Audit 2026-12-09 MON-04, main@970875b74 tag_sync.py:153-155,208-215, server_cleanup.py:45-68 · Dedup-Key: bug:monitoring:tag_sync.py:audit-2026-12-09-mon-04
Test: ein Sync ohne den Server löscht nichts, einer nach Ablauf löscht, ein Wiederauftauchen setzt zurück (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_tag_sync.py
Doku: → T8

### T5 — R-2135: Paginierung der Ausnahmen-, Wartungs- und Server-Statusliste  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/routers/maintenance.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_maintenance_router.py, apps/monitoring/tests/test_status_page_api.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/tests/test_exception_scope.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @97cac1965 2026-12-14T23:46:25+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T5.verdict.json)
Änderung: Optionale `limit`/`offset` mit `X-Total-Count` (`ah_common.pagination.paginate`), ohne Angabe wie heute; `count_affected` zählt nur die Objekte im Bereich der Ausnahme.
Beweis: Audit 2026-12-09 MON-07, main@970875b74 exception_scope.py:498-503, routers/exceptions.py:301-316, routers/maintenance.py:81-89 · Dedup-Key: ref:monitoring:exception_scope.py:audit-2026-12-09-mon-07
Test: limit/offset liefern die Seite und den Gesamtzähler; ohne Angabe alle (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py tests/test_maintenance_router.py tests/test_status_page_api.py tests/test_exception_scope.py tests/test_openapi_snapshot.py
Doku: → T8

### T6 — R-2136: Entwarnungen beim Template-Löschen im Hintergrund  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/templates.py, apps/monitoring/tests/test_templates_router.py, apps/monitoring/app/template_sync.py, apps/monitoring/app/builtin_templates.py, apps/monitoring/app/tag_sync.py, apps/monitoring/tests/test_tag_sync.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @a0fd6dcc0 2026-12-14T23:52:43+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T6.verdict.json)
Änderung: `delete_template` und die Sync-Routen geben die Entwarnungen an `BackgroundTasks`, wie `delete_check`.
Beweis: Audit 2026-12-09 MON-08, main@970875b74 routers/templates.py:369-373 · Dedup-Key: ref:monitoring:templates.py:audit-2026-12-09-mon-08
Test: die Antwort kommt, bevor der Versand läuft (Versand als Hintergrund-Task registriert) (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_templates_router.py tests/test_tag_sync.py tests/test_template_sync.py tests/test_template_overrides.py tests/test_module_boundaries.py
Doku: keine (Ablauf)

### T7 — R-2137: Agent-Schlüssel und Skip ohne Wettlauf  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/admin.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/tests/test_admin_router.py, apps/monitoring/tests/test_exceptions_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @3b1ce965c 2026-12-15T00:01:18+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T7.verdict.json)
Änderung: `create_agent_key` sperrt bzw. fängt den Unique-Konflikt und antwortet mit dem neuen Schlüssel statt 500; Abschalten und Skip-Anlage sperren die Check-Zeile (`with_for_update`), bevor sie nach einem Skip suchen.
Beweis: Audit 2026-12-09 MON-09, main@970875b74 routers/admin.py:37-49, routers/checks.py:770-779, routers/exceptions.py:160-165 · Dedup-Key: ref:monitoring:admin.py:audit-2026-12-09-mon-09
Test: zwei parallele Aufrufe (Threads, Postgres) enden ohne 500 und mit genau einem Schlüssel bzw. einem Skip (erst rot).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_admin_router.py tests/test_exceptions_api.py
Doku: keine (Wettlauf)

### T8 — Doku DE+EN  [x]
Komponente: monitoring · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-66.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @993b77ce8 2026-12-15T00:02:06+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: API-Teil (Paginierung der drei Listen, 422 bei null) und Betrieb (Karenz vor dem Aufräumen, Verfall abgelaufener Ausnahmen) DE+EN; Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_openapi_snapshot.py
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-66.md
Task-Review: am Ende

### T9 — PR-CI: Test-Aufrufer der geänderten Routen-Signaturen  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_bell_removed_checks.py, apps/monitoring/tests/test_response_shapes.py, apps/monitoring/tests/test_seed.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @39117c1d0 2026-12-15T01:09:40+01:00
Review: approve (.ah-out/review/kern-monitoring-66/T9.verdict.json)
Änderung: Die PR-CI (#817, Lauf 49416843540) ist rot: vier Tests rufen `delete_template`, `update_template`, `list_maintenance` direkt bzw. ersetzen `_tag_sync_best_effort` mit der Signatur vor T5/T6. Die Aufrufer übergeben `BackgroundTasks` (und führen sie aus, wo die Entwarnung geprüft wird) bzw. die neuen Paging-Argumente; die Erwartungen bleiben.
Beweis: PR-CI #817 @d4f928d00: 4 failed (test_bell_removed_checks, test_response_shapes, test_seed, test_migrations_smoke)
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_bell_removed_checks.py tests/test_response_shapes.py tests/test_seed.py tests/test_migrations_smoke.py tests/test_templates_router.py tests/test_maintenance_router.py
Doku: keine (nur Tests)

## Entscheidungen

- T2: `object_values` wird nur in der Abfrage von `_serialize_with_states` per `defer` ausgelassen, nicht im Modell: ein `deferred()` am Modell brach Leser, die `state.object_values` nach dem Schließen der Session lesen (DetachedInstanceError in test_object_state.py); `models.py` bleibt unverändert.
