# kern-agent-35 — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-35 · Review: am Ende
Spec: docs/features/kern-agent-35.md (Roadmap R-2024)
Heavy: linux-full — apps/agent (CLI), Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — `--token` und `--api-key` als veraltet markieren  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/main.go, apps/agent/cmd/adminhelper-agent/provision_cmd_test.go, apps/agent/cmd/adminhelper-agent/monitor_init_test.go, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/kern-agent-35.md, tasks/kern-agent-35.md, apps/agent/cmd/adminhelper-agent/docs_cli_test.go, scripts/tests/box_tunnelbox.sh, scripts/tests/box_visitorbox.sh, scripts/tests/box_agentbox.sh, scripts/tests/box_agentbox_rpm.sh, apps/agent/cmd/adminhelper-agent/box_cli_test.go, scripts/tests/box_freebsdbox.sh, scripts/tests/box_opnsensebox.sh
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @3bf0abd85 2026-12-10T13:23:28+01:00
Review: am Ende (Branch-Review)
Änderung: Beide Flags mit `MarkDeprecated` (Hinweis auf Prozessliste und die stdin-Form); Lauf mit Flag
funktioniert und warnt auf stderr, stdin-Form warnt nicht, Hilfe zeigt die Flags nicht. CLI-Tabelle DE+EN und
Changelog-Fragment (R-2024).
Verify: bash scripts/dev/verify.sh agent --strict -- -run "TestProvisionCmd|TestMonitorInit|TestDocs|TestBox"
Doku: docs/admin/agent-deployment.html DE+EN · changelog.d/kern-agent-35.md

## Entscheidungen
