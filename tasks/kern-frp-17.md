# kern-frp-17 — Task-Ledger
Status: geplant · Branch: feature/kern-frp-17 · Review: am Ende
Spec: docs/features/kern-frp-17.md (Roadmap R-1997)
Heavy: linux-full — Server-API (FRP); Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Ausdrückliches null und freies protocol an den FRP-Routen (R-1997)  [ ]
Komponente: server · Dateien: apps/server/app/modules/frp/schemas.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/frp/config_router.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/openapi.snapshot.json, scripts/dev/oasdiff-err-ignore.txt, changelog.d/kern-frp-17.md
Änderung: In `FrpTunnelUpdate` und `FrpServerConfigUpdate` gibt ein ausdrückliches `null` für nicht-nullbare Felder (`tunnel_type`, `protocol`, `local_ip`, `name`, `server_addr`) 422, wie es `bind_port` schon tut. `protocol` wird `Literal["ssh", "rdp", "web"]` in Create und Update. `except IntegrityError` der Tunnel-Update-Route meldet nur eine Verletzung von `uq_frp_tunnel_visitor_port` als Port-Konflikt, andere Verletzungen bekommen 409 mit eigenem Text. Die oasdiff-ERR-Zeilen kommen datiert mit R-1997 in die Ausnahmedatei (Kevin 2026-12-22). Test: je Feld `null` → 422 und die Zeile bleibt unverändert, ein fremdes `protocol` → 422, dazu eine fremde IntegrityError.
Beweis: Audit 2026-12-09 FRP-04, main@970875b74 apps/server/app/modules/frp/tunnel_router.py:322-334,385-387
Dedup-Key: bug:server:tunnel_router.py:audit-2026-12-09-frp-04
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_openapi_snapshot.py
Doku: changelog.d/kern-frp-17.md (API-Doku aus OpenAPI)

## Entscheidungen
