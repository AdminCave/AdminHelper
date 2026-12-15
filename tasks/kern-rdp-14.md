<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# Desktop: SFTP-Überschreiben ohne Datenverlust — Task-Ledger
Status: geplant · Branch: feature/kern-rdp-14 · Review: am Ende
Spec: docs/features/kern-rdp-14.md (Roadmap R-2056)
Heavy: none — nur der SFTP-Upload im Desktop-Backend, real gegen OpenSSHs sftp-server in cargo test; keine Journey, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2056: Überschreiben legt das Ziel beiseite statt es zu entfernen  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-14.md
Änderung: Mit `overwrite` und einer Datei als Ziel benennt der Upload das Ziel nach dem letzten Byte auf `.<name>.ah-old` um (eine alte Sicherung dort vorher weg), dann die Teildatei aufs Ziel; scheitert das, geht die Sicherung zurück, sonst wird sie entfernt. Neuer Test gegen sftp-server: die Teildatei verschwindet während des Uploads, das Umbenennen scheitert, die alte Datei steht unverändert da und keine Sicherung bleibt; erst rot.
Beweis: Projekt-Audit 2026-12-09 DSR-05, main@970875b74 sftp.rs:528-539 (heute :583-594)
Dedup-Key: bug:desktop:sftp.rs:audit-2026-12-09-dsr-05
Semantik: docs/developer/desktop.html, SFTP-Absatz: „Ein abgebrochener Upload lässt die alte Datei stehen“
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- sftp::
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-14.md

## Entscheidungen
