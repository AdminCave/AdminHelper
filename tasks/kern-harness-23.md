<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-23 — Zweite Box im Wochenlauf, Token über stdin — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-23 · Review: am Ende
Spec: docs/features/kern-harness-23.md (Roadmap R-2521, R-2460)
Heavy: linux-full — agent_monitoring, desktop_e2e_* und upgrade_path fahren die geänderten Skripte im Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Der Sync lässt den frpc-Sidecar der Box stehen (R-2521)  [x]
Komponente: scripts · Dateien: scripts/vm/rsync-exclude.txt, scripts/vm/tests/test_vm.py
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- update_test) @bc6d74c7e 2026-12-25T16:18:07+01:00
Review: am Ende (Branch-Review)
Änderung: `rsync-exclude.txt` nimmt `/apps/desktop/src-tauri/binaries/` aus. Der Test fährt ein echtes `rsync --delete` aus einem Baum ohne Sidecar.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Beweis: .ah-out/weekly/2026-12-15-0130/w2-head-desktop_e2e_monitoring.log Zeile 162-163 · Dedup-Key: BUG:harness:scripts/tests/heavy.sh:second-box-sidecar
Doku: keine (Test-Harness)

### T2 — Provision-Token der Test-Skripte über stdin, Fehlertexte des Agents (R-2460)  [x]
Komponente: agent · Dateien: scripts/tests/agent_monitoring_test.sh, scripts/tests/desktop_e2e_monitoring.sh, scripts/tests/desktop_e2e_connect_tunnel.sh, scripts/tests/desktop_e2e_workspaces.sh, scripts/tests/upgrade_path_test.sh, apps/agent/cmd/adminhelper-agent/main.go, apps/agent/cmd/adminhelper-agent/provision_cmd_test.go, apps/agent/cmd/adminhelper-agent/box_cli_test.go, apps/agent/internal/provision/provision.go, changelog.d/kern-harness-23.md, apps/agent/cmd/adminhelper-agent/monitor_init_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @029f9240f 2026-12-25T16:23:39+01:00
Review: am Ende (Branch-Review)
Änderung: Die Skripte geben das Token mit `printf | docker … -i` und `--token-stdin`. Fehlt das Geheimnis, nennt der Agent `--token-stdin` bzw. `--api-key-stdin`. Der CLI-Test liest auch die `/agent`-Aufrufe in den übrigen Skripten.
Verify: bash scripts/dev/verify.sh agent --strict
Beweis: security kern-agent-35 2026-12-10 (nit), main@86e1c2b1f Code-Lesung der fünf Skripte
Doku: changelog.d/kern-harness-23.md

## Entscheidungen
- Kevin 2026-12-25: beide Zeilen angenommen, Harness-Pfade eingeschlossen.
