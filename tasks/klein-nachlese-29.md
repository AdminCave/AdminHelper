<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-29 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-29 · Review: am Ende
Spec: docs/features/klein-nachlese-29.md (Roadmap R-1884, R-1890)
Heavy: none — nur Doku
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1884, R-1890: Zahlwort in cicd.html und ADR-Kostensatz korrigieren  [x]
Komponente: scripts · Dateien: docs/developer/cicd.html, docs/en/developer/cicd.html, docs/adr/0001-unified-pki-and-secure-deployment.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @40ed974f9 2026-11-30T13:26:00+01:00
Review: am Ende (Branch-Review)
Task-Review: am Ende
Beweis: R-1884 reviewer kern-monitoring-57 2026-11-30, cicd.html:486 / en:475 (Liste in scripts/dev/oasdiff-err-ignore.txt: 12 Monitoring-Zeilen, 64 gesamt). R-1890 reviewer arch-intermediate-pin 2026-11-30, ADR 0001 Zeile 231. Dedup-Key R-1890: ref:docs:0001-unified-pki-and-secure-deployment.md:intermediate-anchor-two-phase
Änderung: "zehn der Monitoring-Eingaben" → "zwölf", "ten of the bounded monitoring inputs" → "twelve"; im ADR den Kosten-Punkt in zwei Fälle trennen (ohne zweite Phase Aussperrung jedes nach dem Umschalten erneuernden Geräts, mit ihr nur lange offline gewesene).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: keine (die Task ist die Doku-Korrektur)
