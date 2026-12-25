# Agent-Tests ohne Last-Wackler — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-agent-8 · Review: am Ende
Spec: docs/features/klein-tests-agent-8.md (Roadmap R-2574, R-2576)
Heavy: linux-full — Code unter apps/agent (`wpDBTimeout` const zu var), Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Kein echtes Docker und keine knappe Frist in zwei Probe-Tests (R-2574)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/sensor_net_test.go, apps/agent/internal/probe/app_wordpress_cron_test.go, apps/agent/internal/probe/app_wordpress_cron.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @c45df2171 2026-12-25T17:52:25+01:00
Review: am Ende (Branch-Review)
Änderung: Die zwei `rawServer`-Tests ohne `stubHost` bekommen ihn. `wpDBTimeout` wird eine Variable; `TestReadWPCronStopsAServerThatSendsMoreThanItReads` hebt sie und seine Frist auf 60 s. Dauerlauf 50/50 beider Flaky-Tests im Commit-Body.
Beweis: klein 2026-12-25, verify agent rot bei Last 36, grün bei 6; Gegenprobe mit einem langsamen `docker` im PATH
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T2 — Auf angenommene Verbindungen nur mit Frist warten (R-2576)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/guard_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @c01b93b4e 2026-12-25T17:54:57+01:00
Review: am Ende (Branch-Review)
Änderung: Ein Helfer wartet höchstens 30 s auf die Verbindung aus `takenBy` und lässt den Test sonst scheitern; er ersetzt die drei nackten `<-accepted`.
Beweis: reviewer+security branch klein-tests-agent-7 2026-12-25 · apps/agent/internal/probe/guard_test.go:1428, :1450, :1491
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T3 — Auf Windows und FreeBSD eine verworfene Verbindung hinnehmen (R-2576)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/guard_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @4ec8ee35c 2026-12-25T18:08:35+01:00
Review: am Ende (Branch-Review)
Änderung: Der Helfer aus T2 schließt die angenommene Verbindung selbst; bleibt der Accept auf Windows oder FreeBSD aus, ist das kein Fehler (R-1625, R-2525).
Beweis: reviewer branch klein-tests-agent-8 2026-12-25 · apps/agent/internal/probe/guard_test.go:1318
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

## Entscheidungen
