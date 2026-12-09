<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-31 — Nachlese kern-monitoring-60, -61, -62 (R-1938, R-1939, R-1943, R-1945)

## Problem
- **R-1938:** Der Doc-Kommentar von `MonitorExceptionReviewReason` (`types.ts`) nennt `condition_gone` nicht; der Text
  `monitoring.objects.drawer.ruleExceptions` („Eine Ausnahme nimmt {count} Regel(n) …“) ist bei `count > 1` schief,
  weil jede Regel ihre eigene Ausnahme hat.
- **R-1939:** `docs/developer/monitoring.html` (DE+EN) zählt bei `review_reason` nur `no_object`, `migrated`,
  `permanent_old` auf; `condition_gone` steht erst bei `_described`.
- **R-1943:** doppelter JSDoc vor `MonitorCheckRule` (`types.ts`); die Admin-Doku zur Dämpfung (DE+EN) nennt nicht,
  dass `denied` und `no_credential` keine Messung sind und je Bericht zählen.
- **R-1945:** `end_exception` (`routers/exceptions.py`) schreibt das Ende ohne `ended_at IS NULL`; beendet das System
  dieselbe Ausnahme zeitgleich, verliert dessen Zuschreibung (`ended_reason`).

## Ziel & Nicht-Ziele
Jedes Nit wird behoben. Kein neues sichtbares Verhalten außer dem korrigierten UI-Text und dem 409 statt eines
überschriebenen Endes. Keine API-Form-, Schema- oder Migrationsänderung.

## Betroffene Komponenten & Dateien
`apps/desktop/ui` (`types.ts`, `dictionaries.ts`, `ObjectDrawer.test.ts`), `apps/monitoring`
(`routers/exceptions.py`, Test), `docs/developer/monitoring.html`, `docs/admin/monitoring.html` (je DE+EN).

## Doku-Impact
Zwei Absätze (DE+EN) korrigiert: `review_reason` in der Entwickler-Doku, Dämpfung bei Probe-Checks in der Admin-Doku.

## Risiken & Rollback
Gering. R-1945 ändert nur den Rennfall: der zweite Beender bekommt 409 wie bei einer schon beendeten Ausnahme
(`_open`). Je Task einzeln zurücknehmbar.

## Offene Fragen
Keine.
