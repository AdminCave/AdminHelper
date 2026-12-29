<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-frp-20 — frps-Supervisor und seine Tests in Teile zerlegt — Task-Ledger
Status: bereit · Branch: feature/kern-frp-20 · Review: pro Task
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

## Entscheidungen
- Kevin 2026-12-29: angenommen, gesourcte Bash-Teile, kein Python.
