<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-14 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-14 · Review: am Ende
Spec: docs/features/kern-deps-14.md (Roadmap R-2665)
Heavy: linux-full — Desktop-Binary unter Linux (Schlüsselbund, Benachrichtigungen, Einzelinstanz über D-Bus); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-30 R-2665: angenommen, nur Lockfile-Update.

## Tasks

### T1 — R-2665: zbus und zvariant im Desktop-Lockfile heben  [x]
Komponente: desktop · Dateien: apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-deps-14.md
Evidenz: run.sh[quick] desktop: 3 passed, 0 failed, 15 skipped, 0 test-skips @2feaeb8a8 2026-12-30T09:53:15+01:00
Review: am Ende (Branch-Review)
Änderung: `cargo update -p zbus@5.19.1 -p zbus@6.9.0 -p zvariant@5.15.1` (5.19.2, 6.11.0 und 5.15.2 samt ihrer eigenen Abhängigkeiten); danach `cargo deny` und `cargo audit` ohne Schwachstelle und die Warnungen gleich `.cargo/audit-warnings.txt`.
Beweis: PR-CI (gh run 52633208197, Job Desktop-Backend, Schritt cargo deny): `advisories FAILED`, RUSTSEC-2026-0740 und RUSTSEC-2026-0741.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: changelog.d/kern-deps-14.md
