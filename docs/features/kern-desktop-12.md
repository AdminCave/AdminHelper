<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-12 — Desktop: Purge nach dem Timeout, Neustart nach einem Update, Doku-Links je Version

Roadmap: R-2050, R-2177, R-2179 (aus dem Projekt-Audit 2026-12-09). Zeilenangaben `origin/main@96264746b`, Pfade unter
`apps/desktop/src-tauri/src/`. Die übrigen Zeilen des Zugs (R-1970, R-2049, R-2051, R-2175, R-2176, R-2178) ändern
Dateien, die `feature/kern-desktop-10` (#808) offen hat, R-2046 und R-2163 warten auf Kevin; alle acht fahren in
`tasks/kern-desktop-13.md`.

## Problem / Motivation
- **R-2050:** `delete_within` (`launcher.rs:273`) wartet bis zu 120 s auf den Purge und gibt dann mit `TimedOut` auf.
  Der Purge läuft weiter, `DELETE_GUARD` (`launcher.rs:75`) ist aber frei, ein zweiter Delete läuft daneben. Endet der
  Purge später mit Erfolg, nimmt ihn niemand aus `workspaces.json`: der Eintrag ohne Verzeichnis fällt aus der Liste
  (`list`, `launcher.rs:83`), und niemand kann ihn mehr löschen.
- **R-2177:** `AppSpawner::new` (`launcher.rs:546`) nimmt `std::env::current_exe()`. Ersetzt ein Paket-Update das
  Programm, während die App läuft, liefert Linux den Pfad mit dem Zusatz ` (deleted)`; jedes Öffnen, Löschen und der
  Start des Launchers scheitern dann mit „not found“.
- **R-2179:** `doc_url` (`doc_link.rs:13`) zeigt auf `blob/main/docs/`, also auf den Stand von `main`, nicht auf die
  installierte Version.

## Ziel & Nicht-Ziele
- Ein Purge, der die Frist überzieht, bleibt beaufsichtigt: der nächste Delete wartet auf ihn, und sein Erfolg nimmt
  den Workspace aus der Registry. Die Meldung an das UI sagt, dass der Purge weiterläuft.
- Nach einem Update startet der Desktop das neue Programm unter dem alten Pfad.
- Doku-Links zeigen auf den Tag der installierten Version (`blob/v<version>/docs/`).
- Nicht-Ziel: eine gehostete, gerenderte Doku (gibt es nicht); ein Abbruch des Purge.

## Betroffene Komponenten & Dateien
`launcher.rs` (Delete, Spawner und Tests), `doc_link.rs`; Doku `docs/developer/desktop.html` DE+EN;
`changelog.d/kern-desktop-12.md`. Keine API, keine Migration, kein Wire-Format.

## Trade-offs & Alternativen
- R-2050: den Purge nach der Frist beenden (kill) ließe einen halb gelöschten Workspace zurück (Server-Revoke ohne
  lokales Löschen). Empfohlen und umgesetzt: weiter beaufsichtigen; das Delete-Recht wird ein Token (Mutex + Condvar),
  das mit dem Kind an einen Wächter-Thread geht.
- R-2177: `/proc/self/exe` hilft nicht (zeigt auf dasselbe gelöschte Inode). Der Pfad ohne den Zusatz wird genommen,
  wenn er existiert; sonst bleibt der alte.
- R-2179: Ein Tag existiert für jede ausgelieferte Version (`check-versions.sh` hält Cargo- und Tauri-Version gleich);
  ein Dev-Build zwischen zwei Releases trägt die Version des letzten.

## Risiken & Rollback
Gering; jede Task ist für sich zurücknehmbar. Der Wächter-Thread hält das Delete-Token so lange wie der Purge läuft:
ein für immer hängender Purge sperrt weitere Deletes bis zum Ende des Launchers (heute: läuft parallel weiter).

## Doku-Impact
`docs/developer/desktop.html` DE+EN: Abschnitt Löschen (Frist, danach beaufsichtigt), `open_doc` (Version), Start
neuer Prozesse nach einem Update. CHANGELOG-Fragment.

## Offene Fragen
keine
