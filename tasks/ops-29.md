<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-29 — backup.sh verschlüsselt das Archiv auf Wunsch — Task-Ledger
Status: erledigt · Branch: feature/ops-29 · Review: am Ende
Spec: docs/features/ops-29.md (Roadmap R-0630)
Heavy: linux-full — Backup- und Restore-Pfad; backup_restore fährt den Klartext-Weg gegen den echten Stack
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — `--age` und `--gpg` (R-0630)  [x]
Komponente: scripts · Dateien: scripts/backup.sh, scripts/restore.sh, scripts/update.sh, scripts/tests/restore_guard_test.sh, scripts/tests/update_test.sh, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-29.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test update_test doc_smoke_test) @23cba1b27 2026-12-29T11:56:41+01:00
Review: am Ende (Branch-Review)
Änderung: `backup.sh` verschlüsselt das Archiv für einen age- oder GPG-Empfänger, prüft Werkzeug und Empfänger vorher und zählt verschlüsselte Archive bei `--keep` mit; `update.sh` zählt sie ebenso; `restore.sh` nennt den Befehl zum Entschlüsseln.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test update_test doc_smoke_test
Beweis: scripts/backup.sh:502 @91e4c38b3 (Code-Lesung) · Dedup-Key: idee:ops:backup.sh:optional-encryption
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-29.md

## Entscheidungen
- Kevin 2026-12-29: angenommen, optional per Flag, dazu Doku.
- 2026-12-29: `restore.sh` entschlüsselt nicht selbst: der private Schlüssel gehört nicht auf den Host.
