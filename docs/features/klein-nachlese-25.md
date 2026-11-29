# klein-nachlese-25 — Nachlese arch-monitoring-neu-p1b (R-1791)

## Problem
Vier Prüfer-Hinweise aus arch-monitoring-neu-p1b (Stellen am Stand von origin/main frisch geprüft):
- `apps/monitoring/tests/test_template_sync.py:364`: "so do the server's exceptions" liest sich als "bleiben"; gemeint ist: sie gehen mit dem Server.
- `apps/monitoring/app/alert_bundle.py:191`: eine Docstring-Zeile ist über 100 Zeichen lang (`ruff.toml`: line-length 100; E501 ist nicht gewählt, der Absatz ist nur ungleichmäßig umbrochen).
- `apps/monitoring/tests/test_objects_api.py:204`: kein Fall hat eine Server-Ausnahme als engste Ausnahme; eine falsche `server_id` an `_exception` bliebe grün.
- `README.md:503`: die `routers/`-Liste nennt `exceptions`, `findings` und `objects` nicht.

## Ziel & Nicht-Ziele
Nur diese vier Stellen. Kein Laufzeitverhalten ändert sich; neu ist ein Testfall.

## Betroffene Dateien
`apps/monitoring/tests/test_template_sync.py`, `apps/monitoring/app/alert_bundle.py`, `apps/monitoring/tests/test_objects_api.py`, `README.md`, `changelog.d/klein-nachlese-25.md`.

## Doku-Impact
README (Einzeiler, nur Englisch vorhanden); Changelog-Fragment (englisch, umlautfrei).

## Risiken & Rollback
Kommentar, Docstring, Testfall, Listenzeile. Revert je Task.

## Offene Fragen
Keine.
