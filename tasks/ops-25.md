<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-25 — Betriebsskripte: Sperre gegen parallele Läufe, Backups begrenzen — Task-Ledger
Status: erledigt · Branch: feature/ops-25 · Review: pro Task
Spec: docs/features/ops-25.md (Roadmap R-2098, R-2229)
Heavy: linux-full — scripts/update.sh, backup.sh, restore.sh (Schritte backup_restore und Update-Pfad im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Eine Sperre für update.sh, backup.sh und restore.sh (R-2098)  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/backup.sh, scripts/restore.sh, scripts/tests/restore_guard_test.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test update_test) @aed6a6155 2026-12-22T10:59:27+01:00
Review: approve (.ah-out/review/ops-25/T1.verdict.json)
Änderung: Jedes der drei Skripte nimmt vor der ersten Änderung `flock -n` auf eine Sperrdatei im Installationsverzeichnis; ist sie belegt, bricht es ohne Änderung ab und nennt den Grund. Ein Kindlauf (`update.sh` → `backup.sh`, Neustart von `update.sh`) erbt die Sperre über eine Umgebungsvariable. Tests: zweiter Lauf bei gehaltener Sperre bricht ab und ändert nichts, Kindlauf läuft, Sperre ist nach dem Lauf frei.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test update_test
Beweis: main@970875b74 Code-Lesung scripts/update.sh:881, scripts/restore.sh:518, scripts/backup.sh:50 (Audit OPS-06) · Dedup-Key: bug:scripts:update.sh:audit-2026-12-09-ops-06
Doku: → T3

### T2 — backup.sh --keep N, Hinweis im Update (R-2229)  [x]
Komponente: scripts · Dateien: scripts/backup.sh, scripts/update.sh, scripts/tests/restore_guard_test.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test update_test) @5811d52e8 2026-12-22T11:43:15+01:00
Review: approve (.ah-out/review/ops-25/T2.verdict.json)
Änderung: `backup.sh --keep N` löscht nach einem erfolgreichen Backup die ältesten `adminhelper-backup-*.tar.gz` im Zielordner bis auf N (N ≥ 1, ungültiges N bricht vor dem Backup ab). `update.sh` nennt nach dem Backup die Zahl der Vollbackups und ab mehr als drei den Befehl `./scripts/backup.sh --keep N`; es löscht nichts (Kevin 2026-12-22).
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test update_test
Doku: → T3
Abhängt von: T1

### T3 — Doku: Sperre und --keep (R-2098, R-2229)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-25.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @ab2dfc1a3 2026-12-22T11:48:57+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Abschnitt Backup (DE+EN) nennt die Sperre, `--keep N` und den Hinweis des Updates; der Satz, dass kein Skript Backups wegräumt, wird ersetzt. Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
