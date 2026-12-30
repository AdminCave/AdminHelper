<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-14 — zbus und zvariant im Desktop heben

**Problem (R-2665):** `cargo deny` ist auf jedem PR rot: `apps/desktop/src-tauri/Cargo.lock` trägt zbus 5.19.1 und
6.9.0 (RUSTSEC-2026-0740) und zvariant 5.15.1 (RUSTSEC-2026-0741). Behoben in zbus 5.19.2 und 6.10.0 und in
zvariant 5.15.2.

**Ziel:** die drei Pakete samt ihrer eigenen Abhängigkeiten im Lockfile heben, sonst nichts. **Nicht-Ziele:**
Änderungen an `Cargo.toml`, andere Aktualisierungen.

**Risiken:** die Schwachstellen betreffen nur Linux (D-Bus), das Lockfile ändert sich auch für Windows (`windows-sys`); Schlüsselbund, Benachrichtigungen und Einzelinstanz fahren im
Sammellauf mit der echten GUI. Rollback: Revert des Commits.

**Doku-Impact:** keine Seite, nur das Changelog-Fragment.
