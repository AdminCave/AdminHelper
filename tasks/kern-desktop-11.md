<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-11 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-11 · Review: pro Task
Spec: docs/features/kern-desktop-11.md (Roadmap R-1968, R-2043, R-2045, R-2057, R-2169, R-2170, R-2171, R-2172, R-2173)
Heavy: linux-full — Desktop-Journeys (Einstellungen, Verbindungsliste, Terminal-Dateien, abgelöste Fenster, CSP und Navigations-Guard)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Zeilenangaben `origin/main@96264746b`, Pfade unter `apps/desktop/src-tauri/src/`, sofern nicht anders genannt. Jede
BUG-Task: erst der rote Test, dann der Fix.

### T1 — Unlesbaren lokalen Verbindungsspeicher vor dem Überschreiben beiseitelegen (R-1968)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/storage.rs, changelog.d/kern-desktop-11.md, apps/desktop/src-tauri/src/migration.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @3badf1944 2026-12-14T15:03:32+01:00
Review: approve (.ah-out/review/kern-desktop-11/T1.verdict.json)
Änderung: `save_connections_in` (`storage.rs:229`) liest im lokalen Workspace den Bestand zuerst. Parst er nicht, wird
er unverändert zu `connections.local.json.unreadable-<UTC>` umbenannt (freier Name wie `migration::free_name`), dann
wird geschrieben. Der Sync-Cache wird wie bisher überschrieben. Tests: Speichern über einen nicht parsenden lokalen
Bestand lässt dessen Bytes unter dem neuen Namen stehen (rot vorher); ein lesbarer Bestand wird ohne Kopie ersetzt; der
Sync-Cache legt nichts beiseite.
Beweis: Audit 2026-12-09 DSB-03, main@970875b74 storage.rs:215-231, ui/src/lib/stores/connections.ts:66-70
Dedup-Key: bug:desktop:storage.rs:audit-2026-12-09-dsb-03
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-11.md · → T10

### T2 — Verbindungsliste: Hinweis, wenn ein unlesbarer Speicher beiseitegelegt wurde (R-1968)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connections.ts, apps/desktop/ui/src/lib/stores/connections.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @4add8d654 2026-12-14T15:29:52+01:00
Review: approve (.ah-out/review/kern-desktop-11/T2.verdict.json)
Änderung: Ist das letzte Laden der Datei gescheitert (`connections.ts:69`), meldet `saveAll` nach dem Speichern, dass
der alte Inhalt beiseitegelegt wurde, und nimmt den Ladefehler weg. Test (vitest): Nach einem gescheiterten Laden
zeigt `upsert` den Hinweis und leert den Fehler (rot vorher); nach erfolgreichem Laden kommt kein Hinweis.
Beweis: Audit 2026-12-09 DSB-03 (UI-Teil)
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T10
Abhängt von: T1

### T3 — Einstellungen je Fenster: Basis nur für `main`, URLs maskiert (R-2043, R-2169)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/workspace.rs, changelog.d/kern-desktop-11.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @fef550ae6 2026-12-14T15:36:05+01:00
Review: approve (.ah-out/review/kern-desktop-11/T3.verdict.json)
Änderung:
- `load_settings` (`commands.rs:381`) nimmt das Fenster. Nur `main` liest über `load_settings_for_webview` und setzt
  damit die Basis; jedes andere Fenster liest über `load_settings`.
- `settings_of` (`storage.rs:371`) gibt `sync_url`/`server_url` in der Form von `workspace::shown_url`.
- `meta_with` (`storage.rs:444`) und `workspace::sync_url` (`workspace.rs:779`) nehmen diese Form als die gespeicherte
  URL zurück, wie `launcher::edit` es tut.

Tests:
- `two_processes_keep_each_others_change_of_the_prefs` um einen Leser ohne Basis im selben Prozess erweitern (rot
  vorher über den Weg des Kommandos).
- `load_settings` eines Sync-Workspace mit Userinfo trägt kein Passwort.
- Speichern und Sync mit der maskierten Form behalten die gespeicherte URL.
- Der Test, der die rohe Rückgabe festschreibt, wird auf die maskierte Form umgestellt.

Beweis: Audit 2026-12-09 DSB-05, DSB-09; main@970875b74 storage.rs:283-285,373-376,507
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T4 — Datei-Kommandos über `blocking()`, `may_open_terminal` nur für `main` (R-2170, R-2173)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/storage.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @298e035ab 2026-12-14T15:40:16+01:00
Review: approve (.ah-out/review/kern-desktop-11/T4.verdict.json)
Änderung:
- `load_connections`, `save_connections`, `generate_diagnostics`, `workspace_context` und `open_launcher` werden
  `async` und laufen über `blocking()`.
- Zwei Speichervorgänge bleiben in Reihe: eine prozessweite Sperre in `save_connections`.
- `self_signed_setting` liest im async-Pfad nicht mehr blockierend.
- `may_open_terminal` (`commands.rs:1057`) erlaubt nur `pty::MAIN`; der Kommentar wird berichtigt.

Tests:
- Ein Quelltext-Test verlangt `async` und `blocking(` für diese Kommandos.
- Der bestehende Test zu `may_open_terminal` (`commands.rs:3471-3474`) verlangt für `terminal-7` jetzt einen Fehler.

Beweis: Audit 2026-12-09 DSB-10, DSB-14
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interne Ausführung, kein dokumentiertes Verhalten)

### T5 — Migration löscht keinen fertigen Workspace ohne Registry (R-2045)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/migration.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/storage.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @0aac5c0f1 2026-12-14T15:46:24+01:00
Review: approve (.ah-out/review/kern-desktop-11/T5.verdict.json)
Änderung: Vor dem Aufräumen (`migration.rs:160-165`) prüft `migrate_with` je Template-Verzeichnis, ob es ein fertiges
`workspace.json` trägt. Dann hält es mit einem eigenen Fehler an („Workspaces ohne `workspaces.json`“, mit dem Pfad)
und löscht nichts. `.partial`-Reste werden weiter entfernt. Tests:
- Ein fertiger Workspace ohne Registry bleibt samt Daten erhalten, und die Migration meldet den Fehler (rot vorher).
- Der Test, der das Löschen festschreibt (`migration.rs:1282`), wird auf das neue Verhalten umgestellt.
- Die Abbruch-Tests bleiben grün.
Beweis: Audit 2026-12-09 DSB-07, main@970875b74 migration.rs:149-165
Dedup-Key: bug:desktop:migration.rs:audit-2026-12-09-dsb-07
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T6 — Serverliste: 401/403 als HTTP-Fehler, verworfene Zeilen gezählt (R-2172)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sync.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @edc375843 2026-12-14T15:48:21+01:00
Review: approve (.ah-out/review/kern-desktop-11/T6.verdict.json)
Änderung: `fetch_server_connections` (`sync.rs:97`) liefert bei Nicht-2xx den HTTP-Fehler aus `error.rs` (Code samt
Status) statt eines Transportfehlers. `parse_launchable_connections` loggt die Zahl der verworfenen Zeilen, ohne ihren
Inhalt. Tests:
- 403 ergibt den HTTP-Code mit Status 403 (rot vorher).
- Eine kaputte Zeile wird gezählt.
Beweis: Audit 2026-12-09 DSB-13
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (Fehlercode, schon dokumentiert)

### T7 — SFTP: Übertragung abbrechen, Liste fürs UI gedeckelt (R-2057, Rust)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/build.rs, apps/desktop/src-tauri/capabilities/default.json
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @64269d3f4 2026-12-14T15:56:48+01:00
Review: approve (.ah-out/review/kern-desktop-11/T7.verdict.json)
Änderung:
- Je Übertragung ein Abbruch-Token; `pump` (`sftp.rs:584`) bricht per `select!` ab, die `.part`-Datei geht wie im
  Fehlerfall.
- Neues Kommando `sftp_cancel` mit Permission für `main`.
- `list` (`sftp.rs:355`) gibt höchstens eine feste Zahl Einträge weiter und meldet, wie viele abgeschnitten sind.

Tests:
- Ein Abbruch mitten im Download entfernt die Part-Datei und lässt das Ziel unberührt.
- Ein Abbruch im Upload lässt das alte Ziel stehen.
- Eine Liste über dem Deckel meldet die Zahl.

Beweis: Audit 2026-12-09 DSR-06, main@970875b74 sftp.rs:600-611
Dedup-Key: bug:desktop:sftp.rs:audit-2026-12-09-dsr-06
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T8 — Datei-Panel: Abbrechen-Knopf und Hinweis auf gekürzte Liste (R-2057, UI)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/terminal/FilesPanel.svelte, apps/desktop/ui/src/components/terminal/FilesPanel.test.ts, apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/bridge/invoke.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @c66fa56a1 2026-12-14T16:29:07+01:00
Review: approve (.ah-out/review/kern-desktop-11/T8.verdict.json)
Änderung: Während einer Übertragung zeigt das Panel „Abbrechen“ und ruft `sftp_cancel`. Eine gekürzte Liste zeigt
einen Hinweis mit der Zahl. Tests (vitest): Der Knopf ruft das Kommando; der Hinweis erscheint bei `truncated > 0`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T10
Abhängt von: T7

### T9 — WebView härten: CSP, kein `shell.open`, Navigations-Guard (R-2171)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/tauri.conf.json, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/rdp_embedded/window.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @be57c4b36 2026-12-14T16:36:38+01:00
Review: approve (.ah-out/review/kern-desktop-11/T9.verdict.json)
Änderung:
- Die CSP bekommt `object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`.
- `plugins.shell.open` fällt weg (vorher die Tauri-Doku zur Plugin-Konfiguration lesen).
- Jeder `WebviewWindowBuilder` bekommt `on_navigation`, das nur die App-Herkunft zulässt.
- `freezePrototype` bleibt aus (Spec).

Tests:
- Ein Konfig-Test verlangt die Direktiven und kein `shell.open`.
- Die Prüffunktion des Guards lässt `tauri://localhost` und `http://tauri.localhost` durch und weist `https://…` ab.

Beweis: Audit 2026-12-09 DSB-12
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T10 — Doku: lokale Dateien, Fenster, SFTP-Abbruch, WebView (DE + EN)  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, changelog.d/kern-desktop-11.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @b345953bc 2026-12-14T16:43:55+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Die Developer-Doku nennt das Beiseitelegen eines unlesbaren lokalen Speichers und das Anhalten der Migration
ohne Registry. Dazu: nur `main` setzt die Merge-Basis, Fenster bekommen maskierte URLs, SFTP-Abbruch und Listendeckel,
CSP und Navigations-Guard. Benutzerdoku zum Datei-Panel, falls sie es beschreibt. Die Admin-Fehlersuche
(`docs/admin/troubleshooting.html`, EN) beschreibt statt des Neubaus nach gelöschtem `workspaces.json` das Anhalten
samt Ausweg (Reste eines vor T5 abgebrochenen Laufs: welche Ordner zu löschen sind). Changelog-Fragment vollständig.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/desktop.html · docs/en/developer/desktop.html · docs/admin/troubleshooting.html ·
docs/en/admin/troubleshooting.html · changelog.d/kern-desktop-11.md
Task-Review: am Ende

## Entscheidungen
- R-2046 (Schemaversion) und R-2163 (Lesefehler der Identität) fahren nicht mit: offene Fragen aus Kevins Bereich,
  verschoben in kern-desktop-12.
- T2 meldet das Beiseitelegen, statt „Neu“ nach einem Ladefehler zu sperren. Seit T1 verliert ein Speichern über
  einen unlesbaren Speicher nichts mehr, und eine Sperre ließe den Nutzer ohne Ausweg in der App.
- Die Nits aus T1 (ungültiges UTF-8 wird nicht beiseitegelegt; Changelog-Eintrag ohne Titel) zieht T3 nach, das
  `storage.rs` ohnehin ändert.
- T5 erkennt einen fertigen Workspace nicht am `workspace.json` allein: Ein Lauf, der nach „placed“ abbricht, hinterlässt
  auch eins. Die Migration legt daher vor dem Aufräumen `migrate.started` im App-Datenordner an und entfernt es nach der
  Registry. Fehlt die Markierung und trägt ein Template-Verzeichnis ein `workspace.json`, hält sie an. T5 zieht dazu
  die Kommentar-Nits aus T4 in `storage.rs` nach.
- T9 setzt `plugins.shell.open` auf `false`, statt den Eintrag zu streichen: Fehlt er, schaltet tauri-plugin-shell
  `open` mit seinem Standardmuster ein (`ShellAllowlistOpen::Unset`). Der Guard lässt in einem Dev-Build zusätzlich die
  `devUrl` zu; ein Test hält Konstante und `tauri.conf.json` gleich.
