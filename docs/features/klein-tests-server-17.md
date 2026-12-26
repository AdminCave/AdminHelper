# klein-tests-server-17 — Frist im Hook-Test

Roadmap R-2617.

## Problem
`apps/server/tests/test_hook_isolation.py` gibt dem Hook-Prozess in zwei Tests, die sein Ergebnis pruefen, nur 5 s
(`timeout=5`). Unter Last (um 12) lief der Start darueber, der Test
`test_hook_run_keeps_the_result_a_background_process_in_its_own_session_holds_open` war einmal rot.

## Aenderung
Beide Tests bekommen 30 s Prozess-Frist. Die Schranke `elapsed < 8` im Test zur ersten Grace bleibt: sie ist dort der
Gegenstand. Kein Produktcode.

## Doku-Impact
Keine.

## Risiken
Ein echter Haenger faellt in diesen beiden Tests erst nach 30 s statt 5 s auf.
