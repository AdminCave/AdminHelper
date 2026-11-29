# klein-nachlese-25 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-25 · Review: am Ende
Spec: docs/features/klein-nachlese-25.md (Roadmap R-1791)
Heavy: none — Kommentar, Docstring, ein Testfall, eine README-Zeile
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Monitoring: Kommentar, Docstring, Testfall (R-1791)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_template_sync.py, apps/monitoring/app/alert_bundle.py, apps/monitoring/tests/test_objects_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @cfb4825a1 2026-11-29T10:33:46+01:00
Review: am Ende (Branch-Review)
Beweis: reviewer arch-monitoring-neu-p1b 2026-11-25 (feature/arch-monitoring-neu-p1b@4208ad2bd)
Dedup-Key: ref:monitoring:arch-monitoring-neu-p1b:nachlese
Änderung: der Kommentar in `test_template_sync.py` sagt, die Ausnahmen des Servers gehen mit ihm; der Docstring von `_awaits_check` wird auf höchstens 100 Zeichen je Zeile umbrochen (Wortlaut bleibt); `test_objects_api.py` bekommt einen Fall, in dem eine Server-Ausnahme die engste in Kraft ist (Objekt unter einem Server, für den es keine Check-Ausnahme gibt), neben der weiteren `all`-Ausnahme.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_sync.py tests/test_objects_api.py
Doku: keine (Kommentar, Docstring, Test)

### T2 — README: routers-Liste, Changelog (R-1791)  [x]
Komponente: scripts · Dateien: README.md, changelog.d/klein-nachlese-25.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @2202f0558 2026-11-29T10:38:51+01:00
Review: am Ende (Branch-Review)
Änderung: die `routers/`-Zeile der README nennt alle Module unter `apps/monitoring/app/routers/` (admin, agent, alerts, checks, exceptions, findings, maintenance, objects, templates); Changelog-Fragment unter `### Changed`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien selbst
Task-Review: am Ende

## Entscheidungen
