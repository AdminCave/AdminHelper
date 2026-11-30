# kern-frp-14 — frps-policy: abgelehnte Benutzerverbindungen gedrosselt loggen — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-14 · Review: am Ende
Spec: docs/features/kern-frp-14.md (Roadmap R-1861)
Heavy: linux-full — apps/agent (frps-policy im Stack)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Drossel für abgelehnte Benutzerverbindungen im Log (R-1861)  [x]
Komponente: agent · Dateien: apps/agent/internal/frpspolicy/handler.go, apps/agent/internal/frpspolicy/handler_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @2fabb02fa 2026-11-30T01:51:08+01:00
Review: am Ende (Branch-Review)
Änderung: Je (Benutzer, Proxy, Grund) höchstens eine `WARN`-Zeile `user connection refused` pro Minute; die nächste nennt die unterdrückten im Feld `suppressed`. Map begrenzt (4096), abgelaufene Einträge fallen beim Schreiben weg, Uhr als Feld. Test: Drossel, `suppressed`, getrennte Schlüssel, Obergrenze.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/frpspolicy/
Doku: → T2

### T2 — Doku: gedrosselte Ablehnungen im frps-Log, Changelog (R-1861)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-frp-14.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @e974113c5 2026-11-30T02:09:40+01:00
Review: am Ende (Branch-Review)
Änderung: Im Log-Absatz zu frps ein Satz zu `user connection refused` (einmal je Minute und Schlüssel, `suppressed`). Vorher origin/main hineinmergen, sobald ops-19 (#726) gemergt ist (dieselben Seiten, anderer Absatz).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

### T3 — Test: die WARN-Zeile nach dem Fenster nennt suppressed, jede Verbindung bleibt abgelehnt (R-1861, aus der Branch-Prüfung)  [x]
Komponente: agent · Dateien: apps/agent/internal/frpspolicy/handler.go, apps/agent/internal/frpspolicy/handler_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @8e6ff59ee 2026-11-30T02:15:36+01:00
Review: am Ende (Branch-Review)
Änderung: `NewHandler` reicht `time.Now` an ein internes `newHandler(…, now)`; der Handler-Test stellt die Uhr nach dem Fenster vor und prüft `suppressed=2` in der zweiten Zeile sowie `reject` je Aufruf.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/frpspolicy/
Doku: keine (Test, keine Verhaltensänderung)
Abhängt von: T1

## Entscheidungen
