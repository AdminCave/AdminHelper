<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-6 — Testcode-Audit Monitoring, Teil F — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-6 · Review: am Ende
Spec: docs/features/klein-tests-monitoring-6.md (Roadmap R-2301)
Heavy: none — nur pytest-Testcode unter apps/monitoring/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2301 — Zwei Katalog-Negativtests scheitern an der benannten Eigenschaft  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_catalog.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @74090b388 2026-12-10T03:31:12+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TMB-05 · test_catalog.py:175-182, 250-252 · Dedup-Key: ref:monitoring:test_catalog.py:testaudit-2026-12-09-tmb-05
Änderung: Beide Tests bauen den Check ohne Regeln und das Modul ohne Karte und prüfen die Fehlermeldung des Feldes (`checks.0.query`, `invalid field name`) statt nur `.modules == {}`. Gegenprobe: erlaubt das Produkt die Abfrage als `query` oder ein Feld wie `x;rm`, werden die Tests rot (die alten blieben grün, weil die Regeln das Modul ohnehin ausschlossen).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_catalog.py
Doku: keine (nur Tests)

## Entscheidungen
