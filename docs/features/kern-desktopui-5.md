<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-5 — Desktop-UI: „Verbinden" speichert keinen ungespeicherten Entwurf

Roadmap: R-2059 (BUG), R-2354 (REF, nur der Test zu UIL-04).

## Problem / Motivation
Im lokalen Modus ruft `markConnectionUsed` (`apps/desktop/ui/src/lib/stores/connectFlow.ts:196`) `upsert` mit der
übergebenen Verbindung auf, auch wenn sie nicht in der Liste steht. „Verbinden" im Editor einer neuen, noch nicht
gespeicherten Verbindung schreibt den Entwurf so nach `connections.json`, ohne dass der Nutzer gespeichert hat.

## Ziel & Nicht-Ziele
- Ziel (Kevin 2026-12-22): Ein Entwurf wird beim Verbinden nicht gespeichert. Steht die Verbindung nicht in der
  lokalen Liste, schreibt `markConnectionUsed` nichts: kein `upsert` und kein Eintrag in die lokale
  Sitzungs-Historie (die Historie hinge sonst an einer Kennung, die es nicht gibt). Die Verbindung selbst öffnet
  wie bisher.
- Nicht-Ziel: Server- und Sync-Modus (dort schreibt „Verbinden" nichts Lokales), Editor-Texte.

## Betroffene Komponenten & Dateien
`apps/desktop/ui/src/lib/stores/connectFlow.ts`, `apps/desktop/ui/src/lib/stores/connectFlow.test.ts`,
`changelog.d/kern-desktopui-5.md`.

## Datenmodell / API / Migrationen
Keine.

## Trade-offs & Alternativen
Speichern zur Regel machen und im Editor benennen: von Kevin verworfen (2026-12-22).

## Risiken & Rollback
Gering; eine gespeicherte Verbindung verhält sich wie bisher (Test bleibt). Rollback: Revert des Task-Commits.

## Doku-Impact
Kein dokumentiertes Verhalten unter `docs/` beschreibt das Speichern beim Verbinden; nur das Changelog-Fragment.

## Offene Fragen
Keine.
