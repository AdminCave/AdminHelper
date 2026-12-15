<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-4 — Desktop-UI: Schreiber auf Settings und lokale Verbindungen serialisieren

Roadmap: R-2058 (BUG). R-2059 und R-2354 fahren nicht mit (siehe unten).

## Problem / Motivation
Jeder Schreiber der Settings liest das ganze Objekt aus dem Store, ändert ein Feld und schreibt das ganze
Objekt zurück (`apps/desktop/ui/src/lib/stores/session.ts:151-185`, `settings.ts:78-93`,
`terminalPrefs.ts:42`, Login `session.ts:115`). Zwei Schreiber, die sich überlappen (Favorit setzen, während
die offenen Sitzungen gespeichert werden), lesen denselben Stand: der zweite Schreibvorgang löscht die Änderung des
ersten (Lost Update). Dasselbe gilt im lokalen Modus für die Verbindungsliste: `upsert`, `upsertMany`, `remove`,
`removeMany` (`connections.ts:168-277`) rechnen die neue Liste vor dem `await` aus und schreiben sie ganz.

## Ziel & Nicht-Ziele
- Ziel: Schreibvorgänge auf Settings laufen nacheinander, jeder rechnet seinen Stand aus dem Ergebnis des vorigen;
  dasselbe für die lokale Verbindungsliste. Zwei überlappende Änderungen bleiben beide erhalten.
- Nicht-Ziel: Sperren zwischen Fenstern oder Prozessen (jedes Workspace-Fenster ist ein eigener Prozess mit eigener
  Datei); der Server- und Sync-Modus (Server ist Eigentümer bzw. die Liste ist flüchtig).

## Betroffene Komponenten & Dateien
`apps/desktop/ui/src/lib/stores/session.ts`, `settings.ts`, `terminalPrefs.ts`, `connections.ts`, ihre Tests
(`session.test.ts`, `settings.test.ts`, `terminalPrefs.test.ts`, `connections.test.ts`),
`apps/desktop/ui/src/components/settings/SettingsDialog.svelte` (übergibt nur noch seine Felder).

## Datenmodell / API / Migrationen
Keine. Tauri-IPC unverändert (`save_settings`, `save_connections` bekommen weiterhin das ganze Objekt).

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- Empfehlung: je Datei eine Promise-Kette im Modul (wie heute schon `terminalPrefs.ts` für sich), die eine
  Änderungsfunktion `(aktuell) => neu` erst ausführt, wenn der vorige Schreibvorgang fertig ist.
- Alternative: Feld-Patches in Rust (`save_settings_patch`). Mehr Vertrag (Tauri-Command, Typen), dieselbe Wirkung
  im einzigen Prozess des Fensters; verworfen.

## Risiken & Rollback
Ein hängender Schreibvorgang hielte die folgenden auf; ein Fehler darf die Kette nicht abbrechen (jeder Schritt fängt
seinen Fehler, der Aufrufer bekommt ihn trotzdem). Rollback: Revert der Task-Commits.

## Doku-Impact
Keine Seite unter `docs/` beschreibt das Speichern der Settings; nur `changelog.d/kern-desktopui-4.md`.

## Nicht im Zug
- R-2059 (Entwurf beim Verbinden): Frage an Kevin zum sichtbaren Verhalten, offen seit 2026-12-14.
- R-2354 (Test-Lücken UIL-03/04): der UIL-03-Test entsteht hier als roter Test zu R-2058; UIL-04 hängt an R-2059.
  Beide Zeilen wandern nach `tasks/kern-desktopui-5.md`.

## Offene Fragen
Keine für diesen Zug.
