<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Desktop-Crate mit Advisory nachziehen (kern-deps-11)

Roadmap: R-1944. Kevin 2026-12-08: angenommen.

## Problem

Der Dependency Audit vom 2026-12-07 ist rot: `cargo audit` meldet im Desktop-`Cargo.lock` für `serde_json` 1.0.154
die Advisories RUSTSEC-2026-0649 und RUSTSEC-2026-0650, lokal am 2026-12-08 dazu RUSTSEC-2026-0659 (behoben ab
1.0.157). `Cargo.toml` verlangt `serde_json = "1"`, 1.0.157 liegt im semver-Rahmen.

## Ziel und Nicht-Ziele

Ziel: `cargo update -p serde_json`, `cargo audit` ohne Vulnerability. Nicht-Ziel: weitere Crates, die erlaubten
Warnungen (`.cargo/audit.toml`), `Cargo.toml`.

## Betroffene Dateien

`apps/desktop/src-tauri/Cargo.lock`, `changelog.d/kern-deps-11.md`.

## Risiken und Rollback

Patch-Version einer direkten Crate; Build, Clippy und Tests des Desktop-Backends prüfen sie, der Sammellauf die
Desktop-Journeys. Rollback: Revert des Commits.

## Doku-Impact

Nur der CHANGELOG-Eintrag (`### Security`).
