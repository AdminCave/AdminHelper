<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-nachlese-7 — Nachlese Paketmeldung und Desktop-Dateien (R-2550, R-2555)

## Problem / Motivation

- R-2550: deb und rpm melden nach jedem Upgrade „Timer ist aktiv“, auch wenn der Timer abgeschaltet ist und es bleibt.
- R-2555, Nachlese kern-desktop-15:
  - Die Migration schreibt `prefs.json` ohne `schemaVersion`. `docs/developer/desktop.html` beschreibt sie für diese
    Datei; sie kam bisher erst mit dem ersten Speichern dazu.
  - Scheitert das Lesen der Geräte-Identität im Keyring, melden der Tunnelstart, die Erneuerung und der Client des
    Geräts „keine Identität“ statt des Keyring-Fehlers.
  - Für `build_client` gibt es keinen Test mit nicht lesbarem Keyring, ein Kommentar dort ist falsch, und ein Test setzt
    ein Feld, das schon leer ist.

## Ziel und Nicht-Ziele

- Die Pakete melden den Zustand, den der Timer nach dem Upgrade hat.
- `load_identity` gibt den Lesefehler weiter; die Aufrufer melden ihn.
- Nicht: das Löschen eines Workspace mit unlesbarem Eintrag lockern. Dass es dann anhält, ist so dokumentiert
  (`purge` in `launcher.rs`): Zu einem unlesbaren Eintrag kennt niemand die Keyring-Schlüssel, die mit weg müssen.
- Nicht: das Verhalten ohne Secret Service auf einem nie registrierten Gerät. Das ist eine eigene Frage an Kevin.

## Risiken und Rollback

`schemaVersion` ignorieren ältere Versionen. Die Erneuerung bricht bei nicht lesbarem Keyring mit Fehler ab, statt still
nichts zu tun; der nächste Lauf versucht es wieder. Rollback per Revert.

## Doku-Impact

Keine Seite: `docs/developer/desktop.html` beschreibt das Zielverhalten schon. Changelog-Eintrag.
