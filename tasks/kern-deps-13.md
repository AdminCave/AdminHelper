<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-13 — Task-Ledger
Status: geplant · Branch: feature/kern-deps-13 · Review: am Ende
Spec: docs/features/kern-deps-13.md (Roadmap R-2642)
Heavy: linux-full — Desktop-Binary unter Linux (Schlüsselbund, Benachrichtigungen, Einzelinstanz über D-Bus); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-2642: angenommen, nur Lockfile-Update.

## Tasks

### T1 — R-2642: zbus im Desktop-Lockfile heben  [ ]
Komponente: desktop · Dateien: apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-deps-13.md
Änderung: `cargo update -p zbus@6.3.0 -p zbus@5.19.0` (5.19.1 und 6.9.0 samt ihrer eigenen Abhängigkeiten); danach `cargo audit` ohne Schwachstelle und die Warnungen gleich `.cargo/audit-warnings.txt`.
Beweis: Dependency Audit 2026-12-28 (gh run 52337135674, Job cargo audit (desktop)): `2 vulnerabilities found!`, RUSTSEC-2026-0724.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: changelog.d/kern-deps-13.md
