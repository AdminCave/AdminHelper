<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-8 — Dialoge und Formulare des Desktops auf einen Stand (R-0714, R-0715, R-0716, R-0717, R-2208, R-2210, R-2212)

## Problem / Motivation

Sieben Dialoge zeichnen ihr eigenes Overlay: kein Anfangsfokus, keine Fokusfalle, Escape nur, solange der Fokus im
Overlay liegt, drei Arten, nach dem Löschen zu fragen. Viele Formulare füllen sich per `$effect` aus ihren Props; das hat
schon eine Endlosschleife ausgelöst. Verbindungen prüft nur der Launcher auf URL-Schema und Portbereich. Das Formular
eines Checks und die Zeit-Helfer stehen doppelt da, Zahlfelder springen beim Leeren auf 1, Fehler stehen nur im Toast.

## Ziel und Nicht-Ziele

- Alle Formular-Dialoge laufen über `ui/Modal.svelte`; jedes Löschen fragt über `confirmDialog`.
- Ein Formular entsteht je Öffnen neu und liest seine Werte einmal, wie `SettingsDialog` heute. Ausnahme: der
  Workspace-Editor bleibt im Picker montiert und füllt sein Formular beim Öffnen per Effekt. Karten der Vorlagen haben
  eine stabile Kennung als Key.
- Beide Editoren einer Verbindung prüfen gleich (Name, Host oder http(s)-URL, Port 1–65535).
- `CheckDefFields.svelte` trägt die gemeinsamen Felder von Check und Vorlage, ein Modul die Zeit-Helfer.
- Ein geleertes Zahlfeld bleibt leer und wird beim Speichern bemängelt; ein Fehler steht am Feld, der Toast bleibt.
- Der Verlauf lädt mit dem Aktualisieren der Seite nach, die Füllprognose braucht mindestens 24 Stunden Messung,
  „Keine Daten“ erscheint erst nach dem Laden.
- Toter Code geht: Commands `check_server_cert` und `start_tunnel`, Monitoring-Filter, `isAuthenticated`,
  `@tauri-apps/plugin-shell` im JS.
- Nicht: neue Optik, `Login` und `RdpSession` (keine Formular-Dialoge), API-Änderungen.

## Lösung

`Modal` bekommt `top` (Ebene über einem Dialog: Einstellungen, Passwort) und `panelClass`. Die Escape-Wächter der Dialoge
entfallen, weil nur das oberste Modal reagiert. Der Aufrufer mountet den Dialog
unter `{#if}`, darum beginnt jedes Öffnen mit einem frischen Formular; das Prop `open` entfällt.

## Risiken und Rollback

- Live-Specs greifen auf `.editor-overlay`, `.pw-panel` und `.sm-panel` zu: Sie wechseln auf `MODAL`/`MODAL_PANEL` aus
  `e2e/test/lib/live.js` bzw. die Klasse, die das Panel behält.
- `start_tunnel` und `check_server_cert` verschwinden aus der IPC-Fläche; kein UI-Aufrufer (Inventartest).
- Rollback per Revert, Task für Task.

## Betroffene Komponenten

desktop-ui, desktop (Commands), desktop-e2e. Doku: Changelog; `docs/admin` nur, wo ein Löschen beschrieben ist.
