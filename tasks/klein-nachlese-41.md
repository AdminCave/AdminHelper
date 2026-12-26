# klein-nachlese-41 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-41 · Review: am Ende
Spec: docs/features/klein-nachlese-41.md (Roadmap R-2626)
Heavy: none — eine Zeichengrenze im Diagnosebericht, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Diagnosebericht: Bindestrich hinter dem Home-Pfad (R-2626)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, changelog.d/klein-nachlese-41.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- diagnostics) @2b29d57cd 2026-12-26T06:59:43+01:00
Review: am Ende (Branch-Review)
Änderung: Bindestriche, denen kein Namenszeichen folgt, gelten als Grenze des Home-Pfads; erst der rote Test.
Beweis: apps/desktop/src-tauri/src/diagnostics.rs:383 — `/home/al->x` bleibt unersetzt (security-Nit klein-nachlese-39)
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics
Doku: changelog.d/klein-nachlese-41.md
