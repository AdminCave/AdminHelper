<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-6 — Agent-Tests: echter Exit-Fehler, Testname, Windows-Echtläufe (R-2407, R-2409, R-2411) — Task-Ledger
Status: bereit · Branch: feature/klein-tests-agent-6 · Review: am Ende
Spec: docs/features/klein-tests-agent-6.md (Roadmap R-2407, R-2409, R-2411)
Heavy: none — nur Agent-Tests und Goldens ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent-Tests: Goldens mit echtem Exit-Fehler, Testname nennt runCycle (R-2407, R-2411)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/report_golden_test.go, apps/agent/internal/monitor/report_golden_windows_test.go, apps/agent/internal/monitor/testdata/report/docker_unavailable.json, apps/agent/internal/monitor/testdata/report/zfs_unavailable.json, apps/agent/internal/monitor/loadgate_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @e7b94d116 2026-12-23T17:42:19+01:00
Review: am Ende (Branch-Review)
Änderung: `docker_unavailable` und `zfs_unavailable` nehmen den Fehler von `runHelperDocker(t, "fail", time.Minute)` (ein echter `*exec.ExitError`) statt `errors.New("exit status 1")`; die Goldens bekommen per `-update` den Text „exit status 3“ statt „did not start“; dasselbe Muster im Windows-Golden. `TestPushKeepsTheLoadGateAfterALostPush` heißt `TestRunCycleKeepsTheLoadGateAfterALostPush`, der Kommentar „the name stays“ entfällt.
Beweis: Testcode-Audit 2026-12-09 TGB-15, TGB-19 (R-2407, R-2411) · apps/agent/internal/monitor/report_golden_test.go:108, loadgate_test.go:332 · Dedup-Key: ref:agent:report_golden_test.go:testaudit-2026-12-09-tgb-15
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Tests)

### T2 — Agent-Tests Windows: Echtläufe sagen, was sie belegen (R-2409)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/system_windows_test.go, apps/agent/internal/monitor/scmevents_windows_test.go, apps/agent/internal/monitor/winevents_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @d32041b21 2026-12-23T17:45:11+01:00
Review: am Ende (Branch-Review)
Änderung: `TestCollectSystemStateOnThisHost` ruft `w32tmStatus` selbst auf, loggt die Roh-Ausgabe und verlangt bei Erfolg einen Block mit `time_synchronized` statt der Typ-Bedingung. Die beiden `wevtutil`-Tests loggen bei leerer Ausgabe, dass nur die Abfrage belegt ist (`t.Logf`), und im Kommentar steht, was sie belegen. Nur Windows: lokal `GOOS=windows go vet`, der Lauf ist der CI-Job `agent-windows`.
Beweis: Testcode-Audit 2026-12-09 TGB-17 (R-2409) · apps/agent/internal/monitor/system_windows_test.go:56-65 · Dedup-Key: ref:agent:system_windows_test.go:testaudit-2026-12-09-tgb-17
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Tests)
