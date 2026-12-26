# klein-nachlese-40 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-40 · Review: pro Task
Spec: docs/features/klein-nachlese-40.md (Roadmap R-2627, R-2621, R-2623, R-2625)
Heavy: none — CI-Dateien, Tests und das Lesen eines Zustands in einer Route, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — CI: Image-Pull und -Build einmal wiederholen, nightly-Gruppe und Wortlaut (R-2627, R-2621)  [x]
Komponente: server · Dateien: .github/workflows/ci.yml, .github/workflows/nightly.yml, docs/developer/cicd.html, docs/en/developer/cicd.html, apps/server/tests/test_ci_workflow.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_workflow.py tests/test_release_images.py tests/test_ci_changes.py) @967ae78f4 2026-12-26T04:44:51+01:00
Review: approve (.ah-out/review/klein-nachlese-40/T1.verdict.json)
Änderung: ein gescheiterter Image-Pull und Image-Build läuft nach einer Pause ein zweites Mal; `nightly.yml` bekommt eine
`concurrency`-Gruppe wie `ci.yml`; Auslöser und Doku nennen `pg-backup.sh`; der ops-scripts-Kommentar stimmt wieder.
Beweis: ci.yml Lauf 51886062742, Job `ca-issuer image (build only)`, HEAD auf das Basis-Image mit 502.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py tests/test_release_images.py tests/test_ci_changes.py
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

### T2 — Skript-Tests: zwei Lücken aus den Prüfer-Nits (R-2621)  [x]
Komponente: scripts · Dateien: scripts/tests/release_sign_test.sh, scripts/tests/third_party_inventory_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @9f6cb2802 2026-12-26T05:17:55+01:00
Review: approve (.ah-out/review/klein-nachlese-40/T2.verdict.json)
Änderung: nach dem abgelehnten base64-Secret prüft der Test auch den Rest im TMPDIR, gpg schreibt nichts auf die
Konsole; der pip-Abbruch gilt auch beim Werkzeug-Install, und `go.log` wird geprüft.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (Tests)

### T3 — Server: Hook-Zeitschranke ohne Worker-Start (R-2623)  [x]
Komponente: server · Dateien: apps/server/tests/test_hook_isolation.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_hook_isolation.py) @8bd08464e 2026-12-26T06:40:20+01:00
Review: approve (.ah-out/review/klein-nachlese-40/T3.verdict.json)
Änderung: die Schranke misst nicht mehr den Worker-Start mit: Vergleich gegen einen Lauf ohne Hintergrundprozess,
sonst eine Schranke klar unter dem 40-s-Schlaf.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_hook_isolation.py
Doku: keine (Test)

### T4 — Monitoring: PUT meldet running aus der eigenen Änderung (R-2625)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_checks_crud.py, changelog.d/klein-nachlese-40.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_checks_crud.py) @2e86122e2 2026-12-26T06:44:46+01:00
Review: approve (.ah-out/review/klein-nachlese-40/T4.verdict.json)
Änderung: `update_check` bestimmt `running` vor dem Commit, wie `toggle_check`; erst der rote Test.
Beweis: apps/monitoring/app/routers/checks.py:653 liest `check_runs` nach `db.commit()`.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_checks_crud.py
Doku: changelog.d/klein-nachlese-40.md
