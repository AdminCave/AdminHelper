<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-14 — Server-Test ohne fremde Warnungen (R-2535) — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-14 · Review: am Ende
Spec: docs/features/klein-tests-server-14.md (Roadmap R-2535)
Heavy: none — nur ein Server-Test
DoD je Task: CLAUDE.md (Tests gruen, Lint sauber).
Task-Status: [ ] offen · [x] fertig · [~] uebersprungen (Grund) · [?] braucht Entscheidung

### T1 — Warnungen nur von adminhelper.config pruefen (R-2535)  [x]
Komponente: server · Dateien: apps/server/tests/test_secret_key_file.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_secret_key_file.py) @be55e1dda 2026-12-25T15:39:37+01:00
Review: am Ende (Branch-Review)
Änderung: die Abfragen `r.levelname == "WARNING"` filtern auf `r.name == "adminhelper.config"`. Erst der rote Test: der Test schreibt selbst eine Warnung eines fremden Loggers, die er nicht mitzaehlen darf.
Beweis: main-CI 50338148195 (cbcb69f55, Shard 1/4, py3.14) · Dedup-Key: bug:server:test_secret_key_file.py:test_a_private_key_file_is_used_without_a_warning
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_secret_key_file.py
Doku: keine (nur Test)

### T2 — Traceback nur an der eigenen Warnung pruefen, Dauerlauf (R-2535)  [x]
Komponente: server · Dateien: apps/server/tests/test_secret_key_file.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_secret_key_file.py) @090202755 2026-12-25T16:13:09+01:00
Review: am Ende (Branch-Review)
Änderung: `exc_info` nur an `warnings[0]` statt an allen Records (derselbe fremde Logger); der Dauerlauf 50/50 aus testing.md („Wackler“) steht im Commit-Body.
Beweis: Branch-Review klein-tests-server-14 · apps/server/tests/test_secret_key_file.py:149
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_secret_key_file.py
Doku: keine (nur Test)

## Entscheidungen
- 2026-12-25 (Session): R-2526 faehrt nicht mit (`tests/test_frp_policy.py` aendert der offene Branch feature/kern-frp-18); naechster Zug klein-tests-server-15.
