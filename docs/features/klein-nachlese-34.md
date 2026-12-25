<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-34 — Nachlese ci-33: zwei Agent-Kommentare (R-2560, R-2565)

## Problem
- **R-2565 / R-2560:** Der Kommentar vor `TestRunTimedTakesErrWaitDelayAsSuccess`
  (`apps/agent/internal/monitor/updates_linux_test.go:428`) nennt `commandWaitDelay`; die Konstante heißt seit ci-33
  `execx.WaitDelay`.
- **R-2560:** Die Zeile `//lint:file-ignore SA4023` in `apps/agent/internal/execx/execx.go:10` begründet die Ausnahme
  mit Windows, gilt aber als `file-ignore` für die ganze Datei in jedem GOOS; sie verdeckt auch auf Unix einen echten
  SA4023-Fund.

## Ziel & Nicht-Ziele
Beide Kommentare sagen, was gilt. Kein Code, kein Verhalten, kein Test ändert sich. Nicht Teil: die fünf übrigen
Zeilen des alten Zugs (`klein-nachlese-35`).

## Betroffene Komponenten & Dateien
`apps/agent`: `internal/monitor/updates_linux_test.go`, `internal/execx/execx.go` (nur Kommentare).

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Keine. Die Wirkung von `lint:file-ignore` ist die von staticcheck: eine Datei-Ausnahme gilt unabhängig vom GOOS.

## Trade-offs & Alternativen
Die Ausnahme auf Windows-Dateien zu beschränken würde Code umbauen (`asUser` je GOOS); für zwei Kommentare nicht
verhältnismäßig. Empfehlung: nur den Kommentar korrigieren.

## Risiken & Rollback
Keine; nur Kommentare.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
