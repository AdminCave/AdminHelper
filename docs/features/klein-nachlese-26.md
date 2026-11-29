# klein-nachlese-26 — Nachlese kern-agent-29, kern-frp-13, kern-server-18 (R-1862, R-1864, R-1865)

## Problem
Drei Pruefer-Hinweise (Stellen am Stand von origin/main frisch geprueft):
- R-1862, `apps/agent/internal/securefs/replace_windows.go:18`: der Kommentar zu `replaceWait` sagt, Tests kuerzten ihn; in `securefs` tut das keiner (nur `credentials` hat eine eigene Variable).
- R-1864, `apps/server/tests/test_frps_policy_live.py:643` und Modul-Docstring (Zeile 5): der Test fuer ein Login mit fremder `run_id` prueft nur ein 5-s-Fenster auf ein neues Login des Hosts; frps' Log zeigt den Austausch deterministisch ("replaced by client").
- R-1865, `apps/server/app/modules/audit/service.py:11`: eine Docstring-Zeile ist 125 Zeichen lang, der Rest bricht bei etwa 80.

## Ziel & Nicht-Ziele
Nur diese drei Stellen. Kein Laufzeitverhalten aendert sich; neu ist eine Assertion im Live-Test.

## Betroffene Dateien
`apps/agent/internal/securefs/replace_windows.go`, `apps/server/tests/test_frps_policy_live.py`, `apps/server/app/modules/audit/service.py`, `changelog.d/klein-nachlese-26.md`.

## Doku-Impact
Keine ausser dem Changelog-Fragment.

## Risiken & Rollback
Kommentar, Docstring, Testassertion. Revert je Task. Der Live-Test braucht Docker und die frps-/frpc-Images; ohne sie skippt er (rot unter --strict).

## Offene Fragen
Keine.
