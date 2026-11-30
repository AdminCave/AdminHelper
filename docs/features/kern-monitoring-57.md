# kern-monitoring-57 — Teardown der Unit-DB, Längengrenzen, Listenform der Check-Config

Roadmap: R-1850, R-1852, R-1848.

## Problem
- **R-1850:** Die Session-Fixture `_postgres_unit_engine` (`apps/monitoring/tests/conftest.py`) löscht die
  Unit-Datenbank am Ende mit `DROP DATABASE … WITH (FORCE)`. Das scheitert ab und zu mit `InsufficientPrivilege`:
  Ein Backend, das der Testnutzer nicht beenden darf (vermutlich Autovacuum), hängt noch an der Datenbank. Der
  Lauf ist dann rot, obwohl alle Tests grün waren.
- **R-1852:** `ExceptionInput.scope_value` hat die Grenze von `ServerId` schon seit R-1792. Offen sind
  `TemplateAssign.hostname` und `TemplateAssign.server_name` (`apps/monitoring/app/schemas.py`): ohne Grenze,
  obwohl sie gespeichert und in Meldungen eingesetzt werden.
- **R-1848:** `composed_config` (`apps/monitoring/app/exception_scope.py`) gibt die Liste eines Checks
  (etwa `ignore` des Dienste-Checks) nur dann als Liste zurück, wenn Ausnahmen bestehen. Ohne Ausnahme kommt die
  gespeicherte Form, beim Dienste-Check oft ein CSV-String. Welche Form ein Client liest, hängt also von den Daten ab.

## Ziel und Nicht-Ziele
- R-1850: Der Teardown wartet kurz und versucht es erneut, wenn ein fremdes Backend noch hängt. Nach einigen
  Versuchen scheitert er laut. Kein stilles Liegenlassen der Datenbank.
- R-1852: `hostname` und `server_name` bekommen höchstens 255 Zeichen, wie `ServerId`. Länger gibt 422.
- R-1848 (Kevin 2026-11-30: immer Liste): Beim Lesen kommt die Liste jedes Check-Typs mit Objektart immer als
  Liste, auch ohne Ausnahmen und auch bei CSV im Speicher. Schreiben nimmt weiter beides an. Der Speicher wird
  nicht migriert.
- Nicht-Ziel: andere Felder der Config normalisieren.

## Betroffene Komponenten und Dateien
monitoring: `tests/conftest.py`, ein neuer Test zum Teardown, `app/schemas.py`, `app/exception_scope.py`,
`tests/test_templates_router.py`, die Tests zu `composed_config`, `tests/openapi.snapshot.json`.

## Datenmodell / API / Migrationen
Keine Migration. API: Neue Grenze an zwei Eingabefeldern (OpenAPI-Snapshot ändert sich). Lesende Form von
`config.<liste>` wird stabil eine Liste (Kevins Entscheidung).

## Trade-offs
- R-1850: Wiederholen statt Rechte erweitern. Der Testnutzer darf Autovacuum nicht beenden, und mehr Rechte für
  Tests wären der falsche Weg.
- R-1848: Ein Client, der einen String erwartet hat, liest jetzt eine Liste. Web und Desktop lesen Listen schon.

## Risiken und Rollback
Klein, jede Task ist einzeln zurücknehmbar.

## Doku-Impact
R-1848: ein Satz in `docs/admin/monitoring.html` und `docs/en/admin/monitoring.html` zur Listenform beim Lesen,
dazu `changelog.d/kern-monitoring-57.md`. R-1852: im Changelog-Fragment. R-1850: keine (Test-Harness).

## Offene Fragen
Keine. Die Form der API hat Kevin am 2026-11-30 entschieden.
