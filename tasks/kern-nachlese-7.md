<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-nachlese-7 — Nachlese Paketmeldung und Desktop-Dateien — Task-Ledger
Status: erledigt · Branch: feature/kern-nachlese-7 · Review: am Ende
Spec: docs/features/kern-nachlese-7.md (Roadmap R-2550, R-2555)
Heavy: linux-full — apps/agent (deb/rpm)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Die Paketmeldung nennt den Zustand des Timers (R-2550)  [x]
Komponente: agent · Dateien: apps/agent/deb/DEBIAN/postinst, apps/agent/rpm/adminhelper-agent.spec, apps/agent/cmd/adminhelper-agent/packaging_deb_test.go, apps/agent/cmd/adminhelper-agent/packaging_rpm_test.go, changelog.d/kern-nachlese-7.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @2f41ee3e0 2026-12-25T16:23:41+01:00
Review: am Ende (Branch-Review)
Änderung: Läuft der Timer nach dem Paketskript nicht, sagt die Meldung das und nennt den Befehl zum Einschalten.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: changelog.d/kern-nachlese-7.md

### T2 — Keyring-Fehler der Geräte-Identität melden, schemaVersion nach der Migration (R-2555)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/migration.rs, apps/desktop/src-tauri/src/storage.rs, changelog.d/kern-nachlese-7.md, apps/desktop/src-tauri/src/keyring_store.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @9bca157fa 2026-12-25T16:38:13+01:00
Review: am Ende (Branch-Review)
Änderung: `load_identity` gibt `Result<Option<…>>` zurück; die Migration schreibt `prefs.json` über `write_json_keeping`; Test für `build_client` mit nicht lesbarem Keyring, Kommentar und Testfeld berichtigt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-nachlese-7.md
Abhängt von: T1

## Entscheidungen
- `connections_in` (`launcher.rs`) bleibt streng (Nit aus R-2555 verworfen): Der Doc-Kommentar von `purge` nennt das Anhalten als Absicht, sonst blieben Schlüssel im Keyring zurück.
