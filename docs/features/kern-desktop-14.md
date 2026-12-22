# kern-desktop-14 — Clippy für den Windows-Code des Desktops

Roadmap: R-2230. Zug kern-desktop-14; R-2046 und R-2163 fahren nicht mit (offene Fragen an Kevin, nächster Zug).

## Problem
`rust-windows` fährt nur `cargo test`; Clippy läuft nur unter Linux und sieht den `cfg(windows)`-Code nicht. ci-32 (#832)
schaltete `cargo clippy --locked --all-targets -- -D warnings` für Windows ein, die PR-CI fand 16 Warnungen; der Schritt
wurde zurückgenommen.

## Ziel & Nicht-Ziele
Ziel: der Desktop-Backend-Code ist unter Windows Clippy-sauber, danach prüft `rust-windows` mit Clippy. Nicht-Ziel:
Verhalten ändern; macOS-CI (R-2230 nennt sie, Empfehlung an Kevin: nein).

## Betroffene Komponenten & Dateien
`apps/desktop/src-tauri/`: `Cargo.toml` (`keyring-core` unter Windows unbenutzt), `src/connection/rdp.rs`,
`src/connection/rdp_logic.rs`, `src/models.rs`, `src/validation.rs`, `src/password.rs`, `src/ansible.rs`,
`src/storage.rs`; `.github/workflows/ci.yml`; `docs/developer/cicd.html` (DE+EN), `changelog.d/kern-desktop-14.md`.

## Trade-offs
Unbenutzte Elemente werden per `cfg` enger gefasst (`#[cfg(any(unix, test))]`), wie im umgebenden Code; ein pauschales
`allow` für Windows wäre kürzer, verdeckte aber künftige tote Pfade. Lokal fehlt das Windows-Target: Beweis ist der Job
`rust-windows` der PR-CI (Heavy: windows = CI-Job).

## Risiken & Rollback
`cfg`-Fehler brechen nur den Windows-Build; die PR-CI fängt das. Rollback: Revert.

## Doku-Impact
CI/CD-Seite DE+EN nennt Clippy unter Windows; Changelog-Fragment.

## Offene Fragen
keine
