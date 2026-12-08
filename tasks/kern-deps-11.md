<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-11 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-11 · Review: am Ende
Spec: docs/features/kern-deps-11.md (Roadmap R-1944)
Heavy: linux-full — Desktop-Binary (Cargo.lock); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-08 R-1944: angenommen, gleich bauen; R-1941 (roter Audit-Lauf) schließt mit dem Fix.

## Tasks

### T1 — R-1944: serde_json über die Advisory-Grenze heben  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-deps-11.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @9a62e478b 2026-12-08T12:51:40+01:00
Review: am Ende (Branch-Review)
Änderung: `cargo update -p serde_json` (1.0.154 → 1.0.157), keine Änderung an `Cargo.toml`; `cargo audit` meldet
keine Vulnerability mehr. Fragment `changelog.d/kern-deps-11.md` unter `### Security`.
Beweis: Dependency Audit 2026-12-07 (gh run 47899032701, Job cargo audit (desktop)): RUSTSEC-2026-0649 und
RUSTSEC-2026-0650 in `serde_json` 1.0.154; lokal `cargo audit` in `apps/desktop/src-tauri` auf 07e6427ab rot (rc 1,
„3 vulnerabilities found“, dazu RUSTSEC-2026-0659).
HEAD: 07e6427ab
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-deps-11.md
