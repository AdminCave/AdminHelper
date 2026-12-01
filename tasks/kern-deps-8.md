<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-8 — Task-Ledger
Status: erledigt · Branch: feature/kern-deps-8 · Review: am Ende
Spec: docs/features/kern-deps-8.md (Roadmap R-1905)
Heavy: linux-full — Desktop-Binary (Cargo.lock); kein Stack-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-01 R-1905: angenommen, gleich bauen; R-1911 (roter Audit-Lauf) schließt mit dem Fix.

## Tasks

### T1 — R-1905: curve25519-dalek über die Advisory-Grenze heben  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-deps-8.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @8e1551565 2026-12-01T08:06:22+01:00
Review: am Ende (Branch-Review)
Änderung: `cargo update -p curve25519-dalek` (5.0.0 → 5.1.0), keine Änderung an `Cargo.toml`; `cargo audit` meldet
keine Vulnerability mehr. Fragment `changelog.d/kern-deps-8.md` unter `### Security`.
Beweis: Dependency Audit 2026-11-30 (gh run 46491007011, Job cargo audit (desktop)): RUSTSEC-2026-0620 in
`curve25519-dalek` 5.0.0; lokal `cargo audit` in `apps/desktop/src-tauri` auf d14cddd33 dreimal rot (rc 1,
„1 vulnerability found“).
HEAD: d14cddd33
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-deps-8.md
