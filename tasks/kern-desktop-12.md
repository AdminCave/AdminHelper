<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-12 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-12 · Review: am Ende
Spec: docs/features/kern-desktop-12.md (Roadmap R-2050, R-2177, R-2179)
Heavy: linux-full — Desktop-Journeys (Workspace löschen, öffnen, Doku-Link)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Purge nach der Frist weiter beaufsichtigen (R-2050)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-12.md, apps/desktop/src-tauri/src/commands.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @2320aa342 2026-12-14T17:18:03+01:00
Review: am Ende (Branch-Review)
Änderung: `DELETE_GUARD` wird ein Token (Mutex + Condvar); überzieht der Purge die Frist, gehen Kind und Token an einen Wächter-Thread, der auf das Ende wartet, bei einem Lösch-Exit-Code `unregister` ruft und erst dann das Token freigibt. Die Meldung sagt, dass der Purge weiterläuft. Test: ein Purge, der nach der Frist endet, nimmt den Eintrag aus der Registry; ein zweiter Delete wartet auf ihn.
Beweis: Projekt-Audit 2026-12-09 (DSC-06), main@96264746b launcher.rs:273-303, 75.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- launcher::
Doku: docs/developer/desktop.html DE+EN (Löschen), changelog.d/kern-desktop-12.md

### T2 — Nach einem Update das neue Programm starten (R-2177)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-12.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @a19a87d4a 2026-12-14T17:14:57+01:00
Review: am Ende (Branch-Review)
Änderung: `AppSpawner::new` nimmt unter Linux den Pfad ohne den Zusatz ` (deleted)`, wenn es ihn gibt; reine Funktion mit Test.
Beweis: Projekt-Audit 2026-12-09 (DSC-12), main@96264746b launcher.rs:544-549.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- launcher::
Doku: docs/developer/desktop.html DE+EN, changelog.d/kern-desktop-12.md

### T3 — Doku-Links auf die installierte Version (R-2179)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/doc_link.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-12.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @0cb83a93c 2026-12-14T17:13:11+01:00
Review: am Ende (Branch-Review)
Änderung: `DOCS_BASE` aus `CARGO_PKG_VERSION`: `blob/v<version>/docs/`; Tests nehmen die Version.
Beweis: Projekt-Audit 2026-12-09 (DSC-14), main@96264746b doc_link.rs:12-13.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- doc_link::
Doku: docs/developer/desktop.html DE+EN (open_doc), changelog.d/kern-desktop-12.md

### T4 — Registry-Einträge ohne Verzeichnis beim Start räumen (R-2050, Branch-Prüfung)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/main.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-12.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @8fec0894f 2026-12-14T17:37:42+01:00
Review: am Ende (Branch-Review)
Änderung: Endet der Launcher (Öffnen, Schließen), stirbt der Wächter-Thread aus T1 und der späte Purge erreicht die Registry nicht. Beim Start des Launchers nimmt `drop_gone_workspaces` jeden Eintrag ohne Verzeichnis aus der Registry (vor `drop_orphan_ports`); `create` legt das Verzeichnis vor dem Eintrag an, und nur der Launcher (single-instance) schreibt die Registry. Test: ein Eintrag ohne Verzeichnis verschwindet samt `last_used`, ein vollständiger bleibt. Dazu das Changelog-Fragment in der Form von changelog.d/README.md (deutsch, umlautfrei).
Beweis: Branch-Prüfung kern-desktop-12 @e5ee955d6, launcher.rs:331 und commands.rs:1535 (`app.exit(0)` nach `open_workspace`).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- launcher::
Doku: docs/developer/desktop.html DE+EN (Löschen), changelog.d/kern-desktop-12.md

## Entscheidungen
- Plan: R-1970, R-2049, R-2051, R-2175, R-2176, R-2178 überlappen feature/kern-desktop-10 (#808), R-2046 und R-2163 warten auf Kevin; alle in tasks/kern-desktop-13.md.
