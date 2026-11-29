# klein-nachlese-28 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-28 · Review: am Ende
Spec: docs/features/klein-nachlese-28.md (Roadmap R-1844)
Heavy: none — Testhelfer und Kommentar
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server: curl-Aufrufe an Verkettungen trennen, config.py-Kommentar umbrechen (R-1844)  [x]
Komponente: server · Dateien: apps/server/tests/test_ci_workflow.py, apps/server/app/core/config.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @954b862fa 2026-11-29T21:29:45+01:00
Review: am Ende (Branch-Review)
Beweis: reviewer klein-doku-12 2026-11-27 (apps/server/tests/test_ci_workflow.py:955, apps/server/app/core/config.py:164)
Dedup-Key: ref:server:test_ci_workflow.py:curl-chain
Änderung: `_curl_calls` teilt jede Zeile an `&&`, `||`, `;` und `|` und liefert je curl-Segment einen Aufruf; der Selbsttest prueft `curl -fsSL --retry 5 ... && curl u` als einen Treffer ohne Flags. Der Kommentar in `config.py` bricht bei etwa 100 Zeichen um.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py tests/test_config_env.py
Doku: keine (Test, Kommentar)

### T2 — Changelog  [x]
Komponente: scripts · Dateien: changelog.d/klein-nachlese-28.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @9d6b80d0e 2026-11-29T21:32:01+01:00
Review: am Ende (Branch-Review)
Änderung: Fragment unter `### Changed`: interne Nachlese (ein Testhelfer, ein Kommentar).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Datei selbst
Task-Review: am Ende

## Entscheidungen
