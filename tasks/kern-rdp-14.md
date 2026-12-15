<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# Desktop: SFTP-Überschreiben ohne Datenverlust — Task-Ledger
Status: erledigt · Branch: feature/kern-rdp-14 · Review: am Ende
Spec: docs/features/kern-rdp-14.md (Roadmap R-2056)
Heavy: none — nur der SFTP-Upload im Desktop-Backend, real gegen OpenSSHs sftp-server in cargo test; keine Journey, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2056: Überschreiben legt das Ziel beiseite statt es zu entfernen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-14.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- sftp::) @b814ba9d8 2026-12-15T16:25:40+01:00
Review: am Ende (Branch-Review)
Änderung: Mit `overwrite` und einer Datei als Ziel benennt der Upload das Ziel nach dem letzten Byte auf `.<name>.ah-old` um (eine alte Sicherung dort vorher weg), dann die Teildatei aufs Ziel; scheitert das, geht die Sicherung zurück, sonst wird sie entfernt. Neuer Test gegen sftp-server: die Teildatei verschwindet während des Uploads, das Umbenennen scheitert, die alte Datei steht unverändert da und keine Sicherung bleibt; erst rot.
Beweis: Projekt-Audit 2026-12-09 DSR-05, main@970875b74 sftp.rs:528-539 (heute :583-594)
Dedup-Key: bug:desktop:sftp.rs:audit-2026-12-09-dsr-05
Semantik: docs/developer/desktop.html, SFTP-Absatz: „Ein abgebrochener Upload lässt die alte Datei stehen“
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- sftp::
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-14.md

### T2 — R-2056: Test für eine liegengebliebene Sicherung ohne Ziel (Abschlussprüfung)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- sftp::) @3a92cfb49 2026-12-15T16:41:14+01:00
Review: am Ende (Branch-Review)
Änderung: Neuer Test gegen sftp-server: `overwrite` ohne Ziel, aber mit `.<name>.ah-old`; der Upload gelingt, die Sicherung bleibt unverändert (Mutante, die sie immer löscht, wird rot). Doku nennt, dass die alte Datei nach einem Abbruch zwischen den Umbenennungen unter `.<name>.ah-old` liegt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- sftp::
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html

## Entscheidungen
