<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-13 — FRP-Live-Test: die run_id des Plugins hält — Task-Ledger
Status: geplant · Branch: feature/kern-frp-13 · Review: am Ende
Spec: docs/features/kern-frp-13.md (Roadmap R-1811)
Heavy: none — nur ein Live-Test der Server-Suite gegen das frps-Image, den die PR-CI mit Docker fährt; kein Produktpfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-27 R-1811: angenommen.

### T1 — R-1811: Live-Fälle für die run_id des Plugins  [ ]
Komponente: server · Dateien: apps/server/tests/test_frps_policy_live.py
Änderung: Ein Host bekommt eine run_id unter dem Präfix seines Users; ein Login eines Nicht-Host-Users, der die run_id des verbundenen Hosts nennt, bekommt eine eigene und ersetzt den Host nicht. Ein kleiner Login-Client (TLS mit Agent-Zertifikat, yamux, Login v1) im Test.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_live.py
Doku: keine (Test)
