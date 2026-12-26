<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-19: Web-Adressen, Geräte-Identität und RDP-Start im Desktop

Zug `tasks/kern-desktop-19.md`: R-2607, R-2610, R-2612, R-2613, R-2614. Der Branch setzt auf `feature/kern-desktop-18`
(PR #889) auf, der dieselben Dateien ändert.

## Problem / Motivation

- **R-2613:** Vor dem Start fragt der Desktop `xfreerdp` nach Version und Bauweise, ohne Frist. Antwortet das Programm
  nicht, hängt der Start.
- **R-2614:** Über einen HTTPS-Tunnel verliert eine Web-Verbindung den Pfad, den ihre Adresse trägt.
- **R-2607:** Eine Web-Adresse, deren Schema unvollständig ist (`https:/host`), nimmt der Desktop an und liest sie
  falsch.
- **R-2610:** Beim Zurücksetzen der Geräte-Identität ohne erreichbaren Server merkt sich der Desktop das alte
  Zertifikat erst nach dem Löschen und übergeht einen Fehler dabei.
- **R-2612:** Ist das gespeicherte Zertifikat nicht lesbar, meldet das Zurücksetzen nur „erledigt“.

## Ziel & Nicht-Ziele

- Beide Abfragen an `xfreerdp` enden nach höchstens 5 Sekunden und innerhalb der Frist des Starts. Ohne Antwort gilt,
  was heute für eine unlesbare gilt.
- Der HTTPS-Tunnel ersetzt nur Schema und Host; Pfad, Abfrage und Fragment bleiben.
- Editor, Backend und Vorschau lehnen ein unvollständiges Schema gleich ab. Nichts wird still umgeschrieben.
- Das Merken geht dem Löschen voraus; scheitert es, bleibt die Identität stehen und der Benutzer sieht den Fehler.
- Ein unlesbares Zertifikat ergibt ein eigenes Ergebnis mit eigenem Hinweis (DE, EN).
- Keine Änderung am Server oder am Web-Frontend.

## Betroffene Komponenten & Dateien

`apps/desktop/src-tauri/src/`: `connection/rdp.rs`, `tunnel.rs`, `validation.rs`, `enrollment.rs`, `launcher.rs`,
`commands.rs`. `apps/desktop/ui/src/`: `lib/models/connection.ts`, `lib/models/connectionList.ts`,
`lib/bridge/types.ts`, `lib/i18n/dictionaries.ts`, `components/Login.svelte`, `components/Picker.svelte`,
`components/settings/DeviceSection.svelte`, dazu die Tests.

## Datenmodell / API / Migrationen

Das Ergebnis von `reset_device_identity` und vom Löschen eines Workspace kennt zusätzlich `unreadable`. Nur Tauri-IPC
innerhalb des Desktops.

## Trade-offs & Alternativen

`https:/host` könnte der Desktop zu `https://host` machen, wie es Browser tun. Ablehnen ist klarer: Der Benutzer sieht
den Tippfehler, und gespeicherte Adresse, Vorschau und Browser meinen dasselbe.

## Risiken & Rollback

Eine gespeicherte Adresse mit unvollständigem Schema öffnet nicht mehr, bis sie berichtigt ist. Kann der
Schlüsselspeicher nicht schreiben, bricht das Zurücksetzen ab, auch beim Löschen eines Workspace. Je Task
zurücknehmbar.

## Doku-Impact

`docs/admin/troubleshooting.html` (Hinweise nach dem Zurücksetzen), `docs/developer/desktop.html` (Ergebnisse, Tunnel,
Fristen), je DE und EN, Changelog.

## Offene Fragen

Keine.
