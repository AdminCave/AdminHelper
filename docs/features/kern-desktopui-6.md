<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-6 — Desktop-UI: Passwort merken nur für gespeicherte Verbindungen, Nachlese

## Problem / Motivation
- **R-2540:** Im lokalen und im Sync-Workspace bietet der Passwort-Dialog „Passwort merken“ auch für einen Entwurf an
  (im Editor „Verbinden“ vor „Speichern“). Wird der Entwurf verworfen, bleibt im Keyring ein Eintrag ohne Verbindung.
- **R-2477:** `connectFlow.test.ts` hängt von der Reihenfolge ab: Ein Test setzt `getMappings` dauerhaft um, mit
  `--sequence.shuffle` fällt „tunnel resolution without mappings“.
- **R-2495:** Der Test zur abgelaufenen Sitzung im Benachrichtigungs-Center prüft das Leeren der Liste nicht;
  `wheelChunks` hat keine Obergrenze; das abgelöste RDP-Fenster zeigt keine Statusleiste, obwohl `main.ts` und die Doku
  ungefangene Fehler in jedem Fenster dorthin versprechen.

## Ziel & Nicht-Ziele
- Ziel: „Passwort merken“ in jeder Art von Workspace nur für eine Verbindung aus der Liste; das abgelöste RDP-Fenster
  zeigt die Statusleiste wie das abgelöste Terminal; ein Rad-Ereignis erzeugt höchstens 32 Zeigerereignisse.
- Nicht-Ziel: Aufräumen schon verwaister Keyring-Einträge.
- R-2488 und R-2567 fahren in kern-desktopui-7 (dieselben Dateien wie ein offener Branch), ebenso der Punkt zum
  i18n-Schlüsseltest aus R-2495.

## Betroffene Komponenten & Dateien
`apps/desktop/ui/src/lib/stores/connectFlow.ts`, `lib/rdp/input.ts`, `components/terminal/DetachedRdp.svelte`, ihre Tests
und `lib/stores/notifications.test.ts`.

## Datenmodell / API / Migrationen
Keine.

## Trade-offs & Alternativen
Der Dialog könnte das Merken anbieten und den Entwurf dabei speichern; „Verbinden“ speichert aber bewusst nichts
(R-2059).

## Risiken & Rollback
Gering, reiner UI-Zweig; Rollback per Revert.

## Doku-Impact
`docs/developer/desktop.html` und `docs/en/developer/desktop.html`, Absatz zum RDP-Passwort; CHANGELOG-Fragment.

## Offene Fragen
Keine.
