<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-20 — Desktop: nicht lesbarer Eintrag der Geräte-Identität — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-20 · Review: pro Task
Spec: docs/features/kern-desktop-20.md (Roadmap R-2634, R-2635)
Heavy: linux-full — Registrierung und Löschen eines Workspace im Desktop
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Backend: Löschen und Registrieren mit nicht lesbarem Eintrag (R-2634, R-2635)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/commands.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @975e598b3 2026-12-26T10:01:32+01:00
Review: approve (.ah-out/review/kern-desktop-20/T1.verdict.json)
Änderung: Der Purge ohne Server wertet einen beschädigten Eintrag als `Unreadable` und löscht weiter. `enroll_with_token` sagt, ob ein nicht lesbarer Eintrag ersetzt wurde. Lesbar ist ein Eintrag nur mit einem lesbaren Zertifikat.
Beweis: feature/kern-desktop-19@31de9c85e, die neuen Tests in launcher.rs und enrollment.rs fallen dort · Dedup-Key: bug:desktop:launcher.rs:purge-beschaedigter-eintrag
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T3

### T2 — Oberfläche: Hinweis nach der Registrierung (R-2635)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/components/settings/DeviceSection.svelte, apps/desktop/ui/src/components/SettingsModal.enroll.test.ts, apps/desktop/ui/src/components/Login.mtls.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @8ccc86493 2026-12-26T10:22:59+01:00
Review: approve (.ah-out/review/kern-desktop-20/T2.verdict.json)
Änderung: Anmeldung und Einstellungen zeigen nach der Registrierung einen Hinweis, wenn der alte Eintrag nicht lesbar war (DE, EN).
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T3
Abhängt von: T1

### T3 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-20.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @d86ecaff0 2026-12-26T10:25:36+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Hinweis nach der Registrierung, Ergebnis des Löschens ohne Server.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1, T2

## Entscheidungen
- Kevin 2026-12-26: angenommen.
- Der Branch setzt auf feature/kern-desktop-19 auf (dieselben Dateien); der PR öffnet nach dessen Merge.
- T1: Die Registrierung scheiterte an einem beschädigten Eintrag schon beim Bau ihres Clients, das Token blieb unverbraucht.
  Der Client geht in diesem Fall ohne Geräte-Zertifikat und prüft den Server weiter gegen die gepinnte CA. Ist der
  CA-Eintrag selbst beschädigt, scheitert die Registrierung wie bisher (Zurücksetzen am Login-Bildschirm: eigene Roadmap-Zeile).
- T1: Beim Purge ohne Server heißt nur ein beschädigter Eintrag `Unreadable`; ein Eintrag, der kein Zertifikat ist, bleibt
  `LocalOnly`. Der Picker zeigt für beide denselben Text.
