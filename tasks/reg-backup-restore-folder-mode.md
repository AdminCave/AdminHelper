<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# reg-backup-restore-folder-mode — Task-Ledger
Status: erledigt · Branch: feature/reg-backup-restore-folder-mode · Review: am Ende
Spec: Roadmap R-1859
Heavy: linux-full — der Schritt backup_restore ist im Sammellauf rot; der Fix beweist sich vor dem Merge mit `bash scripts/tests/run.sh all --strict --step backup_restore` auf einer Pool-Box
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-29 R-1859: angenommen, Regression bestätigt; die Prüfung in `restore.sh` bleibt streng (Gruppen-Schreibrecht gilt als fremd), der Fix gehört in den Test; Beweis `--step backup_restore` auf einer Pool-VM.

### T1 — R-1859: backup_restore legt die Backup-Ordner nur für den Aufrufer an  [x]
Komponente: scripts · Dateien: scripts/tests/backup_restore_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @1d79d595f 2026-11-29T11:53:09+01:00
Review: am Ende (Branch-Review)
Änderung: `backup_restore_test.sh:65` und `:175` legen `bk` und `bk2` mit `mkdir -m 700` an statt mit dem umask des Hosts (auf der VM 002, Modus 775). Seit 66dcee79c (#701) verweigert `restore.sh:68` ein Archiv in einem Ordner, den die Gruppe beschreiben darf.
Beweis: Sammellauf 2026-11-28-0130 (unbestaetigt, 3x rot) · `[restore] FEHLER: Ordner …/bk ist fuer andere beschreibbar (Modus 775)` · grün 2026-11-27 @6b4cdd3d9, rot ab 73c241dc5 (Merge #701)
Dedup-Key: reg:scripts:backup_restore_test.sh:bk-folder-mode
Semantik: docs/admin/betrieb.html:109 — „Das Archiv muss dem Aufrufer oder root gehören, darf für niemanden sonst beschreibbar sein und nicht in einem Ordner liegen, den andere ohne Sticky-Bit beschreiben dürfen.“
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Test)
