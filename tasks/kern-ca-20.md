<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-20 — Dateimodus der Rotation, gemischte Testreihenfolge — Task-Ledger
Status: erledigt · Branch: feature/kern-ca-20 · Review: am Ende
Spec: docs/features/kern-ca-20.md (Roadmap R-2447, R-2448)
Heavy: linux-full — apps/ca-issuer
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Die Rotation setzt den Dateimodus unabhängig vom umask (R-2447)  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/rotation.py, apps/ca-issuer/tests/test_root_rollover.py, changelog.d/kern-ca-20.md
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_root_rollover.py tests/test_rotation.py) @36ef2c292 2026-12-25T16:13:45+01:00
Review: am Ende (Branch-Review)
Änderung: `_replace` ruft `os.fchmod` vor dem Schreiben. Der Test fährt den Root-Wechsel unter umask 077; die Fixture, die 022 pinnt, entfällt.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_root_rollover.py tests/test_rotation.py
Doku: changelog.d/kern-ca-20.md

### T2 — pytest-randomly als Dev-Abhängigkeit des CA-Issuers (R-2448)  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/requirements-dev.txt
Evidenz: run.sh[quick] ca-issuer: 4 passed, 0 failed, 14 skipped, 0 test-skips @d3de16576 2026-12-25T16:18:54+01:00
Review: am Ende (Branch-Review)
Änderung: `pytest-randomly>=5.0.0`. Die Suite läuft mehrmals in verschiedener Reihenfolge grün.
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: keine (Dev-Abhängigkeit)
Abhängt von: T1

## Entscheidungen
- Kevin 2026-12-25: beide Zeilen angenommen, die Dev-Abhängigkeit `pytest-randomly` ist erlaubt.
