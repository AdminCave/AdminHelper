<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-54 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-54 · Review: am Ende
Spec: docs/features/klein-nachlese-54.md (Roadmap R-2684)
Heavy: none — nur Testcode
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Verzeichnisse der frpc-Tests nur über den Wächter entfernen (R-2684)  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/frpc/tests.rs
Änderung: die `remove_dir_all` am Testende streichen, wo `scratch_dir` das Verzeichnis bewacht; der Aufruf in `scratch_dir` selbst bleibt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- frpc::
Doku: keine (Testcode)
