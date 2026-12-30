# Nachlese 53: Flake im Audit-Test und zwei Nits

## Problem
- **R-2674:** `test_provision_token_audit.py` liest die Audit-Zeilen ohne `ORDER BY` und vergleicht sie als Liste;
  die CI auf `main` war damit einmal rot (Lauf 52743640103).
- **R-2672:** die Null-Matrix (`test_update_null_matrix.py`) lässt beim Anlegen noch optionale Felder leer.
- **R-2670:** eine überlange Zeile in `docs/features/kern-deps-14.md`.

## Ziel & Nicht-Ziele
Nur Tests und eine Zeilenumbruch-Korrektur. Kein Produktcode.

## Betroffene Komponenten
`apps/server/tests/`, `docs/features/kern-deps-14.md`.

## Doku-Impact
keine (kein dokumentiertes Verhalten).

## Risiken & Rollback
Ein gefülltes Feld kann eine Produktlücke zeigen; dann Roadmap-Zeile statt Produktfix. Rollback: Revert.
