<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-skripte-1 — Testcode-Audit Skripte, Teil A — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-skripte-1 · Review: am Ende
Spec: docs/features/klein-tests-skripte-1.md (Roadmap R-2273, R-2274)
Heavy: none — nur Shell-Testcode unter scripts/tests, der Lauf ist hermetisch (Stubs, file://)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2273, R-2274 — Signatur- und Checksummen-Tamper getrennt; Auflösung über latest und Branch-Ref  [x]
Komponente: scripts · Dateien: scripts/tests/install_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @aea2a3928 2026-12-10T00:39:10+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TSH-02/TSH-03 · scripts/tests/install_test.sh:241, :193 · Dedup-Key: bug:scripts-tests:install_test.sh:testaudit-2026-12-09-tsh-02, bug:scripts-tests:install_test.sh:testaudit-2026-12-09-tsh-03
Änderung: Test 3 verlangt für die gebrochene Signatur allein `Signatur ungueltig`; ein neuer Fall ändert den Tarball nach dem Signieren und verlangt `Bundle-Checksumme`. Neue Fälle ohne `--ref`: Auflösung über `releases/latest` (Pin auf die Version), und ein Branch-Ref über `raw_fetch` gegen `AH_RAW_BASE=file://`. Gegenprobe je Fall an einer Kopie von `install.sh` (Signaturprüfung entfernt, Auflösung leer, `raw_fetch` entfernt) ⇒ rot; danach unverändert grün.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test
Doku: keine (nur Tests)
