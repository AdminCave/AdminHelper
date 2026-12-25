<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-16 — Desktop: Fehleranzeige, Aufräumen beim Löschen, Diagnosebericht und Nachlese

Roadmap: R-2489, R-2435, R-2438, R-2453, R-2490, R-2491, R-2494, R-2522, R-2534. Pfade ohne Angabe liegen unter
`apps/desktop/src-tauri/src/`.

## Problem / Motivation
- **R-2489:** `enrollment::pinned_ca_fingerprint` gibt eine Option zurück. Ein Fehler beim Lesen des Keyrings sieht im
  Provisionierungsdialog deshalb aus wie „kein Zertifikat vorhanden“. `is_enrolled` meldet den Fehler schon.
- **R-2435:** `launcher::purge` löscht beim Löschen eines Workspaces nur dessen Verzeichnis unter `app_data_dir`. Die
  Laufzeitdateien liegen unter `app_local_data_dir`; unter Windows ist das ein anderes Verzeichnis und bleibt stehen.
- **R-2438:** Prüfhinweise aus kern-desktop-9: Diagnosebericht, interaktiver RDP-Start, Anzeige von URLs, zwei
  Testlücken.
- **R-2453:** Acht lokale Verbindungen, die nichts senden, belegen alle Anmeldeplätze des Bild-WebSockets, bis ihre Frist
  abläuft. Jeder abgelehnte Handshake schreibt eine Warnung ins Log.
- **R-2490:** Nachlese aus kern-desktop-10: geteilte Keyring-Werte (Teilezahl, Fehler beim Lesen des alten Kopfs und beim
  Löschen alter Teile), Rest des Probe-Eintrags, Testlücken, ungenullte Kopien.
- **R-2491:** Nachlese aus kern-desktop-11: der Abbruch-Sender je SFTP-Sitzung bleibt nach dem Ende stehen; dazu
  Migrationsmeldung, ein zeitabhängiger Testhelfer, `app_origin`, zwei Doku-Stellen.
- **R-2494:** Zwei Wartestellen in den Lösch-Tests des Launchers haben keine Frist; `drop_orphan_ports` räumt auch die
  Registry auf und heißt nicht so.
- **R-2522:** Dass `open_rdp` den Host über `address_host` formt, prüft kein Test.
- **R-2534:** `a_pty_run_gets_its_switches_and_removes_its_directory_once_it_ends` endete im Gesamtlauf einmal mit Exit 1.

## Ziel & Nicht-Ziele
- Der Dialog nennt einen Lesefehler als Fehler und zeigt dann keinen Befehl.
- Löschen entfernt beide Verzeichnisse des Workspaces; ein Symlink oder eine Junction an der Stelle wird nicht verfolgt.
- Der Bericht ersetzt die Hosts des Workspaces überall, entsteht über eine neue Datei plus Umbenennen, und ältere Berichte
  werden nur für den Besitzer lesbar.
- FreeRDP bekommt im interaktiven Start kein Terminal als Eingabe.
- Sind alle Anmeldeplätze belegt, weicht die älteste offene Anmeldung statt der neuen. Eine Warnung je Sitzung genügt.
- Nicht-Ziel: das Format der Keyring-Einträge ändern, neue Einstellungen, die offenen Punkte von R-2437.

## Betroffene Komponenten & Dateien
Desktop-Backend (`enrollment.rs`, `commands.rs`, `launcher.rs`, `main.rs`, `diagnostics.rs`, `connection/rdp.rs`,
`connection/rdp_logic.rs`, `http_client.rs`, `tofu.rs`, `rdp_embedded/frame_ws.rs`, `keyring_store.rs`, `sftp.rs`,
`ansible.rs`) und Desktop-UI (`ProvisioningDialog.svelte`, `lib/models/connection.ts`, Übersetzungen).

## Datenmodell / API / Migrationen
Keine. Das Tauri-Kommando für den CA-Fingerabdruck kann jetzt mit einem Fehler enden; der einzige Aufrufer ist der Dialog.

## Externe Integrationen
Windows Credential Manager (Grenze 2560 Bytes je Eintrag, unverändert). FreeRDP: `/from-stdin` wird nicht benutzt; ob die
Passwortabfrage ohne stdin über `/dev/tty` läuft, wird beim Bau an der Quelle geprüft.

## Trade-offs & Alternativen
- Anmeldeplätze: die älteste weicht, statt mehr Plätze anzubieten. Mehr Plätze verschieben die Grenze nur; die Webview
  sendet ihr Token sofort und braucht den Platz nur für Millisekunden.
- Bericht: bekannte Hosts werden wörtlich ersetzt. Ein allgemeines Muster für einteilige Namen träfe normale Wörter.

## Risiken & Rollback
Das Löschen eines Verzeichnisses ist der heikelste Punkt: gelöscht wird nur `workspaces/<id>` mit geprüfter Id. Jede Task
ist ein Commit und einzeln zurücknehmbar.

## Doku-Impact
`docs/developer/desktop.html` DE+EN (Dialog, Löschen, Bericht, Bild-WebSocket, `shown_url`), die Specs von kern-desktop-10
und kern-desktop-11 (je eine Zeile), Changelog.

## Offene Fragen
Keine.
