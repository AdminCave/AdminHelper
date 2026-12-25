<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-27 — Betriebsskripte: Nachlese zu Restore, Sperre und Meldungen — Task-Ledger
Status: erledigt · Branch: feature/ops-27 · Review: pro Task
Spec: docs/features/ops-27.md (Roadmap R-2528, R-2536, R-2537, R-2538, R-2539, R-2542, R-2544)
Heavy: linux-full — scripts/update.sh, backup.sh, restore.sh (backup_restore und upgrade_path im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Restore: Versionsprüfung gegen die geltende .env, Staging-Ordner samt Vorfahren (R-2536, R-2537, R-2538, R-2539)  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, docs/features/ops-22.md, tasks/ops-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test) @1e648ec98 2026-12-25T15:23:54+01:00
Review: approve (.ah-out/review/ops-27/T1.verdict.json)
Änderung: Die Versionsprüfung läuft, sobald feststeht, ob die `.env` des Backups gilt. `semver` nimmt nur eine einzelne Zeile. `stage_base_ok` prüft auch die Ordner darüber, der Rückfall auf `TMPDIR` läuft durch dieselbe Prüfung. Der Test w4 prüft die Frage, die unter `--yes` wirklich käme; Spec und Ledger ops-22 nennen `pg_restore -f /dev/null`.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Beweis: feature/ops-22@225ce7fc4 Prüfer-Funde, main@10b2a86f9 Code-Lesung scripts/restore.sh (Versionsprüfung vor FRESH) · Dedup-Key: BUG:scripts:restore.sh:version_check_fresh
Doku: → T4

### T2 — Sperrdatei und --keep über den geöffneten Deskriptor (R-2542, R-2544)  [x]
Komponente: scripts · Dateien: scripts/backup.sh, scripts/restore.sh, scripts/update.sh, .gitignore, scripts/tests/restore_guard_test.sh, scripts/tests/update_test.sh, scripts/tests/gitignore_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test update_test gitignore_test) @d3eec044f 2026-12-25T15:56:29+01:00
Review: approve (.ah-out/review/ops-27/T2.verdict.json)
Änderung: Die drei Skripte legen die Sperrdatei ohne Folgen eines Links an, öffnen sie einmal nur lesend und vergleichen Gerät und Inode mit dem Namen. `--keep` löscht über den zu Beginn geöffneten Zielordner. `backup_count` zählt nur eigene Archive in der Form von `backup.sh`. `restore.sh` prüft vor der Sperre, dass eine Compose-Datei da ist. `.gitignore` nimmt `.adminhelper-ops.lock` auf.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test update_test gitignore_test
Doku: → T4
Abhängt von: T1

### T3 — Meldungen von update.sh und diagnostics.sh (R-2528)  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/diagnostics.sh, scripts/tests/update_test.sh, scripts/tests/diagnostics_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- update_test diagnostics_test) @5f20d029b 2026-12-25T16:22:33+01:00
Review: approve (.ah-out/review/ops-27/T3.verdict.json)
Änderung: Die Warnung zu `.shipped-paths` nennt, was das nächste Update wirklich tut. Unter einem Tag Restlaufzeit steht „less than a day“ statt „0 days“; die Frist läuft ab dem Bau des Release. Scheitert `docker compose ps` oder `docker inspect` in `update.sh`, bricht es mit einer Meldung ab.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test diagnostics_test
Doku: → T4
Abhängt von: T2

### T4 — Doku und Changelog (R-2528, R-2537, R-2538)  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-24.md, changelog.d/ops-27.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @21c11a73f 2026-12-25T16:26:18+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `agent-install.sh` gibt apts Angabe wieder, seit wann das Repo abgelaufen ist, kein Datum. Der Betrieb nennt die Regel für den Staging-Ordner beim Restore. Changelog-Eintrag.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/ und docs/en/admin/ DE+EN, changelog.d/ops-27.md
Task-Review: am Ende
Abhängt von: T3

## Entscheidungen
- Kevin 2026-12-25: die sieben Zeilen angenommen, ops-27 darf `update.sh` ändern.
- T3: Die Liste in `.shipped-paths` bleibt nach `--ref` auf ein Release ohne diese Mechanik auf dem Stand davor stehen. Das ist unverändert und führt nur dazu, dass ein altes Skript liegen bleiben kann; kein Eingriff.
- T3: `pg18_target` setzt `PG_CID` auf den neu gestarteten Container. Der Dump liest `PG_CID` vorher, danach braucht ihn nur der neue Cluster.
