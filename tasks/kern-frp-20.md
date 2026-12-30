<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-frp-20 — frps-Supervisor und seine Tests in Teile zerlegt — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-20 · Review: pro Task
Spec: docs/features/kern-frp-20.md (Roadmap R-0730)
Heavy: linux-full — frps-Image, Tunnel-Weg
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Supervisor in gesourcte Teile (R-0730)  [x]
Komponente: server · Dateien: apps/frps/frps-supervisor.sh, apps/frps/frps-supervisor/copy.sh, apps/frps/frps-supervisor/process.sh, apps/frps/frps-supervisor/status.sh, apps/frps/frps-supervisor/dashboard.sh, apps/frps/Dockerfile, apps/frps/Dockerfile.dockerignore, .github/workflows/ci.yml, scripts/tests/run.sh, apps/server/tests/test_release_images.py, apps/server/tests/test_ci_changes.py, apps/server/tests/test_frps_policy_image.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor.py tests/test_frps_supervisor_policy.py tests/test_frps_policy_image.py tests/test_release_images.py tests/test_ci_changes.py tests/test_compose_frps.py) @b8acff257 2026-12-29T12:35:14+01:00
Review: approve (.ah-out/review/kern-frp-20/T1.verdict.json)
Änderung: Funktionen unverändert in vier Teile; Dockerfile und `.dockerignore` nehmen den Ordner mit; shellcheck in CI und `run.sh` prüft die Teile als POSIX-sh.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor.py tests/test_frps_supervisor_policy.py tests/test_frps_policy_image.py tests/test_release_images.py tests/test_ci_changes.py tests/test_compose_frps.py
Beweis: wc -l apps/frps/frps-supervisor.sh = 1149 @91e4c38b3 · Dedup-Key: ref:frps:frps-supervisor.sh:large-bash-supervisor
Doku: keine — internes Skript, Aufruf und Verhalten gleich

### T2 — Tests nach Aspekt (R-0730)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_supervisor.py, apps/server/tests/frps_box.py, apps/server/tests/test_frps_supervisor_copy.py, apps/server/tests/test_frps_supervisor_loop.py, apps/server/tests/test_frps_supervisor_dashboard.py, apps/server/tests/test_frps_supervisor_users.py, apps/server/tests/test_frps_supervisor_image.py, apps/server/tests/test_frps_supervisor_policy.py, apps/server/tests/test_frps_policy_image.py, apps/server/tests/test_frps_policy_live.py, apps/server/tests/test_compose_frps.py, apps/server/tests/test_release_images.py, apps/server/tests/test_ci_changes.py, apps/server/tests/shard_weights.toml
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor.py tests/test_frps_supervisor_copy.py tests/test_frps_supervisor_loop.py tests/test_frps_supervisor_dashboard.py tests/test_frps_supervisor_users.py tests/test_frps_supervisor_image.py tests/test_frps_supervisor_policy.py tests/test_frps_policy_image.py tests/test_frps_policy_live.py tests/test_compose_frps.py tests/test_release_images.py tests/test_ci_changes.py) @1cbfef2ff 2026-12-29T13:44:48+01:00
Review: approve (.ah-out/review/kern-frp-20/T2.verdict.json)
Änderung: Die Tests verteilen sich auf sechs Dateien (die Eingabe bleibt in `test_frps_supervisor.py`), der Teststand in `frps_box.py`; die Schreibprobe deckt die Teile neben dem Skript; Importe und Gewichte der Shards ziehen nach.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor.py tests/test_frps_supervisor_copy.py tests/test_frps_supervisor_loop.py tests/test_frps_supervisor_dashboard.py tests/test_frps_supervisor_users.py tests/test_frps_supervisor_image.py tests/test_frps_supervisor_policy.py tests/test_frps_policy_image.py tests/test_frps_policy_live.py tests/test_compose_frps.py tests/test_release_images.py tests/test_ci_changes.py
Beweis: wc -l apps/server/tests/test_frps_supervisor.py = 2848 @91e4c38b3 · Dedup-Key: ref:frps:frps-supervisor.sh:large-bash-supervisor
Doku: keine — nur Tests

### T3 — Leser des Supervisors im Server (R-0730)  [x]
Komponente: server · Dateien: apps/server/tests/test_frp_extra_config.py, apps/server/app/modules/frp/startup_checks.py, apps/server/app/modules/frp/proxy_status.py, apps/server/app/modules/frp/schemas.py, docker-compose.yml, docs/features/kern-frp-20.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frp_extra_config.py tests/test_compose_frps.py) @dd48916f1 2026-12-29T14:01:29+01:00
Review: approve (.ah-out/review/kern-frp-20/T3.verdict.json)
Änderung: Der Test der erlaubten Schlüssel liest das Hauptskript samt Teilen; Kommentare nennen den Teil, in dem die Funktion steht.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_extra_config.py tests/test_compose_frps.py
Beweis: verify.sh server -- tests/test_frp_extra_config.py @f5b4722c9: 34 failed, 86 passed (Abschlussprüfung)
Doku: keine — nur Kommentare und Tests

### T4 — Leser des Supervisors im Web (R-0730)  [x]
Komponente: web · Dateien: apps/web/src/pages/Frp.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips @1d5540ca4 2026-12-29T14:05:51+01:00
Review: approve (.ah-out/review/kern-frp-20/T4.verdict.json)
Änderung: Der Test der Status-Codes liest das Hauptskript samt Teilen.
Verify: bash scripts/dev/verify.sh web --strict
Beweis: apps/web/src/pages/Frp.test.ts:72 @f5b4722c9 (Abschlussprüfung, security: 9 statt 23 Codes)
Doku: keine — nur ein Test

## Entscheidungen
- Kevin 2026-12-29: angenommen, gesourcte Bash-Teile, kein Python.
