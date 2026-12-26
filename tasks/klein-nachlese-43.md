# klein-nachlese-43 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-43 · Review: am Ende
Spec: docs/features/klein-nachlese-43.md (Roadmap R-2629, R-2633, R-2624, R-2632)
Heavy: none — ein Muster im Desktop-Backend, sonst Tests und Doku
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Desktop-Backend: `-.` am Satzende anonymisieren; flaky Port-Test (R-2629, R-2633)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, apps/desktop/src-tauri/src/port_registry.rs, changelog.d/klein-nachlese-43.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @0bf4af756 2026-12-26T09:38:38+01:00
Review: am Ende (Branch-Review)
Änderung: das Muster nimmt auch Bindestriche, denen Punkte ohne Namen folgen; der Port-Test nimmt bis zu zehn frische
Ports, weil ein paralleler Test einen freigegebenen belegen kann.
Beweis: R-2629 neuer Testfall erst rot; R-2633 verify.sh desktop-rs 2026-12-26: 1183 passed, 1 failed (port_registry.rs:382)
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/klein-nachlese-43.md

### T2 — Desktop-UI: Testtitel ohne `cardStatus` (R-2624)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitoring.test.ts) @bd2b5520a 2026-12-26T09:41:47+01:00
Review: am Ende (Branch-Review)
Änderung: der Titel nennt nur noch `worstStatus`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitoring.test.ts
Doku: keine (Testtitel)
Test-Löschung: apps/desktop/ui/src/lib/models/monitoring.test.ts::worstStatus and cardStatus skip them — Umbenennung in „worstStatus skips them“, cardStatus gibt es nicht mehr

### T3 — Monitoring-Tests ohne autoflush; Klammern in der CI/CD-Seite (R-2632)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_admin_router.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_alert_secrets.py, apps/monitoring/tests/test_internal_key_routes.py, apps/monitoring/tests/test_object_state.py, apps/monitoring/tests/test_pagination.py, apps/monitoring/tests/test_schemathesis.py, apps/monitoring/tests/test_service_process_checker.py, apps/monitoring/tests/test_status_log.py, apps/monitoring/tests/test_template_overrides.py, apps/monitoring/tests/test_templates_router.py, apps/monitoring/tests/test_template_unique.py, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] monitoring: 4 passed, 0 failed, 14 skipped, 37 test-skips @fae11745f 2026-12-26T10:02:26+01:00
Review: am Ende (Branch-Review)
Änderung: die Factories in den Testdateien, die `get_db` ersetzen, laufen mit `autoflush=False`; der Halbsatz zum
zweiten Versuch steht in Klammern.
Verify: bash scripts/dev/verify.sh monitoring --strict
Doku: docs/developer/cicd.html DE+EN

### T4 — Monitoring: die übrigen Factories hinter `get_db` ohne autoflush; Dauerlauf des Port-Tests (R-2632, R-2633)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_execute_check.py, apps/monitoring/tests/test_checks_metrics.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_execute_check.py tests/test_checks_metrics.py) @3519987c7 2026-12-26T10:26:06+01:00
Review: am Ende (Branch-Review)
Änderung: die drei Factories, die `get_db` per `monkeypatch.setitem` ersetzen, laufen mit `autoflush=False`; der
Commit-Body trägt den Dauerlauf des Port-Tests.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_execute_check.py tests/test_checks_metrics.py
Doku: keine (Tests)
