<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-22 — Backup und Restore: Prüfen vor dem Löschen, Staging, Versionen — Task-Ledger
Status: erledigt · Branch: feature/ops-22 · Review: pro Task
Spec: docs/features/ops-22.md (Roadmap R-2097, R-2100, R-2101, R-2220)
Heavy: linux-full — scripts/backup.sh und scripts/restore.sh (Rundlauf backup_restore im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — backup.sh: Staging im Ziel, lesbare Teilarchive, Versionen im Manifest  [x]
Komponente: scripts · Dateien: scripts/backup.sh, scripts/tests/restore_guard_test.sh, tasks/ops-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @07b0f6b59 2026-12-22T07:18:19+01:00
Review: approve (.ah-out/review/ops-22/T1.verdict.json)
Änderung:
- R-2100: `STAGE` entsteht als verborgenes Verzeichnis im Ausgabeverzeichnis (nach `mkdir -p`), nicht in `$TMPDIR`.
- R-2097: `dump_dir` prüft jedes Teilarchiv nach dem Schreiben mit `gzip -t` und `tar tzf` und bricht sonst ab.
- R-2101: Das Manifest nennt `app_version` (Tag von `SERVER_IMAGE` wie `update.sh`), die Alembic-Revisionen beider
  DBs und `pg_version`.
- Tests über den Docker-Stub: Staging nicht in `TMPDIR`, ein kaputtes Teilarchiv bricht ab, die Manifest-Felder
  stehen im Archiv.
Beweis: Projekt-Audit 2026-12-09 OPS-05/08/09 · main@970875b74 scripts/backup.sh:50, :66-77, :328-338
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Doku: → T4

### T2 — restore.sh: Staging neben der Installation, alles prüfen vor der ersten Änderung, env.new außerhalb  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, tasks/ops-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @8ec6e3083 2026-12-22T07:42:08+01:00
Review: approve (.ah-out/review/ops-22/T2.verdict.json)
Änderung:
- R-2100: `STAGE`/`HOLD` im Installationsverzeichnis (übersteuerbar mit `AH_STAGE_DIR`) mit absolutem Pfad
  (Docker-Mounts).
- R-2097: Vor der Rückfrage prüft das Skript jedes innere Teilarchiv mit `gzip -t`/`tar tzf`, die Dumps mit
  `pg_restore -f /dev/null` im Hilfs-Image. Die Pfad- und Link-Prüfung von `server-data.tar.gz` läuft auch vorher. Ein Fehler
  bricht mit „nothing was changed“ ab.
- R-2220: `env.new` entsteht in `HOLD`, nicht im entpackten Archiv.
- Tests: kaputtes inneres Archiv und kaputter Dump brechen vor jedem ändernden Docker-Aufruf ab; ein Archivmitglied
  `env.new` ohne `env.sanitized` wird keine `.env`; Staging nicht in `TMPDIR`.
Beweis: Projekt-Audit 2026-12-09 OPS-05/08/16 · main@970875b74 scripts/restore.sh:44-45, :513-514, :317-318
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Doku: → T4

### T3 — restore.sh: Versionsprüfung vor der Rückfrage, Start mit --wait  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, tasks/ops-22.md, scripts/backup.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @5f45fe1d2 2026-12-22T08:00:05+01:00
Review: approve (.ah-out/review/ops-22/T3.verdict.json)
Änderung:
- R-2101: `app_version` aus dem Manifest wird mit der Installation verglichen (Tag von `SERVER_IMAGE` der
  maßgeblichen env-Datei).
  - Ist das Backup neuer, bricht das Skript vor jeder Änderung ab, mit dem Hinweis auf `update.sh --ref v<version>`.
  - Fehlt eine Seite, gibt es eine Warnung und es geht weiter.
- Der Schlussstart läuft mit `up -d --wait --wait-timeout "${AH_WAIT_TIMEOUT:-600}"`. Ein Fehlschlag meldet „Daten
  eingespielt, Stack nicht gesund“ mit Exit 1.
- Tests: neueres Backup bricht ab; älteres und Manifest ohne Felder laufen (Warnung); `--wait` wird aufgerufen, sein
  Fehlschlag ergibt Exit 1.
Beweis: Projekt-Audit 2026-12-09 OPS-09 · main@970875b74 scripts/restore.sh:669
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Doku: → T4
Abhängt von: T1

### T4 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-22.md, tasks/ops-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @60f149b63 2026-12-22T08:06:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung:
- Betrieb (DE+EN), Backup und Restore:
  - Staging-Ort und `AH_STAGE_DIR`
  - Prüfung vor jeder Änderung
  - Versionsfelder und Abbruch bei neuerem Backup
  - Warten auf gesunden Stack
- Changelog-Fragment (umlautfrei).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Dateien
Task-Review: am Ende
Abhängt von: T1, T2, T3

### T5 — Abschlussprüfung: Compose-Prüfung und Backup-Doku  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, docs/admin/betrieb.html, docs/en/admin/operations.html, docs/admin/installation.html, docs/en/admin/installation.html, changelog.d/ops-22.md, tasks/ops-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @281a402d7 2026-12-22T08:41:59+01:00
Review: approve (.ah-out/review/ops-22/T5.verdict.json)
Änderung: Funde der Branch-Prüfung: `restore.sh` prüft vor der Rückfrage wie `install.sh`/`update.sh`, ob `docker compose up` `--wait` und `--wait-timeout` kennt (Compose v2.17+), sonst Abbruch ohne Änderung; Installationsseiten nennen `restore.sh` bei v2.17+. Backup-Absatz DE+EN: Staging heißt `.adminhelper-stage-<ts>.*`, Zielordner braucht Platz für das Doppelte, ein abgebrochenes Backup lässt es liegen; Changelog nachgezogen. Nits: `pg_restore`-Fehlerzeile durch `cat -v`, Stub-Kommentar `pg_restore -f /dev/null`.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Doku: die genannten Seiten
Abhängt von: T4

## Entscheidungen
- Die Doku-Seiten teilt der Zug mit feature/kern-frp-16 (#801), aber in anderen Abschnitten (dort Zeile 367/404,
  hier Backup/Restore um Zeile 91–110). Ein Konflikt wird beim Merge gelöst, darum kein Verschieben.
- Kevin 2026-12-22: dritte Prüfrunde für T1 (Inode-Fix am Staging) erlaubt.
