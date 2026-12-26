<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-20 — Desktop: nicht lesbarer Eintrag der Geräte-Identität

Roadmap R-2634, R-2635.

## Problem
- **R-2634:** Kennt ein Workspace beim Löschen keinen Server (`workspace.json` lädt nicht), fragt der Purge nur, ob es eine
  Identität gibt. Ist deren Eintrag im Schlüsselspeicher beschädigt, ist das ein Fehler, und das Löschen bricht jedes Mal ab.
- **R-2635:** Registriert sich ein Gerät mit einem Token, während sein alter Eintrag nicht lesbar ist, nennt die
  Oberfläche nur den Erfolg.

## Ziel
Ein nicht lesbarer Eintrag hält das Löschen eines Workspace nicht auf. Nach einer Registrierung steht derselbe Hinweis wie
nach dem Zurücksetzen, wenn der alte Eintrag nicht lesbar war. „Lesbar“ heißt dabei: ein Zertifikat, das sich lesen
lässt, nicht nur ein PEM-Rahmen. Nicht-Ziel: neue Routen, Änderungen am Server.

## Komponenten
`apps/desktop/src-tauri/src/enrollment.rs`, `launcher.rs`, `commands.rs`; `apps/desktop/ui/src`: `lib/bridge/index.ts`,
`lib/i18n/dictionaries.ts`, `components/Login.svelte`, `components/settings/DeviceSection.svelte` und Tests.

## Vertrag
Das Tauri-Kommando `enroll_with_token` liefert einen Wahrheitswert: ob ein nicht lesbarer Eintrag ersetzt wurde.

## Risiken und Rollback
Ein gesperrter Schlüsselspeicher bleibt ein Fehler und löscht nichts. Die Registrierung prüft den Server weiter gegen die
gepinnte CA. Rollback: Revert der Commits.

## Doku-Impact
`docs/admin/troubleshooting.html`, `docs/developer/desktop.html`, je DE und EN; CHANGELOG-Fragment.

## Offene Fragen
Keine.
