<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-13 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-13 · Review: am Ende
Spec: docs/features/kern-deps-13.md (Roadmap R-2642)
Heavy: linux-full — Desktop-Binary unter Linux (Schlüsselbund, Benachrichtigungen, Einzelinstanz über D-Bus); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-2642: angenommen, nur Lockfile-Update.
- 2026-12-29: `field-offset` 0.3.6 (gtk 0.18) fährt mit: zurückgezogen, `cargo deny` der PR-CI und die Warnliste des Audits sind sonst rot. Quelltext 0.3.6 gegen 0.3.8 verglichen: Varianz von `FieldOffset` korrigiert, Build-Skript entfernt.

## Tasks

### T1 — R-2642: zbus im Desktop-Lockfile heben  [x]
Komponente: desktop · Dateien: apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-deps-13.md
Evidenz: run.sh[quick] desktop: 3 passed, 0 failed, 15 skipped, 0 test-skips @2f59675f2 2026-12-29T11:34:51+01:00
Review: am Ende (Branch-Review)
Änderung: `cargo update -p zbus@6.3.0 -p zbus@5.19.0` (5.19.1 und 6.9.0 samt ihrer eigenen Abhängigkeiten) und `cargo update -p field-offset` (0.3.8); danach `cargo audit` ohne Schwachstelle und die Warnungen gleich `.cargo/audit-warnings.txt`.
Beweis: Dependency Audit 2026-12-28 (gh run 52337135674, Job cargo audit (desktop)): `2 vulnerabilities found!`, RUSTSEC-2026-0724.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: changelog.d/kern-deps-13.md
