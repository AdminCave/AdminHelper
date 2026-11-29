# kern-gateway-3 — Enrollment-Plane enger fassen — Task-Ledger
Status: erledigt · Branch: feature/kern-gateway-3 · Review: pro Task
Spec: docs/features/kern-gateway-3.md (Roadmap R-1831)
Heavy: linux-full — apps/gateway/nginx.conf (Gateway-Pfad); der Container-Test läuft in der PR-CI
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Gateway: :8444 leitet nur die wörtlichen Bootstrap-Pfade weiter (R-1831)  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, changelog.d/kern-gateway-3.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e491e9ee7 2026-11-29T21:19:38+01:00
Review: approve (.ah-out/review/kern-gateway-3/T1.verdict.json)
Änderung: In den drei weiterleitenden Locations von `:8444` gibt ein `if ($request_uri !~ …) { return 404; }` mit der wörtlichen Form (`[A-Za-z0-9_-]`, optionale Query) 404 zurück. Test: erst rot, abweichende Schreibweisen bekommen 404, die bisherigen Pfade weiter 502 (weitergeleitet).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: changelog.d/kern-gateway-3.md (neutral); Seiten keine (betrieb.html nennt die 404 schon)

## Entscheidungen
