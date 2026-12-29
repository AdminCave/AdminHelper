<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-deps-13 — zbus im Desktop heben

**Problem (R-2642):** Der wöchentliche Audit ist rot: `apps/desktop/src-tauri/Cargo.lock` trägt zbus 5.19.0 (über
secret-service, tauri-plugin-notification, tauri-plugin-single-instance) und 6.3.0 (über notify-rust), beide von
RUSTSEC-2026-0724 betroffen. Behoben in 5.19.1 und 6.9.0.

**Ziel:** beide Fassungen im Lockfile heben, sonst nichts. **Nicht-Ziele:** Änderungen an `Cargo.toml`, andere
Aktualisierungen.

**Risiken:** nur Linux ist betroffen (D-Bus); Schlüsselbund, Benachrichtigungen und Einzelinstanz fahren im
Sammellauf mit der echten GUI. Rollback: Revert des Commits.

**Doku-Impact:** keine Seite, nur das Changelog-Fragment.
