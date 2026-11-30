# kern-monitoring-58 — Länge der Objektlisten einer Check-Config

Roadmap: R-1882.

## Problem / Motivation
Die Listen der Check-Config, die Objekte ausnehmen oder nennen (`ignore_mounts`, `ignore_devices`,
`ignore_containers`, `exclude_vmids`, `ignore` und `services` in `apps/monitoring/app/check_configs.py`), haben
keine Längengrenze. `list_entries` (`apps/monitoring/app/exception_scope.py:246`) dedupliziert sie mit einer
Listensuche, also quadratisch in der Länge, und läuft beim Lesen jedes Checks.

## Ziel & Nicht-Ziele
- Ziel: jede dieser Listen nimmt höchstens `CONFIG_LIST_MAX` = 500 Einträge, die Zeichenkettenform von `ignore`
  höchstens 16384 Zeichen; mehr lehnt die Validierung beim Speichern ab (422 mit Feldnamen).
- Ziel: `list_entries` dedupliziert in linearer Zeit (Menge der gesehenen Einträge, nicht hashbare Einträge wie
  bisher per Vergleich), Reihenfolge und Ergebnis bleiben gleich; das gilt auch für früher gespeicherte, längere
  Listen.
- Nicht-Ziel: `fields`/`rules` der Probe-Config, Länge einzelner Einträge (Muster begrenzt `PATTERN_MAX`).

## Betroffene Komponenten & Dateien
- `apps/monitoring/app/check_configs.py` (Felder Z. 94, 114–115, 119, 139, 158).
- `apps/monitoring/app/exception_scope.py:246` (`list_entries`).
- Tests: `apps/monitoring/tests/test_check_configs.py`, `apps/monitoring/tests/test_exception_scope.py`.

## Datenmodell / API / Migrationen
Keine Migration. Die Config bleibt `dict` im API-Schema (OpenAPI unverändert); neu ist nur die Ablehnung zu langer
Listen beim Anlegen, Ändern und im Template.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- Grenze 500: weit über realen Listen (Mounts, Platten, Container, VMIDs eines Hosts), klein genug für lineare
  Kosten je Lesen. Alternative ohne Grenze nur mit linearer Deduplizierung: begrenzt die Kosten, nicht die Größe.
  Empfehlung: beides.

## Risiken & Rollback
Ein gespeicherter Check mit mehr als 500 Einträgen lässt sich erst nach Kürzen der Liste ändern (Meldung nennt das
Feld); gelesen und ausgewertet wird er weiter. Rücknahme: Task revertieren.

## Doku-Impact
`docs/admin/monitoring.html` und `docs/en/admin/monitoring.html`: ein Satz zur Grenze im Absatz zur strikten
Validierung; `changelog.d/kern-monitoring-58.md`.

## Offene Fragen
Keine.
