<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-rdp-14 — Desktop: ein gescheitertes Überschreiben per SFTP lässt die alte Datei stehen

Roadmap: R-2056 (BUG). Die übrigen Zeilen des Zugs fahren in `kern-rdp-15`: R-1971 und R-2182 überlappen
`feature/kern-desktop-13` (`commands.rs`), R-2184 wartet auf Kevins Antwort zum Schalter je Verbindung.

## Problem / Motivation
Ein Upload mit `overwrite` entfernt das Ziel (`apps/desktop/src-tauri/src/sftp.rs:583-585`) und benennt erst dann die
Teildatei um (`:586-588`). Scheitert das Umbenennen, räumt der Upload die Teildatei weg (`:592-594`): Ziel und neue
Datei sind beide verloren. Die Doku verspricht das Gegenteil (`docs/developer/desktop.html`, SFTP-Abschnitt): „Ein
abgebrochener Upload lässt die alte Datei stehen“.

## Ziel & Nicht-Ziele
- Ziel: Scheitert das Umbenennen beim Überschreiben, liegt die alte Datei wieder unter ihrem Namen.
- Nicht-Ziele: `posix-rename@openssh.com` selbst über `extended` senden (russh-sftp 3.0.1 bietet weder die
  Erweiterung noch eine allgemeine Extended-Anfrage, `client/session.rs`); Atomarität gegenüber anderen Schreibern.

## Betroffene Komponenten & Dateien
`apps/desktop/src-tauri/src/sftp.rs` (Upload und sein Test gegen OpenSSHs `sftp-server`), Doku
`docs/developer/desktop.html` + `docs/en/developer/desktop.html`, `changelog.d/kern-rdp-14.md`.

## Datenmodell / API / Migrationen
Keine; Tauri-Commands unverändert.

## Externe Integrationen
SFTP v3 `SSH_FXP_RENAME` ersetzt auf OpenSSH kein bestehendes Ziel (draft-ietf-secsh-filexfer-02, 6.5); der Fix
nutzt deshalb zwei Umbenennungen: Ziel auf `.<name>.ah-old`, Teildatei aufs Ziel, danach die Sicherung weg. Scheitert
das zweite Umbenennen, geht die Sicherung zurück aufs Ziel.

## Trade-offs & Alternativen
- Sicherung per Umbenennen (empfohlen): kein Kopieren, auch bei großen Dateien billig; bricht die Verbindung genau
  zwischen den beiden Umbenennungen, liegt die alte Datei unter `.<name>.ah-old` statt gar nicht mehr.
- Ein Hardlink als Sicherung (`hardlink@openssh.com`): nicht jeder Server hat ihn, und der Pfad ohne ihn bliebe der
  heutige.
- Nur Ordner und andere Nicht-Dateien als Ziel bleiben wie heute (das Umbenennen scheitert, nichts wird ersetzt).

## Risiken & Rollback
Eine liegengebliebene `.ah-old`-Sicherung räumt der nächste Upload derselben Datei nur dann weg, wenn das Ziel
existiert (sonst wäre sie die einzige Kopie). Rollback: Revert.

## Doku-Impact
`docs/developer/desktop.html` DE+EN, SFTP-Absatz: Ersetzen über die Sicherung statt Entfernen; CHANGELOG-Fragment.

## Offene Fragen
Keine.
