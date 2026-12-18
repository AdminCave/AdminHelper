# Clippy für den Windows-Code des Desktops — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-14 · Review: am Ende
Spec: docs/features/kern-desktop-14.md (Roadmap R-2230)
Heavy: windows — der Beweis ist der Job rust-windows der PR-CI (kein Windows-Target auf der Dev-Box)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Windows-Code Clippy-sauber  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/Cargo.toml, apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/connection/rdp_logic.rs, apps/desktop/src-tauri/src/models.rs, apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/password.rs, apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/storage.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @2cce291ec 2026-12-18T17:17:35+01:00
Review: am Ende (Branch-Review)
Änderung: R-2230. Die 16 Befunde des Windows-Clippy aus der PR-CI von #832 beheben (unbenutzte Importe und Elemente per cfg enger, unnötige return, Feldzuweisung nach Default, chunks_exact, keyring-core nur wo benutzt). Acht Dateien, weil der Befund über sie verteilt ist; kein Verhalten ändert sich.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (kein Verhalten)

### T2 — rust-windows prüft mit Clippy  [x]
Komponente: server · Dateien: .github/workflows/ci.yml, apps/server/tests/test_ci_workflow.py, docs/developer/cicd.html, docs/en/developer/cicd.html, changelog.d/kern-desktop-14.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_workflow.py) @cccb7ed92 2026-12-18T17:32:49+01:00
Review: am Ende (Branch-Review)
Änderung: R-2230. `cargo clippy --locked --all-targets -- -D warnings` im Job `rust-windows` vor den Tests (Strukturtest in test_ci_workflow.py); CI/CD-Seite DE+EN und Changelog-Fragment.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html, changelog.d/kern-desktop-14.md
Abhängt von: T1; ci-32 gemergt (ändert ci.yml)

## Entscheidungen
- 2026-12-18: R-2046 und R-2163 fahren nicht mit (offene Fragen an Kevin) → kern-desktop-15.
