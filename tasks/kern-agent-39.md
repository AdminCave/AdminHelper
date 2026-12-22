<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-39 — Agent: execx mit Schranken für Lesen, Ausgabe und Enkelprozesse — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-39 · Review: am Ende
Spec: docs/features/kern-agent-39.md (Roadmap R-2150)
Heavy: linux-full — apps/agent (execx trägt alle Collector, Sonden und systemctl-Aufrufe); Windows über den CI-Job agent-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2150 — execx: Lesen endet zur Zeitgrenze, Ausgabe mit Obergrenze  [x]
Komponente: agent · Dateien: apps/agent/internal/execx/execx.go, apps/agent/internal/execx/execx_test.go, apps/agent/internal/execx/execx_unix_test.go, changelog.d/kern-agent-39.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/execx/) @113752e26 2026-12-15T15:06:27+01:00
Review: am Ende (Branch-Review)
Beweis: Projekt-Audit 2026-12-09 AGT-10 · execx.go:93-99 · Dedup-Key: ref:agent:execx.go:audit-2026-12-09-agt-10
Änderung: `runReader` schließt das Lese-Ende per `context.AfterFunc` zur Zeitgrenze; `Run`/`RunEnv`/`RunAs` lesen stdout über einen `capWriter` mit 16 MiB und melden darüber `ErrOutputLimit` (stderr bleibt im ExitError). Roter Test zuerst: ein Helfer startet einen Enkel mit geerbtem stdout und endet; `RunReader` mit kurzer Zeitgrenze kehrt binnen Zeitgrenze plus `WaitDelay` zurück.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/execx/
Doku: changelog.d/kern-agent-39.md

### T2 — R-2150 — execx unter Windows: Job-Objekt beendet den Prozessbaum  [x]
Komponente: agent · Dateien: apps/agent/internal/execx/execx.go, apps/agent/internal/execx/execx_other.go, apps/agent/internal/execx/execx_windows.go, apps/agent/internal/execx/execx_test.go, apps/agent/internal/execx/execx_tree_other.go, apps/agent/internal/execx/execx_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/execx/) @62a22be79 2026-12-15T15:08:42+01:00
Review: am Ende (Branch-Review)
Änderung: Unter Windows kommt jeder Aufruf nach `Start` in ein eigenes Job-Objekt mit Kill-on-Close; der Abbruch (`cmd.Cancel`) und das Ende des Aufrufs schließen es. SPDX-Header in `execx_windows.go`. Test: ein Helfer startet einen Enkel und hängt; nach dem Timeout lebt der Enkel nicht mehr (läuft im CI-Job agent-windows, lokal über `GOOS=windows go vet`).
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/execx/
Doku: keine (Verhalten im changelog-Eintrag aus T1)
Abhängt von: T1

### T3 — R-2150 — Windows-Test mit tragfähigen Zeitgrenzen, Doku der Fehler  [x]
Komponente: agent · Dateien: apps/agent/internal/execx/execx_windows_test.go, apps/agent/internal/execx/execx.go, changelog.d/kern-agent-39.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/execx/) @71c181044 2026-12-15T15:14:45+01:00
Review: am Ende (Branch-Review)
Änderung: Fund der Abschlussprüfung (wichtig): der Windows-Test wartet höchstens 20 s auf das Ende des Kindes und gibt dem Aufruf 3 s für zwei Starts des Test-Binaries; jetzt 10 s Zeitgrenze und 30 s Wartegrenze. Dazu die Nits: Doc-Kommentar von `ErrOutputLimit` nennt Run/RunEnv/RunAs, der changelog-Eintrag das Ende des Prozessbaums unter Windows.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/execx/
Doku: changelog.d/kern-agent-39.md

## Entscheidungen
- R-2152, R-2154, R-2021 fahren nicht mit: nächster Zug tasks/kern-agent-40.md (Gründe in der Spec, „Nicht im Zug“).
- T2: Der Windows-Test (execx_windows_test.go) laeuft nur im CI-Job agent-windows; lokal nur GOOS=windows go vet und go test -c. Ohne Job-Objekt lebte der Enkel des Helfers spawn-hang eine Minute weiter, der Test faellt dann nach 30 s Wartezeit. Run/RunEnv bekommen unter Windows dasselbe Job-Objekt (dort fehlt jede Gruppe); unter Unix bleiben sie ohne Prozessgruppe wie bisher.
