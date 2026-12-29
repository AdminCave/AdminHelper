# Server-Tests: Restlücken — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-18 · Review: pro Task
Spec: docs/features/klein-tests-server-18.md (Roadmap R-0807, R-2247, R-2248, R-2289, R-2244)
Heavy: none — nur Server-Tests.
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Kein Audit bei gescheitertem Proxy-GET und Webhook-Trigger (R-0807)  [x]
Komponente: server · Dateien: apps/server/tests/test_monitoring_proxy_audit.py, apps/server/tests/test_hooks_audit.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_monitoring_proxy_audit.py tests/test_hooks_audit.py) @1de4ae0dc 2026-12-29T12:46:07+01:00
Review: approve (.ah-out/review/klein-tests-server-18/T1.verdict.json)
Änderung: Test, dass ein GET durch den Monitoring-Proxy bei ReadTimeout/ReadError/RemoteProtocolError keine Audit-Zeile schreibt; Test, dass beide Trigger-Routen mit gültigem Token keine schreiben.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_monitoring_proxy_audit.py tests/test_hooks_audit.py
Doku: keine (nur Tests)

### T2 — Generator-Ausgabe gegen echtes frpc (R-2247)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_policy_live.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_policy_live.py) @6920ee99c 2026-12-29T12:57:47+01:00
Review: approve (.ah-out/review/klein-tests-server-18/T2.verdict.json)
Änderung: der Live-Visitor kommt aus `generate_visitor_toml` statt aus einem Handblock; `frpc verify` je Tunnelform (stcp, https mit custom_domains, extra_config).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_live.py
Doku: keine (nur Tests)

### T3 — Lint für Längen-Grenzen in Request-Bodies (R-2248)  [x]
Komponente: server · Dateien: apps/server/tests/test_openapi_string_bounds.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_openapi_string_bounds.py) @c65a25a7e 2026-12-29T13:05:16+01:00
Review: approve (.ah-out/review/klein-tests-server-18/T3.verdict.json)
Änderung: neuer Test nach dem Muster von `test_openapi_integer_bounds.py`: jedes String-/Listenfeld eines Request-Bodies hat eine Grenze oder steht in der Bestandsliste; ein veralteter Listeneintrag ist rot; Selbsttest des Walkers. SPDX-Header.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_openapi_string_bounds.py
Doku: keine (nur Tests)

### T4 — Scheduler-Fixture räumt auf (R-2289)  [x]
Komponente: server · Dateien: apps/server/tests/test_scheduler_reconcile.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_scheduler_reconcile.py) @ed850893e 2026-12-29T13:08:53+01:00
Review: approve (.ah-out/review/klein-tests-server-18/T4.verdict.json)
Änderung: die Fixture leert `_unreadable_warned` davor und danach und fährt den Scheduler im Teardown herunter.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_scheduler_reconcile.py
Doku: keine (nur Tests)

### T5 — `null` je Feld gegen eine bestehende Ressource (R-2244)  [x]
Komponente: server · Dateien: apps/server/tests/test_update_null_matrix.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_update_null_matrix.py) @0917be87b 2026-12-29T13:30:54+01:00
Review: approve (.ah-out/review/klein-tests-server-18/T5.verdict.json)
Änderung: neuer parametrisierter Test über die Felder der Update-Modelle: PUT `{feld: null}` auf eine angelegte Ressource antwortet unter 500, und Liste und Detail danach auch. SPDX-Header.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_update_null_matrix.py
Doku: keine (nur Tests)
