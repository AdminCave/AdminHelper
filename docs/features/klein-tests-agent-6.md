<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-6 — Agent-Tests: echter Exit-Fehler, Testname, Windows-Echtläufe (R-2407, R-2409, R-2411)

## Problem
- **R-2407:** `TestReportGoldenDocker` und `TestReportGoldenZfs` (`apps/agent/internal/monitor/report_golden_test.go:108,155`)
  geben `errors.New("exit status 1")` in die Goldens; `commandFailure` kennt nur einen echten `*exec.ExitError`, ein
  anderer Fehler wird zu „<cmd> did not start“. Die Goldens `docker_unavailable.json` und `zfs_unavailable.json` schreiben
  diesen Text fest, den ein echter Exit-Fehler nie erzeugt. Dasselbe Muster steht in `report_golden_windows_test.go:20`.
- **R-2411:** `TestPushKeepsTheLoadGateAfterALostPush` (`loadgate_test.go:333`) fährt `runCycle`, nicht `Push`.
- **R-2409:** `TestCollectSystemStateOnThisHost` (`system_windows_test.go:56`) prüft eine Bedingung, die der Typ garantiert;
  `TestScmCrashQueryRuns` und `TestServiceLogQueriesRun` kehren bei leerer Ausgabe ohne Spur zurück.

## Ziel & Nicht-Ziele
Die Goldens tragen den Text eines echten Exit-Fehlers; der Testname sagt, was er fährt; die Windows-Echtläufe sagen im Log,
was sie belegt haben. Nicht Teil: R-2339 und R-2340 (`klein-tests-agent-7`), R-2406 (bereits erledigt, `abgelehnt`).

## Betroffene Komponenten & Dateien
`apps/agent/internal/monitor`: `report_golden_test.go`, `report_golden_windows_test.go`, `testdata/report/docker_unavailable.json`,
`testdata/report/zfs_unavailable.json`, `loadgate_test.go`, `system_windows_test.go`, `scmevents_windows_test.go`,
`winevents_windows_test.go`. Nur Tests und Goldens, kein Produktcode.

## Datenmodell / API / Migrationen
Keine. Die Goldens sind Testdaten, kein Wire-Vertrag.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
Der Exit-Fehler kommt aus dem vorhandenen Hilfsprozess (`runHelperDocker`, `plugins_test.go:270`), nicht aus einem neuen.
Das Golden-Format `proxmox_unavailable` bleibt: es bekommt den Text als String, keinen Fehler.

## Risiken & Rollback
Nur Tests. Die Windows-Tests laufen lokal nicht (nur `GOOS=windows go vet`); ihren Lauf belegt der CI-Job `agent-windows`.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
