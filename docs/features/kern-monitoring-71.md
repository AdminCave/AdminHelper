<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-monitoring-71 — Ausnahmen beim Wechsel der Prüfart

Roadmap R-2630.

## Problem
Wechselt ein Check seine Prüfart, bleiben die schlichten Ausnahmen seiner alten Liste in Kraft (z. B. `ignore` eines
Dienst-Checks). Kommt der Check später im Modus `list` auf `service_process` zurück, nehmen sie dort Dienste aus, die
er ausdrücklich nennt. Der direkte Wechsel von `auto` nach `list` beendet sie schon heute.

## Ziel
Mit der Prüfart endet, was auf ihrer Liste stand, per `PUT` und beim Vorlagen-Sync. Nicht-Ziel: Ausnahmen mit Bedingung,
Dauer oder anderer Wirkung; sie bleiben, wie sie sind.

## Komponenten
`apps/monitoring/app/routers/checks.py`, `apps/monitoring/app/template_sync.py`, ihre Tests, Entwicklerdoku DE und EN.
Keine Migration, keine neue Route.

## Entscheidungen
- Die Einträge gehen nicht in die neue Config: Die neue Prüfart hat eine andere Liste oder keine.
- Ausnahmen, die vor dem Update auf diesem Weg liegen geblieben sind, bleiben; die Verwaltung zeigt sie.

## Risiken und Rollback
Wer die Prüfart hin und zurück stellt, trägt die Liste neu ein. Die beendeten Ausnahmen stehen mit Urheber im Verlauf.

## Doku-Impact
`docs/developer/monitoring.html` und die EN-Fassung: ein Satz. CHANGELOG-Fragment.

## Offene Fragen
Keine.
