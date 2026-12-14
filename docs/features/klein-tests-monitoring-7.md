<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-7 — Testcode-Audit Monitoring, Teil G (R-2309, R-2310, R-2311, R-2312, R-2313, R-2398)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `monitoring-b` (`.ah-out/audit/tests/`, lokal), TMB-13 bis TMB-17 und
TMB-19. Nur pytest-Testcode unter `apps/monitoring/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2309 (TMB-13):** `fetch_inventory` (`app/tag_sync.py`) ist der einzige Schutz davor, dass ein Hub-Ausfall jede
  materialisierte Zuweisung abbaut (`None` statt `[]`). Kein Test ruft die Funktion auf; alle ersetzen sie.
- **R-2310 (TMB-14):** `DELETE /templates/{id}/assign/{server_id}` hat auf Routen-Ebene nur den 404-Fall.
- **R-2311 (TMB-15):** der Routen-Lauf in `test_internal_key_routes.py` sendet nie einen gültigen Agent-Key; eine
  Admin-Route mit `Depends(require_agent)` bliebe grün.
- **R-2312 (TMB-16):** drei lokale `client_db`-Kopien setzen die Prozess-Globalen aus `conftest.py` nicht zurück; ein
  Test schreibt direkt in `_last_reports`.
- **R-2313 (TMB-17):** `test_ssrf.py` hat 0,5-s-Wanduhrschranken, 5-s-Wartefristen (Regel: mindestens 30 s) und einen
  Lookup am echten Resolver.
- **R-2398 (TMB-19):** `test_toggle_marks_enabled_and_toggling_back_clears_it` prüft seit R-1637 das Gegenteil seines
  Namens.

## Ziel & Nicht-Ziele
Ziel: jede Zeile als Test oder Testumbau, mit Gegenprobe am Produktcode (Mutation, rot, zurück). Nicht-Ziele:
Produktcode ändern.

## Zugeschnitten und zurückgestellt
- R-2307 (Abfrageform `GET /objects`) und R-2308 (Dubletten je `def_id`, Nebenläufigkeit): ein Test wäre bis zum Fix
  von MON-02 (R-1956) bzw. MON-03 (R-2003) rot oder nähme das heutige Verhalten als Soll fest; `zurückgestellt --until`.
  Teil (b) von R-2308 ist eine Datenmigration (Kevins Bereich).
- R-2397 (Katalog-Helfer, 49 Dateien): eigener Zug `klein-tests-monitoring-8`, ein mechanischer Umbau mit eigener
  Prüfung.

## Betroffene Komponenten & Dateien
Komponente `monitoring`: `test_tag_sync.py` (T1), `test_templates_router.py` (T2), `test_internal_key_routes.py`
(T3), `conftest.py`, `test_agent_report.py`, `test_pagination.py`, `test_service_process_checker.py` (T4),
`test_ssrf.py` (T5), `test_template_overrides.py` (T6).

## Trade-offs
- T4: die drei Kopien auf die `conftest`-Fixture zu stützen ändert deren Auth-Überschreibungen; `test_pagination.py`
  überschreibt `require_agent` bewusst nicht. Gewählt wird der kleinere Weg des Befunds: der Reset der Prozess-Globalen
  wandert in eine autouse-Fixture in `conftest.py`, die lokalen Fixtures bleiben.
- T5: der unauflösbare Name läuft über einen gepatchten `getaddrinfo` statt über den echten Resolver.

## Risiken & Rollback
Nur Testcode; Rollback ist `git revert` des Task-Commits.

## Doku-Impact
Keiner (nur Tests).

## Offene Fragen
Keine.
