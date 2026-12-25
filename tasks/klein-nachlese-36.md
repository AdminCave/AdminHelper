# Nachlese 36 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-36 · Review: pro Task
Spec: docs/features/klein-nachlese-36.md (Roadmap R-2583, R-2584, R-2580, R-2575, R-2582, R-2601, R-2603)
Heavy: linux-full — Desktop-Backend (diagnostics.rs) und E2E-Skripte, Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Home-Pfad auch vor Punkt plus Satzzeichen ersetzen (R-2583)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, changelog.d/klein-nachlese-36.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- diagnostics) @e5bce2772 2026-12-25T19:06:07+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T1.verdict.json)
Änderung: Ein Punkt hinter dem Home-Pfad gehört nur dann zum Namen, wenn ein Zeichen eines Dateinamens folgt; vor `.)`, `."` und `...` wird ersetzt. Testfälle dazu, erst rot.
Beweis: reviewer klein-nachlese-35 T6 2026-12-25 · apps/desktop/src-tauri/src/diagnostics.rs:196
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics
Doku: changelog.d/klein-nachlese-36.md

### T2 — Fristen der Desktop-UI-Tests für belastete Rechner (R-2584)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/vitest.config.ts, apps/desktop/ui/vitest.setup.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/pages/Notifications.test.ts src/mockups/monitoring-neu/views/limits.test.ts src/mockups/monitoring-neu/views/overview.test.ts) @c7162cf0a 2026-12-25T21:39:15+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T2.verdict.json)
Änderung: `hookTimeout` und `testTimeout` 90 s (die Fristen sind Obergrenzen, keine Zusicherung). Dauerlauf 50/50 der drei genannten Testdateien im Commit-Body.
Beweis: arch-monitoring-neu-p2c T13 2026-12-25 · Last ~23 auf 8 Kernen: 3 failed, 3794 passed
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/pages/Notifications.test.ts src/mockups/monitoring-neu/views/limits.test.ts src/mockups/monitoring-neu/views/overview.test.ts
Doku: keine (nur Testkonfiguration)

### T3 — Compose-Projekt und gleichnamiger Container: Doku und Test (R-2580)  [x]
Komponente: monitoring · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, apps/monitoring/tests/test_check_engine.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_check_engine.py) @ebeadb538 2026-12-25T21:41:21+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T3.verdict.json)
Änderung: Doku-Satz „Heißen beide gleich, gibt es nur die Instanz des Projekts“ DE+EN; im Test `test_only_a_probe_reports_the_same_run_again` bekommt der Zustand `ok_count=0`, damit er ohne den Fix an seiner Assertion rot wird.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_engine.py
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html

### T7 — Scheduler-Test verlangt den Cleanup-Job (R-2580)  [x]
Komponente: server · Dateien: apps/server/tests/test_scheduler_schema_gate.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_scheduler_schema_gate.py) @b7ee47a74 2026-12-25T21:42:35+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T7.verdict.json)
Änderung: Der Scheduler-Test verlangt, dass `main()` `schedule_monitoring_cleanup` aufruft.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_scheduler_schema_gate.py
Doku: keine (nur Testcode)

### T4 — testpki-Import in seinen Block (R-2575)  [x]
Komponente: agent · Dateien: apps/agent/internal/httpclient/cafp_test.go, apps/agent/internal/httpclient/httpclient_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @cf358695e 2026-12-25T21:49:10+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T4.verdict.json)
Änderung: Der `testpki`-Import steht nicht mehr im Block der Standardbibliothek.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T5 — E2E-Selektoren, Wartezeit und Klick-Kommentare (R-2582)  [x]
Komponente: desktop-e2e desktop-ui · Dateien: apps/desktop/e2e/test/unit/app-args.test.js, apps/desktop/e2e/test/lib/live.js, apps/desktop/e2e/test/specs/rdp-embedded.live.js, apps/desktop/e2e/test/specs/settings-enroll.live.js, apps/desktop/e2e/test/specs/ssh-connect.live.js, apps/desktop/e2e/test/specs/two-installations.workspaces.js, apps/desktop/ui/src/components/AppShell.svelte, changelog.d/klein-nachlese-35.md, changelog.d/klein-nachlese-36.md, apps/desktop/ui/src/components/AppShell.shell.test.ts
Evidenz: run.sh[quick] desktop-e2e desktop-ui: 2 passed, 0 failed, 16 skipped, 0 test-skips @cd16f0f9f 2026-12-25T22:09:39+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T5.verdict.json)
Änderung: Die 4 Nits: `waitFor` im Unit-Test mit 30 s; der Einstellungen-Knopf bekommt `data-nav` und die Specs wählen ihn darüber; die zwei falschen Kommentare „like click“; der Grund für die zwei JS-Klicks im Kommentar. Dazu entfallen die Einträge in `changelog.d/klein-nachlese-35.md` und `-36.md`: die Home-Pfad-Ersetzung ist noch in keinem Release, der Eintrag zu R-2043/R-2438 beschreibt sie schon.
Verify: bash scripts/dev/verify.sh desktop-e2e desktop-ui --strict
Doku: keine (nur Tests)

### T6 — Probe-Tests: überflüssiger Stub und Warten ohne Frist (R-2601)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/sensor_net_test.go, apps/agent/internal/probe/peer_linux_test.go, apps/agent/internal/probe/peer_freebsd_test.go, apps/agent/internal/probe/listen_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @b5f507271 2026-12-25T22:16:52+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T6.verdict.json)
Änderung: Nach dem Merge von #877: der zweite `publishedPorts`-Stub entfällt; die drei nackten `<-accepted` warten mit Frist.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T8 — Schemathesis-Tests lassen den Alert-Pool des Prozesses offen (R-2603)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_schemathesis.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_schemathesis.py tests/test_template_overrides.py) @e6f3f07d1 2026-12-25T22:25:12+01:00
Review: approve (.ah-out/review/klein-nachlese-36/T8.verdict.json)
Änderung: Die Fixture der Schemathesis-Tests gibt jedem Fall einen eigenen `check_engine._alert_pool`; der Stop der App im Test beendet damit nicht mehr den Pool des Prozesses.
Beweis: `pytest tests/test_schemathesis.py tests/test_template_overrides.py` im selben Prozess: `test_a_start_leaves_the_alert_pool_of_the_process_open` rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_schemathesis.py tests/test_template_overrides.py
Doku: keine (nur Tests)

## Entscheidungen
