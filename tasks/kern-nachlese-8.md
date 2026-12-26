<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-nachlese-8 — Nachlese: Nits aus ops-27 und den Kern-Zügen vom 2026-12-25 — Task-Ledger
Status: erledigt · Branch: feature/kern-nachlese-8 · Review: pro Task
Spec: docs/features/kern-nachlese-8.md (Roadmap R-2594, R-2599)
Heavy: linux-full — restore.sh, frps-Image, Server-API
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Neuer Benutzer: Antwort ohne zweites Lesen (R-2599)  [x]
Komponente: server · Dateien: apps/server/app/modules/users/service.py, apps/server/tests/test_audit_after_sync.py, changelog.d/kern-nachlese-8.md, apps/server/app/modules/users/router.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_audit_after_sync.py tests/test_users.py tests/test_users_service.py tests/test_auth.py tests/test_bootstrap.py tests/test_bootstrap_workers.py) @1094452e3 2026-12-25T21:51:14+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T1.verdict.json)
Änderung: `create_user` gibt den Benutzer mit den Werten von vor dem Commit zurück; `POST /api/users` und der Bootstrap antworten damit auch, wenn die Zeile inzwischen gelöscht ist.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit_after_sync.py tests/test_users.py tests/test_users_service.py tests/test_auth.py tests/test_bootstrap.py tests/test_bootstrap_workers.py
Doku: changelog.d/kern-nachlese-8.md

### T2 — restore.sh: letzte SERVER_IMAGE-Zeile, Sperre in drei Skripten gleich (R-2594)  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-nachlese-8.md, changelog.d/ops-24.md, scripts/backup.sh, scripts/update.sh, scripts/diagnostics.sh, scripts/tests/diagnostics_test.sh, docs/features/kern-nachlese-8.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test diagnostics_test update_test doc_smoke_test) @04cd279e1 2026-12-25T22:16:42+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T2.verdict.json)
Änderung: `backup.sh`, `restore.sh`, `update.sh` und `diagnostics.sh` nehmen die letzte Zeile wie Compose; ein Test vergleicht `ops_lock_open` der drei Skripte; die Doku nennt die Umgebung vor der `.env`.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test diagnostics_test update_test doc_smoke_test
Doku: docs/admin/betrieb.html DE+EN · changelog.d/kern-nachlese-8.md

### T3 — frps-Healthcheck: Lesefrist dreimal je Runde (R-2599)  [x]
Komponente: server · Dateien: apps/frps/frps-supervisor.sh, apps/server/tests/test_frps_supervisor.py, changelog.d/kern-nachlese-8.md, docs/admin/betrieb.html, docs/en/admin/operations.html, docs/features/kern-nachlese-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor.py -k health) @720fbbece 2026-12-25T22:27:16+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T3.verdict.json)
Änderung: Die Grenze für den Heartbeat rechnet `FRPS_READ_SECONDS` dreimal, der Kommentar nennt die drei Abfragen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor.py -k health
Doku: docs/admin/betrieb.html DE+EN · changelog.d/kern-nachlese-8.md

### T4 — box_space.sh meldet ein gescheitertes Löschen; Kommentar in release.yml (R-2599)  [x]
Komponente: scripts · Dateien: scripts/vm/box_space.sh, scripts/tests/iter_flags_test.sh, .github/workflows/release.yml, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- iter_flags_test update_test) @9d892246f 2026-12-25T22:46:56+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T4.verdict.json)
Änderung: Scheitert `rm`, kommt trotzdem die Warnung mit dem Weg zur neuen Box. Zwei Tests halten fest, dass `update.sh` die letzte Zeile `SERVER_IMAGE=` liest (T2). Der Kommentar in `release.yml` nennt, wen der Eigentümer im Archiv betrifft.
Verify: bash scripts/dev/verify.sh scripts --strict -- iter_flags_test update_test
Doku: keine (Test-Harness, Kommentar)

### T5 — Agent: Test für den Fehlertext von Run, Kommentar an extras (R-2599)  [x]
Komponente: agent · Dateien: apps/agent/internal/provision/provision_test.go, apps/agent/internal/service/install_plan.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @04f8d6cfc 2026-12-25T22:53:32+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T5.verdict.json)
Änderung: Ein Test hält den Text bei fehlenden Angaben fest; der Kommentar an `extras` nennt den Lizenztext.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Test, Kommentar)

### T6 — Desktop: Tests und Kommentare (R-2599)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/ssh.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/diagnostics.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @4462ed1f6 2026-12-25T23:06:57+01:00
Review: approve (.ah-out/review/kern-nachlese-8/T6.verdict.json)
Änderung: Test für einen Link an Stelle des Workspace-Ordners; der Test der Anonymisierung stellt die Nummer nach vorn; Kommentare umbrochen und berichtigt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (Tests, Kommentare)

## Entscheidungen
- Der Branch steht auf feature/ops-27, feature/kern-server-24 und feature/ci-35: Sie ändern dieselben Dateien. Der PR folgt nach ihrem Merge.
