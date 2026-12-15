<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-11 — Desktop: lokale Dateien, Einstellungen je Fenster, Kommandos, SFTP-Abbruch, CSP

Roadmap: R-1968, R-2043, R-2045, R-2057, R-2169, R-2170, R-2171, R-2172, R-2173 (aus dem Projekt-Audit 2026-12-09;
Einzelheiten privat). Zeilenangaben `origin/main@96264746b`, Pfade unter `apps/desktop/src-tauri/src/`, sofern nicht
anders genannt. R-2046 und R-2163 fahren nicht mit (offene Fragen an Kevin, siehe unten).

## Problem / Motivation
- **R-1968:** `load_connections_in` (`storage.rs:215`) liest den lokalen Verbindungsspeicher streng. Parst er nicht,
  zeigt das UI eine leere Liste mit Fehlerbanner (`ui/src/lib/stores/connections.ts:69`). Die nächste neue Verbindung
  schreibt `save_connections_in` (`storage.rs:229`) dann ohne Prüfung über die alte Datei, und alle anderen
  Verbindungen sind weg.
- **R-2043:** Die Merge-Basis der Prefs (`SEEN_PREFS`, `storage.rs:507`) gilt für den ganzen Prozess. Gesetzt wird sie
  aber bei jedem `load_settings` eines Fensters (`commands.rs:381`), auch eines abgelösten Terminal- oder RDP-Fensters.
  Danach hält das Hauptfenster die Änderung eines anderen Prozesses für seine eigene und nimmt sie beim nächsten
  Speichern zurück.
- **R-2045:** Fehlt `workspaces.json`, startet `migrate_with` (`migration.rs:140`) neu. Dabei löscht es zuerst
  `workspaces/{standard,lokal,sync,server}` als Reste eines abgebrochenen Laufs (`migration.rs:160-165`), auch wenn
  dort fertige Workspaces mit Daten liegen.
- **R-2057:** Eine SFTP-Übertragung (`pump`, `sftp.rs:584`) lässt sich nicht abbrechen; stoppen lässt sie sich nur
  über das Ende der Sitzung. Die Verzeichnisliste (`sftp.rs:355`) geht ohne Obergrenze ans UI.
- **R-2169:** `load_settings` gibt die gespeicherte Sync- oder Server-URL roh zurück (`settings_of`, `storage.rs:371`),
  samt etwaiger Zugangsdaten, und das an jedes Fenster. Workspace-Liste und `workspace_context` maskieren dieselbe
  URL schon (`workspace::shown_url`).
- **R-2170:** `load_connections`, `save_connections`, `generate_diagnostics`, `workspace_context` und `open_launcher`
  (`commands.rs:375, 411, 83, 1468, 1543`) sind synchron und lesen bzw. schreiben Dateien auf dem Hauptthread.
  `blocking()` (`commands.rs:1452`) gibt es schon.
- **R-2171:** Der CSP in `tauri.conf.json` fehlen `object-src`, `base-uri`, `form-action` und `frame-ancestors`.
  `plugins.shell.open` ist an, obwohl das UI es nicht nutzt; das Shell-Plugin braucht nur Rust für den
  frpc-Sidecar. Kein Fenster hat einen Navigations-Guard (`main.rs:259`, `commands.rs:1095`,
  `rdp_embedded/window.rs:96`).
- **R-2172:** Bei 401 oder 403 der Serverliste kommt der Fehler aus `error_for_status()` (`sync.rs:97`) und erscheint
  im UI als Netzwerkfehler. Zeilen, die nicht parsen, verwirft `parse_launchable_connections` (`sync.rs:62`) ohne
  Spur.
- **R-2173:** `may_open_terminal` (`commands.rs:1057`) lässt auch abgelöste Fenster zu. Deren Capability
  (`capabilities/terminal-window.json`) erlaubt `terminal_open_ssh` aber nicht. Der Zweig wird nie erreicht, und sein
  Kommentar stimmt nicht.

## Ziel & Nicht-Ziele
Ziel: Keine Verbindungsdatei und kein Workspace geht durch einen Lesefehler oder eine fehlende Registry verloren. Jedes
Fenster bekommt nur, was es braucht, und setzt keine fremde Basis. Datei-I/O läuft nicht mehr auf dem Hauptthread.
SFTP-Übertragungen lassen sich abbrechen. Die WebView ist enger gefasst. Ein abgelehnter Serverabruf erscheint als
Ablehnung.

Nicht-Ziele:
- Schemaversion der Dateien (R-2046, Frage an Kevin).
- Lesefehler der Identität (R-2163, Frage an Kevin).
- `freezePrototype` bleibt aus: xterm und Svelte sind dafür nicht geprüft.
- Die Verzeichnisliste bleibt im Speicher von Rust ungedeckelt. `SftpSession::read_dir` von russh-sftp 3.0.1 sammelt
  das ganze Verzeichnis, bevor wir etwas sehen, und die rohe Sitzung ist dahinter nicht erreichbar. Gedeckelt wird,
  was ans UI geht.
- Eine Gesamtfrist für Übertragungen: Große Dateien dauern legitim lange; der Abbruch deckt den Fall ab.

## Betroffene Komponenten & Dateien
- desktop-rs: `storage.rs`, `migration.rs`, `commands.rs`, `workspace.rs`, `sync.rs`, `sftp.rs`, `main.rs`,
  `rdp_embedded/window.rs`, `tauri.conf.json`, `capabilities/default.json`, `build.rs` (Kommandoliste, falls ein neues
  Kommando eine Permission braucht).
- desktop-ui: `ui/src/lib/stores/connections.ts`, `ui/src/components/terminal/FilesPanel.svelte`,
  `ui/src/lib/bridge/index.ts`, die zugehörigen Tests, i18n.

## Datenmodell / API / Migrationen
- Keine Migration.
- Neues Tauri-Kommando `sftp_cancel`; `SftpListing` bekommt ein Feld für abgeschnittene Einträge (Desktop-intern,
  kein Server-Vertrag).
- `load_settings` liefert URLs in der Form von `shown_url`. `save_settings` und `sync_connections` nehmen diese Form
  als „die gespeicherte URL“ zurück, wie es `launcher::edit` schon tut (`launcher.rs:729-735`).
- Ein unlesbarer lokaler Speicher wird vor dem Überschreiben als `connections.local.json.unreadable-<UTC>`
  beiseitegelegt, wie es die Migration mit `settings.json` macht (`migration.rs:42`).

## Externe Integrationen
Tauri 2: CSP-Konfiguration und `WebviewWindowBuilder::on_navigation`
(https://v2.tauri.app/security/csp/, https://docs.rs/tauri/latest/tauri/webview/struct.WebviewWindowBuilder.html);
Konfiguration `plugins.shell.open` (https://v2.tauri.app/plugin/shell/). Vor T7 nachlesen.

## Trade-offs & Alternativen
- **R-1968:**
  - Beiseitelegen statt das Speichern abzulehnen: Der Nutzer verliert nichts und kann trotzdem weiterarbeiten.
  - Nur im lokalen Workspace: Im Sync-Workspace ist die Datei ein Cache, Kopien würden sich dort ansammeln.
  - Das UI sperrt zusätzlich „Neu“, solange der Ladefehler steht. So entsteht die Lage gar nicht erst.
- **R-2043:** Nur das Fenster `main` setzt die Basis. Abgelöste Fenster speichern nie, ihre Capability hat kein
  `save_settings`. Eine Basis je Fenster-Label wäre mehr Zustand ohne Nutzen.
- **R-2045:**
  - Liegt unter einem Template-Verzeichnis ein fertiges `workspace.json`, hält die Migration mit einem Fehler an,
    statt zu löschen. Die App startet dann mit einer Meldung, die den Weg nennt.
  - Die Registry aus den Verzeichnissen neu aufzubauen wäre freundlicher. Es rät aber Namen, Farben und Reihenfolge
    und kann einen halben Bestand als ganz ausgeben.
  - Empfehlung: anhalten.
- **R-2057:** Abbruch je Übertragung über ein Token (`tokio::sync::watch`), geprüft in `pump` per `select!`. Nach dem
  Abbruch räumt der Fehlerpfad die `.part`-Datei weg wie bei einem Lesefehler. Nach `pump` wird nicht mehr
  abgebrochen, damit zwischen dem Entfernen und dem Umbenennen nichts reißt.
- **R-2171:** Der Navigations-Guard erlaubt nur die App-Herkunft (Dev: `devUrl`). Ein Link nach außen öffnet nichts.

## Risiken & Rollback
- R-2171 kann ein Fenster leer lassen, wenn der Guard die eigene Herkunft unter einer Plattform anders schreibt
  (Windows `http://tauri.localhost`, Linux `tauri://localhost`). Der Test prüft beide, die Desktop-E2E im Sammellauf
  prüft die Journeys.
- R-2170: Zwei `save_connections` laufen auf dem Pool nicht mehr in fester Reihenfolge. Eine Sperre im Speicherpfad
  hält sie in Reihe.
- Rollback: je Task ein Commit.

## Doku-Impact
`docs/developer/desktop.html` DE+EN (lokale Dateien, Fenster und Basis, CSP, Navigations-Guard), Benutzerdoku zum
Datei-Panel (Abbruch), falls dort beschrieben; `changelog.d/kern-desktop-11.md`.

## Offene Fragen
- R-2046: Eine Schemaversion je Datei ändert das Format der lokalen Dateien (Kevins Bereich). Empfehlung: ein Feld
  `schema` nur in den Objekt-Dateien (`prefs.json`, `workspace.json`, `workspaces.json`), nicht in den
  Verbindungslisten. Eine neuere Zahl ergibt einen eigenen Fehler und nie ein Überschreiben. Kein `#[serde(other)]`,
  weil es den unbekannten Wert beim Schreiben verlöre. Fährt im nächsten Zug.
- R-2163: weiter offen aus kern-desktop-10 T4 (fail-closed ohne Secret Service hinnehmen oder enger fassen).
