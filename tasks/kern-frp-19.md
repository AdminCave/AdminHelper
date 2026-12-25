<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-frp-19 — Go-Stufe des frps-Images, erster Hostname eines Tunnels — Task-Ledger
Status: geplant · Branch: feature/kern-frp-19 · Review: am Ende
Spec: docs/features/kern-frp-19.md (Roadmap R-2573, R-2587)
Heavy: linux-full — frps-Image im Stack
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — frps-Image: Go-Stufe auf 1.27.5 (R-2573)  [ ]
Komponente: server · Dateien: apps/frps/Dockerfile, changelog.d/kern-frp-19.md
Änderung: `golang:1.27.4-alpine@…` → `golang:1.27.5-alpine@…`, Digest des Index von Docker Hub.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_image.py
Doku: changelog.d/kern-frp-19.md

### T2 — Automatische Verbindung nimmt den ersten nicht leeren Hostnamen (R-2587)  [ ]
Komponente: server · Dateien: apps/server/app/modules/frp/_helpers.py, apps/server/tests/test_frp_auto_connection.py, changelog.d/kern-frp-19.md
Änderung: `_first_domain` überspringt leere Einträge.
Beweis: `apps/server/app/modules/frp/_helpers.py:49` nimmt `split(",")[0]`; `config_generator.py:541` filtert leere Einträge.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_auto_connection.py
Doku: changelog.d/kern-frp-19.md

## Entscheidungen
- Kevin 2026-12-25: beide Zeilen angenommen.
- Der Branch baut auf dem fertig geprüften Branch von PR #868 auf (`_helpers.py`); der PR dieses Zugs öffnet erst nach dessen Merge.
