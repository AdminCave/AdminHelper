# kern-agent-35 — Task-Ledger
Status: geplant · Branch: feature/kern-agent-35 · Review: am Ende
Spec: docs/features/kern-agent-35.md (Roadmap R-2024)
Heavy: linux-full — apps/agent (CLI), Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — `--token` und `--api-key` als veraltet markieren  [ ]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/main.go, apps/agent/cmd/adminhelper-agent/provision_cmd_test.go, apps/agent/cmd/adminhelper-agent/monitor_init_test.go, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/kern-agent-35.md, tasks/kern-agent-35.md
Änderung: Beide Flags mit `MarkDeprecated` (Hinweis auf Prozessliste und die stdin-Form); Lauf mit Flag
funktioniert und warnt auf stderr, stdin-Form warnt nicht, Hilfe zeigt die Flags nicht. CLI-Tabelle DE+EN und
Changelog-Fragment (R-2024).
Verify: bash scripts/dev/verify.sh agent --strict -- -run "TestProvisionCmd|TestMonitorInit|TestDocs"
Doku: docs/admin/agent-deployment.html DE+EN · changelog.d/kern-agent-35.md

## Entscheidungen
