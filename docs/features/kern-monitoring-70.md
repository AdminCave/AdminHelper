<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-monitoring-70: Eine Ausnahme an einem Dienst gilt auch im Modus `list`

Zug `tasks/kern-monitoring-70.md`: R-1538, der Rest aus `arch-monitoring-neu-p2c` (dort T17, verschoben).

## Problem / Motivation

Schublade und Querschnitt „Dienste“ bieten den Knopf zum Ausnehmen auch für einen Dienst, den ein Check im Modus
`list` prüft. Die API legt die Ausnahme an, der Check bewertet den Dienst aber weiter: `_evaluate_list` in
`apps/monitoring/app/checkers/agent.py` liest die Ausnahmen nicht. Die Doku sagt heute, dass sie dort nicht wirkt.

## Ziel & Nicht-Ziele

- Ein ausgenommener Dienst zählt im Modus `list` nicht mehr, sein Objekt ist ausgenommen und nennt die Ausnahme. Sind
  alle Dienste ausgenommen, ist der Check „ok“.
- Sein letzter Stand bleibt in den Details: Endet die Ausnahme, gilt er sofort wieder.
- Die Einstellung `ignore` wirkt weiter nur im Modus `auto`; im Modus `list` streicht man den Namen. Die API macht dort
  aus `ignore` keine Ausnahmen mehr. Der Wechsel von `auto` nach `list` legt die geltenden in die Liste zurück; stellt
  ein Template den Check um, enden sie.
- Ausnahmen, die die Übernahme (R-1637) aus einem wirkungslosen `ignore` gemacht hat, gelten im Modus `list` erst, wenn
  jemand sie bestätigt oder geändert hat (Gruppe „Zur Prüfung“), dann sofort und ohne „wieder gut“.
- Keine Migration der Bestandsdaten.

## Betroffene Komponenten & Dateien

`apps/monitoring/app/`: `checkers/agent.py`, `exception_scope.py`, `routers/agent.py`, `routers/checks.py`, `routers/exceptions.py`,
`template_sync.py`, dazu ihre Tests. Doku: `docs/admin/monitoring.html`, `docs/developer/monitoring.html`,
`docs/developer/api-reference.html`, je DE und EN.

## Datenmodell / API / Migrationen

Kein neues Feld, keine Migration. `PUT /checks/{id}`: `ignore` bleibt im Modus `list` ein Eintrag der Liste.

## Trade-offs & Alternativen

Den Knopf im Modus `list` zu verstecken, wäre kleiner. Dann hätte ein Dienst als einzige Art keine Ausnahme mit Grund,
Bindung und Ablauf (R-1538).

## Risiken & Rollback

Wer mit 0.48.0 bis 0.48.3 im Modus `list` einen Eintrag unter `ignore` gespeichert hat, hat unbemerkt eine Ausnahme
angelegt. Sie wirkte bisher nicht und gilt nach dem Update; von einer gewollten ist sie nicht zu unterscheiden. Kevin
nimmt das hin (2026-12-26); der Changelog sagt, wo man es prüft. Zurücknehmbar per Revert ohne Datenfolgen.

## Doku-Impact

Die Sätze „wirkt im Modus `list` noch nicht“ in der Admin- und Entwicklerdoku, der Absatz zu den Listen in der
API-Referenz, der Changelog.

## Offene Fragen

Keine.
