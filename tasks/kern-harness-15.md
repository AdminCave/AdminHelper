<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-15 — Sammellauf: Infra-Marker und Fehlercode-Abkürzung enger — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-15 · Review: am Ende
Spec: docs/features/kern-harness-15.md (Roadmap R-1816)
Heavy: none — heavy.sh wird über seine hermetische Suite heavy_test.sh mit Shims geprüft, kein Stack-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-27 R-1816: angenommen (Harness-Pfad auf Kevins Wort); Kevin 2026-11-28: Punkt 2 auf UND_ERR_* und Netz-Codes einengen.

### T1 — R-1816: infra_marker nur außerhalb eines Schritts oder in zwei, error_code nur UND_ERR_* und Netz-Codes  [x]
Komponente: scripts · Dateien: scripts/tests/heavy.sh, scripts/tests/heavy_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @9919b75c0 2026-11-29T11:55:07+01:00
Review: am Ende (Branch-Review)
Änderung: `infra_marker` wertet die Spur einer vollen Box nur außerhalb der `### `-Blöcke von `run.sh` oder in mindestens zwei davon; `error_code` nimmt nur `UND_ERR_*`, `ERR_SOCKET_*`, `ERR_TLS_*`, `ERR_SSL_*`, `ERR_HTTP_*`, `ERR_HTTP2_*`. Tests: volle Box in zwei Schritten → UNVERIFIED; Fixture in einem Schritt → FAIL; zweimal `ERR_MODULE_NOT_FOUND` → je eine eigene Box.
Verify: bash scripts/dev/verify.sh scripts --strict -- heavy_test
Doku: keine (interne Einstufung, Report unverändert)

### T2 — Branch-Review: Doku cicd DE+EN und test-Skill nachziehen, Positivfall Netz-Code  [x]
Komponente: scripts · Dateien: docs/developer/cicd.html, docs/en/developer/cicd.html, .claude/skills/test/SKILL.md, scripts/tests/heavy_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @bf80acd21 2026-11-29T12:29:48+01:00
Review: am Ende (Branch-Review)
Änderung: Die Tabelle der Ergebnisse in `cicd.html` (DE+EN) und im test-Skill nennt als Signatur nur noch `UND_ERR_*` und die Netz-Codes `ERR_SOCKET|TLS|SSL|HTTP|HTTP2_*` und die volle Platte nur außerhalb der `###`-Blöcke oder in zwei Schritten; `heavy_test.sh` belegt den Positivfall: derselbe `ERR_TLS_*` in zwei Kandidaten → extern mit nur einer zweiten Box.
Verify: bash scripts/dev/verify.sh scripts --strict -- heavy_test
Doku: docs/developer/cicd.html DE+EN · .claude/skills/test/SKILL.md
Abhängt von: T1
