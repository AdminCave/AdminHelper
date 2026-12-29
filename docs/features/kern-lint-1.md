<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-lint-1 — Größe und Komplexität wachsen nicht weiter (R-0726)

## Problem / Motivation

Kein Lint begrenzt die Länge oder Verzweigung einer Funktion oder Datei. Die größten wachsen mit jedem Vorhaben; eine
Aufteilung hält nur, bis die nächste Änderung wieder anbaut.

## Ziel und Nicht-Ziele

- ruff (`C901`, `PLR0915`), clippy (`too_many_lines`, `cognitive_complexity`) und ESLint (`max-lines`,
  `max-lines-per-function`, `complexity`; Desktop-UI und Web) laufen als Fehler, die Grenze ist das heutige Maximum.
- Wer eine Datei oder Funktion aufteilt, senkt die Grenze auf das neue Maximum (Ratchet).
- Tests und Mockups der Oberflächen sind ausgenommen: ein `describe`-Block ist eine Funktion. Das Wörterbuch
  (`dictionaries.ts`) und die API-Typen sind Daten, keine Logik, und zählen nicht zur Dateilänge.
- Nicht: Go (bräuchte ein neues Werkzeug in der CI), Aufteilungen selbst.

## Risiken und Rollback

Ein offener Branch, der über das heutige Maximum wächst, wird in der Merge Queue rot; er teilt auf oder hebt die Grenze mit
Begründung an. Rollback per Revert.

## Betroffene Komponenten

server, monitoring, ca-issuer, scripts, desktop, desktop-ui, web (nur Lint-Konfiguration). Doku: DEVELOPMENT.md.
