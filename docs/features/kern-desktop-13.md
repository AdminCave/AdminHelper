<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-13 — Desktop: RDP-Ausgabe, .rdp-Datei, Host-Form, Kind-Prozess, Notification-Backoff, Ansible-Passwörter

Roadmap: R-1970, R-2049, R-2051, R-2175, R-2176, R-2178 (aus dem Projekt-Audit 2026-12-09; Einzelheiten privat).
Zeilenangaben `origin/main@886e25e23`, Pfade unter `apps/desktop/src-tauri/src/`, sofern nicht anders genannt.
R-2046 und R-2163 fahren nicht mit (offene Fragen an Kevin, verschoben in kern-desktop-14).

## Problem / Motivation
- **R-1970:** `parse_freerdp_error` (`connection/rdp_logic.rs:84`) prüft jede Ausgabezeile gegen `ERROR_RULES`
  (`rdp_logic.rs:45-80`). Gutartige Zeilen treffen dabei Fehlerregeln: `Logon Error Info LOGON_FAILED_OTHER
  [LOGON_MSG_SESSION_CONTINUE]` trifft `logon`+`failed`, `ERRCONNECT_CONNECT_CANCELLED` trifft den Sammelfang
  `errconnect_`. Der Ausgabe-Monitor (`connection/rdp.rs:531-560`) meldet einen Treffer auch dann, wenn die Sitzung
  schon verbunden ist. Die Tests nutzen nur erfundene Zeilen.
- **R-2049:** `write_rdp_file` (Windows, `connection/rdp.rs:972-1036`) schreibt die `.rdp` als UTF-8 ohne BOM.
  mstsc liest Umlaute in Benutzer oder Domäne dann falsch. Der Name `adminhelper-<nanos>.rdp` im Temp-Verzeichnis ist
  vorhersagbar, und `fs::write` folgt einer dort schon liegenden Datei.
- **R-2051:** Der Host wird uneinheitlich normalisiert. Unix-RDP nimmt ihn ungetrimmt (`connection/rdp.rs:103-106`),
  SSH trimmt nicht (`connection/ssh.rs:342`). Ein IPv6-Literal braucht für SSH die nackte Form, für RDP die
  geklammerte; nur Ansible entklammert (`ansible.rs`).
- **R-2175:** `feed_password_stdin` (`connection/rdp.rs:624-642`) beendet das Kind nach einem Schreibfehler mit
  `kill`, wartet aber nicht darauf. Es bleibt ein Zombie, obwohl der Kommentar „reap“ sagt.
- **R-2176:** `run_loop` (`notifications.rs:107-142`) setzt den Backoff nur nach `StreamEnd::Closed` zurück. Bricht
  eine lange gesunde Verbindung mit einem Fehler ab, wartet der nächste Versuch trotzdem den gewachsenen Backoff.
- **R-2178:** Ein Ansible-Lauf kennt nur `--ask-pass` (automatisch) und `--check` (`RunSwitches`, `ansible.rs:724`;
  `playbook_args`, `ansible.rs:835-840`). Für ein become- oder Vault-Passwort gibt es keinen Weg.

## Ziel & Nicht-Ziele
Ziel: Die xfreerdp-Heuristik meldet nur echte Fehler und schweigt nach dem Verbinden; die `.rdp` liest mstsc mit
Umlauten und wird exklusiv angelegt; Hosts haben eine Form je Ziel; das Kind wird gereapt; der Backoff fällt nach
einer gesunden Verbindung immer zurück; ein Ansible-Lauf kann become- und Vault-Passwort im Terminal abfragen.
Nicht-Ziele: neue RDP-Fehlerklassen, ein Passwortspeicher für become/Vault (Ansible fragt im Terminal), Änderungen am
Server.

## Betroffene Komponenten & Dateien
- desktop-rs: `connection/rdp_logic.rs`, `connection/rdp.rs`, `connection/ssh.rs`, `connection/mod.rs`,
  `ansible.rs`, `commands.rs`, `notifications.rs`.
- desktop-ui: `ui/src/lib/bridge/index.ts`, `ui/src/lib/stores/ansible.ts`, `ui/src/pages/Ansible.svelte`,
  i18n-Dateien, die Terminal-Sitzung für Ansible.

## Datenmodell / API / Migrationen
Keine Server-API, keine Migration. Die Tauri-Commands `ansible_run` und `terminal_open_ansible` bekommen zwei
boolesche Parameter (`become`, `vault`); UI und Backend ändern sich im selben Branch.

## Externe Integrationen
- FreeRDP: die echten Meldungen (`freerdp_get_last_error_string`, Logon-Error-Info) aus dem FreeRDP-Quelltext;
  Testzeilen in deren Form.
- mstsc `.rdp`: UTF-16LE mit BOM ist das Format, das mstsc selbst schreibt.
- Ansible: `--ask-become-pass` (`-K`) und `--ask-vault-pass` (ansible-playbook-Doku).

## Trade-offs & Alternativen
- R-1970: Heuristik nach dem Verbinden ganz aus (nur noch Exit-Bewertung) statt einzelner Ausnahmen. Empfehlung:
  beides: Ausnahmen für die bekannten gutartigen Zeilen, und nach `connected` klassifiziert der Monitor keine
  Zeilen mehr. Das Ende entscheidet `exit_error` wie bisher.
- R-2178: zwei Schalter in der Lauf-Auswahl neben *Probelauf*, je Lauf, nicht gespeichert. Alternative ein Feld je
  Playbook auf dem Server (API-Änderung, YAGNI).
- R-2049: `OpenOptions::create_new` mit Zufallsanteil im Namen; mstsc liest weiter aus dem Temp-Verzeichnis.

## Risiken & Rollback
Fehlklassifikation in die andere Richtung (echter Fehler wird nicht gemeldet): `exit_error` fängt das Ende ohne
Verbinden weiter ab. Jede Task ist einzeln zurücknehmbar.

## Doku-Impact
`docs/admin/ansible.html` (DE+EN): die neuen Schalter. `docs/developer/desktop.html` (DE+EN): RDP-Ausgabe,
`.rdp`-Format, Host-Form. Changelog-Fragment.

## Offene Fragen
Keine für diesen Zug. R-2046 und R-2163 tragen ihre Fragen in der Roadmap-Notiz.
