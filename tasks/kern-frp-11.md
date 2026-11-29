# FRP: frps prueft auch jede neue Benutzerverbindung gegen die Policy — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-11 · Review: pro Task
Spec: docs/features/kern-frp-11.md (Roadmap R-1317)
Heavy: scenario --tunnel — FRP-Tunnel-Datenpfad ueber Hosts (jede Benutzerverbindung laeuft ueber das Plugin); ask-first
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-27 (Notiz R-1317): angenommen, frps schliesst aktiv (empfohlene Variante).
- Kevin 2026-11-27: Heavy scenario --tunnel vor dem Merge: ja.
- Schluessel-Pruefung je Verbindung ueber eine Marke in den Login-Metas statt eines Zustands im Plugin: ein Neustart
  des Plugins verliert nichts, frps behaelt die Metas je Control.

### T1 — Plugin: Op NewUserConn und Schluessel-Marke beim Login  [x]
Komponente: agent · Dateien: apps/agent/internal/frpspolicy/handler.go, apps/agent/internal/frpspolicy/policy.go, apps/agent/internal/frpspolicy/handler_test.go, apps/agent/internal/frpspolicy/policy_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @5b0a2d3c8 2026-11-27T10:22:26+01:00
Review: approve (.ah-out/review/kern-frp-11/T1.verdict.json)
Änderung: Der Handler nimmt die Op `NewUserConn` an. `Policy.DecideUserConn` laesst eine Verbindung nur zu, wenn der
Benutzer ein Host ist, der Tunnel (Name ohne Benutzer-Praefix) mit demselben Typ bei ihm steht und `ahKeyTag` in den
Metas zur Marke seines aktuellen `keyHash` passt; die Antwort ist `unchange`. Ein zugelassener Host-Login bekommt die
Marke in seine Metas. Ohne Policy: Ablehnung. Tests: Zulassen, geloeschter Tunnel, anderer Typ, entfernter Host,
gewechselter Schluessel, fehlende Marke, Nicht-Host, keine Policy, Log ohne Geheimnisse.
Verify: bash scripts/dev/verify.sh agent --strict -- -run 'TestDecide|TestHandler|TestKeyTag'
Doku: → T3

### T2 — Supervisor: Plugin auch fuer NewUserConn, Live-Test  [x]
Komponente: server · Dateien: apps/frps/frps-supervisor.sh, apps/server/tests/test_frps_supervisor.py, apps/server/tests/test_frps_supervisor_policy.py, apps/server/tests/test_frps_policy_live.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @97cd07d95 2026-11-27T11:03:55+01:00
Review: approve (.ah-out/review/kern-frp-11/T2.verdict.json)
Änderung: `plugin_block` nennt `ops = ["Login", "NewProxy", "NewUserConn"]`. Die Supervisor-Tests ziehen den Block
nach. Der Live-Test: Host mit Tunnel angemeldet, Verbindung geht; der Tunnel verschwindet aus der Policy, die
naechste Verbindung scheitert, waehrend der Proxy registriert bleibt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor_policy.py tests/test_frps_supervisor.py tests/test_frps_policy_live.py
Doku: → T3
Abhängt von: T1

### T3 — Doku: Pruefung je Verbindung, CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, docs/developer/server.html, docs/en/developer/server.html, changelog.d/kern-frp-11.md, apps/agent/cmd/frps-policy/main.go
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @37b07dd37 2026-11-27T11:08:45+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Betrieb DE+EN: das Plugin prueft auch jede neue Verbindung, ein Ausfall des Plugins sperrt neue
Verbindungen. Entwickler-Doku DE+EN: die drei Ops und die Marke in den Login-Metas. CHANGELOG-Fragment neutral.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html, docs/developer/server.html, docs/en/developer/server.html, changelog.d/kern-frp-11.md
Task-Review: am Ende
Abhängt von: T2
