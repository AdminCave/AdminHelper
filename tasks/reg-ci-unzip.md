# Windows-Runner ohne unzip — Task-Ledger
Status: erledigt · Branch: feature/reg-ci-unzip · Review: am Ende
Spec: Roadmap R-2446
Heavy: none — reine CI-Schritte; Beweis sind die Windows-Jobs der PR-CI (agent-windows, rust-windows)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — frpc-Archiv auf Windows ohne unzip entpacken  [x]
Komponente: server · Dateien: .github/workflows/ci.yml, .github/workflows/release.yml, apps/server/tests/test_ci_workflow.py, tasks/reg-ci-unzip.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @0e633fb20 2026-12-10T05:38:36+01:00
Review: am Ende (Branch-Review)
Änderung: R-2446: Das Windows-Image der Runner bringt seit 2026-12-10 kein `unzip` mehr mit. agent-windows und
rust-windows (ci.yml) sowie desktop-windows (release.yml) entpacken das geprüfte frpc-Archiv mit
`pwsh Expand-Archive`. Ein Test verbietet `unzip` in den Schritten der Windows-Jobs aller Workflows.
Beweis: run 48470106404 (main@0879f53, rust-windows) und 48469214569 (merge_group #777, agent-windows): `unzip: command not found`, exit 127
Dedup-Key: reg:ci:.github/workflows/ci.yml:unzip
HEAD: 226d22db6
Semantik: docs/developer/cicd.html, Tabelle der Workflows: ci.yml „Lint &amp; Tests aller Komponenten“; die Windows-Jobs sollen auf dem Runner laufen, nicht an einem fehlenden Werkzeug scheitern.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py
Doku: keine (CI-intern, kein dokumentiertes Verhalten ändert sich)

## Entscheidungen
- Kevin 2026-12-10: R-2446 bauen; die Session reiht den Workflow-PR selbst ein.
