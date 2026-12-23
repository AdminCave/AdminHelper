# Agent-Test: SCM-Ereignisse unabhängig von den Test-Diensten — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-42 · Review: am Ende
Spec: Roadmap R-2475 (Duplikat R-2558)
Heavy: none — nur ein Windows-Test unter apps/agent/internal/monitor; die Windows-Jobs der PR-CI fahren ihn
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — TestScmEventsNameServicesByDisplayName liest über die Ereignisse der Test-Dienste hinweg  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/scmevents_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @29bd4daf8 2026-12-23T15:57:07+01:00
Review: am Ende (Branch-Review)
Änderung: Der Test liest nur die letzten 20 Ereignisse 7036. In der CI starten, stoppen und löschen `TestInstallUpdatesAndMovesTheRunningService` (internal/service) und der Kettentest in internal/selfupdate, die als eigene Pakete parallel laufen, echte Test-Dienste. Deren Ereignisse können das Fenster füllen, und weil die Dienste danach gelöscht sind, stehen sie in keiner Dienstliste. Der Test liest deshalb ein breiteres Fenster (`/c:500`), wertet nur Ereignisse aus, deren `param1` einen gelisteten Dienst nennt, und nennt im Fehlerfall die nicht zugeordneten `param1`-Werte, damit ein weiterer Fehlschlag seine Ursache zeigt.
Beweis: main ci 2026-12-10 run 48612969356 (scmevents_windows_test.go:87); merge_group 2026-12-23 für #847, #852 und #850 (`none of 20 events 7036 names a service by its display name in param1`), keiner dieser PRs ändert apps/agent
Dedup-Key: bug:agent:scmevents_windows_test.go:TestScmEventsNameServicesByDisplayName
Semantik: docs/developer/agent.html:187 „zugeordnet wird über <code>param1</code> des Ereignisses, verglichen mit Dienst- und Anzeigename ohne Groß-/Kleinschreibung“
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur der Test; das dokumentierte Verhalten bleibt)

## Entscheidungen
- T1: Die Ursache ist aus dem Code erschlossen (Test-Dienste aus internal/service und internal/selfupdate laufen parallel und werden gelöscht), auf Windows nicht gegengeprüft: die Dev-Box hat kein Windows, der Pool keine Windows-Vorlage. Lokal laufen `GOOS=windows go vet` und `go test -c`, auf der Plattform die Windows-Jobs der PR-CI. Schlägt der Test noch einmal fehl, nennt seine Meldung die nicht zugeordneten param1-Werte.
