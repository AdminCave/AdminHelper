<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-34 — Nachlese ci-33: zwei Agent-Kommentare (R-2560, R-2565) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-34 · Review: am Ende
Spec: docs/features/klein-nachlese-34.md (Roadmap R-2560, R-2565)
Heavy: none — zwei Kommentare im Agent ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent: Kommentare nennen execx.WaitDelay und den Geltungsbereich des file-ignore (R-2560, R-2565)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/updates_linux_test.go, apps/agent/internal/execx/execx.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @9c90181df 2026-12-23T17:08:52+01:00
Review: am Ende (Branch-Review)
Änderung: Der Kommentar vor `TestRunTimedTakesErrWaitDelayAsSuccess` sagt `execx.WaitDelay` statt `commandWaitDelay`. Die `//lint:file-ignore SA4023`-Zeile in `execx.go` sagt, dass sie für die ganze Datei in jedem GOOS gilt (auch ein echter Fund auf Unix bleibt verdeckt) und warum sie nötig ist (unter Windows liefert `asUser` nie `nil`). Nur Kommentare.
Beweis: reviewer ci-33 T1 + branch (R-2560, R-2565) · apps/agent/internal/monitor/updates_linux_test.go:428, apps/agent/internal/execx/execx.go:10 · Dedup-Key: ref:agent:execx.go:ci33-t1-comments
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Kommentare)
