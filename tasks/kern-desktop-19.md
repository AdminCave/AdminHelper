<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-19 — Web-Adressen, Geräte-Identität und RDP-Start im Desktop — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-19 · Review: pro Task
Spec: docs/features/kern-desktop-19.md (Roadmap R-2607, R-2610, R-2612, R-2613, R-2614)
Heavy: linux-full — Desktop-Journeys (Verbinden, Tunnel, Registrierung)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Abfragen an xfreerdp mit Frist (R-2613)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- connection::rdp) @5dac9c48f 2026-12-26T07:46:17+01:00
Review: approve (.ah-out/review/kern-desktop-19/T1.verdict.json)
Änderung: `--version` und `/buildconfig` laufen über einen Helfer mit Frist (höchstens 5 s, nie über die Frist des Starts hinaus); danach wird das Programm beendet und die Antwort gilt als unlesbar.
Beweis: ein `xfreerdp`, das auf `--version` nicht antwortet, hält den Start heute auf (`Command::output` ohne Frist)
Dedup-Key: bug:desktop:rdp.rs:freerdp-abfrage-frist
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- connection::rdp
Doku: → T7

### T2 — HTTPS-Tunnel behält den Pfad der Verbindung (R-2614)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/tunnel.rs, apps/desktop/src-tauri/src/connection/mod.rs, apps/desktop/src-tauri/src/connection/rdp.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- tunnel) @c1ed687dc 2026-12-26T07:50:35+01:00
Review: approve (.ah-out/review/kern-desktop-19/T2.verdict.json)
Änderung: `resolve_connection` ersetzt bei einem HTTPS-Tunnel nur Schema und Host der gespeicherten Adresse.
Beweis: Verbindung `https://app.example.com/admin/?tab=1` über einen HTTPS-Tunnel ergibt heute `https://app.example.com`
Dedup-Key: bug:desktop:tunnel.rs:https-pfad
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- tunnel
Doku: → T7

### T3 — Web-Adresse mit unvollständigem Schema, Backend (R-2607)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/tunnel.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @7e99ccfc1 2026-12-26T07:56:58+01:00
Review: approve (.ah-out/review/kern-desktop-19/T3.verdict.json)
Änderung: `validate_web_url` lehnt ein Schema ohne `//` ab, statt `https://` davor zu setzen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T7

### T4 — Web-Adresse mit unvollständigem Schema, Oberfläche (R-2607)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/lib/models/connectionList.ts, apps/desktop/ui/src/lib/models/serverConnection.ts, apps/desktop/ui/src/lib/models/serverConnection.test.ts, apps/desktop/ui/src/lib/models/connection.test.ts, apps/desktop/ui/src/lib/models/connectionList.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/connection.test.ts src/lib/models/connectionList.test.ts src/lib/models/serverConnection.test.ts) @2e4a92357 2026-12-26T08:13:14+01:00
Review: approve (.ah-out/review/kern-desktop-19/T4.verdict.json)
Änderung: `validateConnection` lehnt dieselben Werte ab wie das Backend; die Vorschau zeigt sie, wie sie gespeichert sind.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/connection.test.ts src/lib/models/connectionList.test.ts src/lib/models/serverConnection.test.ts
Doku: → T7

### T5 — Zurücksetzen der Geräte-Identität: erst merken, dann löschen; eigenes Ergebnis (R-2610, R-2612), Backend  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/commands.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @ad3d8c747 2026-12-26T08:17:51+01:00
Review: approve (.ah-out/review/kern-desktop-19/T5.verdict.json)
Änderung: `reset_with` merkt vor dem Löschen und bricht bei einem Fehler ab; ein unlesbares Zertifikat ergibt `Unreadable`, mit eigenem Exit-Code des Purge.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T7

### T6 — Hinweis der Oberfläche (R-2612)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/components/Picker.svelte, apps/desktop/ui/src/components/settings/DeviceSection.svelte, apps/desktop/ui/src/components/Login.revoked.test.ts, apps/desktop/ui/src/components/Picker.test.ts, apps/desktop/ui/src/components/SettingsModal.enroll.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/Login.revoked.test.ts src/components/Picker.test.ts src/components/SettingsModal.enroll.test.ts src/lib/bridge/types.parity.test.ts src/lib/i18n) @2f24f6503 2026-12-26T08:31:15+01:00
Review: approve (.ah-out/review/kern-desktop-19/T6.verdict.json)
Änderung: Anmeldung, Einstellungen und Picker zeigen für `unreadable` einen eigenen Hinweis (DE, EN).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/Login.revoked.test.ts src/components/Picker.test.ts src/components/SettingsModal.enroll.test.ts src/lib/bridge/types.parity.test.ts src/lib/i18n
Doku: → T7
Abhängt von: T5

### T7 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @f92038842 2026-12-26T08:36:13+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Hinweise nach dem Zurücksetzen, Ergebnisse, Pfad über den HTTPS-Tunnel, Frist der Abfragen, abgelehnte Adressen.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1, T2, T3, T4, T5, T6

## Entscheidungen
- T3, T4: Auch ein Wert, der hinter dem vorangestellten `https://` als Host `http` oder `https` gelesen würde
  (`https//host`), gilt als unvollständiges Schema. Ein Rechner dieses Namens braucht das ausgeschriebene Schema.
- T6: Der Picker zeigt für `unreadable` den vorhandenen Hinweis zu `localOnly`: Nach dem Löschen eines Workspace löst
  keine Registrierung ein Zertifikat ab, ob lesbar oder nicht. Einen eigenen Text haben Anmeldung und Einstellungen.
