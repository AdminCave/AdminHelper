<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Desktop-Crate mit Advisory nachziehen (kern-deps-8)

Roadmap: R-1905. Kevin 2026-12-01: angenommen.

## Problem

Der Dependency Audit vom 2026-11-30 ist rot: `cargo audit` meldet im Desktop-`Cargo.lock` eine Advisory für
`curve25519-dalek` 5.0.0 (behoben ab 5.1.0). Die Crate ist transitiv (`ed25519-dalek` ← `picky` ← IronRDP und
`sspi`) und 5.1.0 liegt im semver-Rahmen.

## Ziel und Nicht-Ziele

Ziel: `cargo update -p curve25519-dalek`, `cargo audit` ohne Vulnerability. Nicht-Ziel: weitere Crates, die erlaubten
Warnungen (`.cargo/audit.toml`), `Cargo.toml`.

## Betroffene Dateien

`apps/desktop/src-tauri/Cargo.lock`, `changelog.d/kern-deps-8.md`.

## Risiken und Rollback

Minor-Version einer transitiven Crate; Build, Clippy und Tests des Desktop-Backends prüfen sie, der Sammellauf die
Desktop-Journeys. Rollback: Revert des Commits.

## Doku-Impact

Nur der CHANGELOG-Eintrag (`### Security`).
