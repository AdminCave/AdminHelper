<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# Harness: AH_NO_SYNC im Grün von iter.sh — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-20 · Review: am Ende
Spec: docs/features/kern-harness-20.md (Roadmap R-2426)
Heavy: none — nur scripts/vm/iter.sh und sein hermetischer Test, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2426: Erfolgszeilen von iter.sh nennen den alten Stand unter AH_NO_SYNC  [x]
Komponente: scripts · Dateien: scripts/vm/iter.sh, scripts/tests/iter_flags_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- iter_flags_test) @4ee62da94 2026-12-15T16:09:10+01:00
Review: am Ende (Branch-Review)
Änderung: Unter `AH_NO_SYNC=1` tragen die drei Erfolgszeilen (Layer, Desktop-Journeys, `--cmd`) einen Zusatz, dass der zuletzt synchronisierte Stand der Box lief, nicht der Checkout. Neue Fälle in `iter_flags_test.sh`: mit `AH_NO_SYNC=1` steht der Zusatz, ohne nicht; erst rot.
Verify: bash scripts/dev/verify.sh scripts --strict -- iter_flags_test
Doku: keine (Konsolenausgabe; die Wirkung von AH_NO_SYNC bleibt wie dokumentiert)

## Entscheidungen
