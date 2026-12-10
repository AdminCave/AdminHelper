<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-6 — Testcode-Audit Monitoring, Teil F (R-2301)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `monitoring-b` (`.ah-out/audit/tests/`, lokal). Nur pytest-Testcode unter
`apps/monitoring/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2301 (TMB-05):** `test_sql_query_is_a_fixed_name_not_sql_text` und `test_malformed_field_names_are_rejected`
  ändern ein Feld des gültigen Checks, lassen aber dessen Regeln auf `status_code` stehen. Das Modul fällt dann immer
  an „rule field … is not among the check's fields“ (`app/catalog/model.py`, `_consistent`) durch, auch wenn SQL-Text
  als `query` oder ein Feldname wie `x;rm` erlaubt wäre. Beide prüften nur `.modules == {}`.

## Ziel & Nicht-Ziele
Ziel: beide Tests scheitern an der benannten Eigenschaft: ohne Regeln und Karte, mit der Fehlermeldung des Feldes
(`checks.0.query`, `invalid field name`). Nicht-Ziele: Produktcode ändern.

## Zugeschnitten und zurückgestellt
Acht Zeilen des Zugs sind so nicht baubar und wandern mit `zurückgestellt --until`:
- Produkt ungeprüft oder ungefixt: R-2253 (R-2007), R-2254 (R-1955), R-2305 (R-2006), R-2306 (R-2142): der Test
  deckt den Fehler, den die Produktzeile erst behebt, und wäre bis dahin rot.
- Harness (Kevin): R-2300 (Fuzz-Lauf gegen Postgres, `run.sh`), R-2302 und R-2303 (Scope-Eintrag in
  `.github/scripts/ci_changes.py` für die gelesenen Go-Dateien und Golden-Dateien), R-2304 (hängt an R-2303).

## Betroffene Komponenten & Dateien
Komponente `monitoring`: `apps/monitoring/tests/test_catalog.py` (T1).

## Trade-offs
Statt eines neuen Helfers ohne Regeln: `rules=[]` und `card=[]` im Aufruf, wie im Befund vorgeschlagen; die übrigen
elf `.modules == {}`-Stellen ändern genau eine Sache und bleiben.

## Risiken & Rollback
Nur Testcode; Rollback ist `git revert` des Task-Commits.

## Doku-Impact
Keiner (nur Tests).

## Offene Fragen
Keine.
