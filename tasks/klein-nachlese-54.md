<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-54 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-54 · Review: am Ende
Spec: docs/features/klein-nachlese-54.md (Roadmap R-2684)
Heavy: none — nur Testcode
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Verzeichnisse der frpc-Tests nur über den Wächter entfernen (R-2684)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/frpc/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- frpc::) @6db4c4ea8 2026-12-31T17:43:11+01:00
Review: am Ende (Branch-Review)
Änderung: die `remove_dir_all` am Testende streichen, wo `scratch_dir` das Verzeichnis bewacht; der Aufruf in `scratch_dir` selbst bleibt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- frpc::
Doku: keine (Testcode)
