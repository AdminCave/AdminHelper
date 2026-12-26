# Nachlese 46 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-46 · Review: am Ende
Spec: docs/features/klein-nachlese-46.md (Roadmap R-2639)
Heavy: none — nur Doku
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — `scope_value` eines Clusters in der Doku (R-2639)  [x]
Komponente: scripts · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @91bf5bc1a 2026-12-26T14:37:18+01:00
Review: am Ende (Branch-Review)
Änderung: `scope_value` ist bei `cluster` der Wert des Objekt-Attributs `cluster` (über 200 Zeichen gekürzt).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die vier Seiten
Task-Review: am Ende
