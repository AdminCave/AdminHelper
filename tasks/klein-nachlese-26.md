# klein-nachlese-26 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-26 · Review: am Ende
Spec: docs/features/klein-nachlese-26.md (Roadmap R-1862, R-1864, R-1865)
Heavy: none — Kommentar, Docstring, eine Testassertion
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent: replaceWait-Kommentar (R-1862)  [x]
Komponente: agent · Dateien: apps/agent/internal/securefs/replace_windows.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @12f8cfedd 2026-11-29T18:36:31+01:00
Review: am Ende (Branch-Review)
Beweis: reviewer kern-agent-29 2026-11-29 (feature/kern-agent-29@d089e9e6d)
Dedup-Key: ref:agent:securefs/replace_windows.go:replaceWait
Änderung: der Kommentar zu `replaceWait` nennt keine Tests mehr, die ihn kuerzen; er sagt nur, wie lange `replace` es versucht.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Kommentar)

### T2 — Server: Live-Test run_id, Docstring umbrechen (R-1864, R-1865)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_policy_live.py, apps/server/app/modules/audit/service.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @100aa5e1a 2026-11-29T18:39:15+01:00
Review: am Ende (Branch-Review)
Beweis: reviewer kern-frp-13 und kern-server-18 2026-11-29 (nit)
Änderung: der Test prueft zusaetzlich, dass frps' Log (`frps.logs()`) kein "replaced by client" nach dem Probe-Login traegt, und der Modul-Docstring nennt den Fall; die 125-Zeichen-Zeile in `audit/service.py` wird auf etwa 80 umbrochen (Wortlaut bleibt).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_live.py tests/test_audit.py
Doku: keine (Test, Docstring)

### T3 — Changelog  [x]
Komponente: scripts · Dateien: changelog.d/klein-nachlese-26.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @1c1795b1d 2026-11-29T18:43:39+01:00
Review: am Ende (Branch-Review)
Änderung: Fragment unter `### Changed`: interne Nachlese (ein Kommentar, ein Docstring, eine Test-Assertion).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Datei selbst
Task-Review: am Ende

## Entscheidungen
