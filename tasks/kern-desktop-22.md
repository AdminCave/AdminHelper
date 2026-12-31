<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-22 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-22 · Review: pro Task
Spec: docs/features/kern-desktop-22.md (Roadmap R-0711, R-0712, R-0713, R-0727, R-0729)
Heavy: linux-full — Desktop-Journeys (Schlüsselbund, Tunnel, RDP, Workspaces)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-0711, R-0712, R-0713, R-0727, R-0729: angenommen, nach dem Merge von #909.
- 2026-12-30: `workspace.rs`, `SettingsModal.svelte` und `MonitoringTab.svelte` bleiben ungeteilt (Gründe in der Spec).
- 2026-12-30: `connection/rdp.rs` und `port_registry.rs` ändert auch feature/klein-nachlese-44.
- 2026-12-30: `Verify:` ist `desktop-rs`, weil der Zug nur Rust ändert; die UI-Suite fährt die PR-CI.
- 2026-12-30: T7 wartet nicht auf feature/klein-nachlese-44: deren dritte Prüfrunde ist ohne Termin, die Klein-Session passt sich an den Schnitt an.
- Kevin 2026-12-31: ja zu T5; `enrollment/*`, `frpc/*`, `credman.rs`, `password.rs` und `password/*` kommen in `scripts/dev/review-risk.txt`.
- Kevin 2026-12-31: ja zu T9; der Tunnelabgleich legt eine kaputte Portkarte beiseite und schreibt eine neue, bis dahin lehnt die App nur Verbindungen zu Adressen dieses Rechners mit Meldung ab.

## Tasks

### T1 — R-0727: Inline-Tests in eigene Dateien  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/frpc/tests.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/launcher/tests.rs, apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/enrollment/tests.rs, apps/desktop/src-tauri/src/password.rs, apps/desktop/src-tauri/src/password/tests.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/commands/tests.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/workspace/tests.rs, apps/desktop/src-tauri/src/migration.rs, apps/desktop/src-tauri/src/migration/tests.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/storage/tests.rs, apps/desktop/src-tauri/src/storage/export_csv_tests.rs, apps/desktop/src-tauri/src/storage/migration_tests.rs, apps/desktop/src-tauri/src/storage/settings_tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @ddce8f4f9 2026-12-30T12:15:25+01:00
Review: approve (.ah-out/review/kern-desktop-22/T1.verdict.json)
Änderung: `mod tests { … }` wird `mod tests;` mit eigener Datei (SPDX-Header), nur Einrückung und Pfade in `include_str!` ändern sich. 19 Dateien, weil es derselbe mechanische Schritt ist; die Testliste (`cargo test -- --list`) bleibt gleich.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Refactoring)

### T2 — R-0713: Ein Weg für private Dateien und atomares Ersetzen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/fsutil.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/storage/tests.rs, apps/desktop/src-tauri/src/port_registry.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/migration.rs, apps/desktop/src-tauri/src/password.rs, apps/desktop/src-tauri/src/diagnostics.rs, apps/desktop/src-tauri/src/rdp_embedded/openh264.rs, changelog.d/kern-desktop-22.md, docs/features/kern-desktop-22.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @1144a536a 2026-12-30T12:27:54+01:00
Review: approve (.ah-out/review/kern-desktop-22/T2.verdict.json)
Änderung: Neues Modul `fsutil` (SPDX) mit `private_options`, `open_lock`, `fill_private` und `write_atomic` samt Tests; die genannten Dateien nutzen es statt eigener Fassungen. `write_json_pretty` (Unix) und die Portkarte bekommen damit das fsync vor dem Umbenennen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-22.md

### T3 — R-0711: password.rs und Credential Manager trennen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/password.rs, apps/desktop/src-tauri/src/password/index.rs, apps/desktop/src-tauri/src/password/termsrv.rs, apps/desktop/src-tauri/src/password/termsrv_windows.rs, apps/desktop/src-tauri/src/password/tests.rs, apps/desktop/src-tauri/src/credman.rs, apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/context.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @8be5c9951 2026-12-30T12:37:22+01:00
Review: approve (.ah-out/review/kern-desktop-22/T3.verdict.json)
Änderung: `credman` trägt den Zugriff auf den Windows Credential Manager, `keyring_store` und `password` nutzen es; `termsrv` und `index` werden eigene Module. Ein `allow(dead_code)` am Modul ersetzt die 37 einzelnen. Der Test in `context.rs`, der den einen Zustand je Thread erlaubt, nennt jetzt `credman.rs`.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Refactoring)
Abhängt von: T1, T2

### T4 — R-0712: launcher.rs teilen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/launcher/edit.rs, apps/desktop/src-tauri/src/launcher/delete.rs, apps/desktop/src-tauri/src/launcher/spawn.rs, apps/desktop/src-tauri/src/launcher/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @5dc462a27 2026-12-30T12:39:56+01:00
Review: approve (.ah-out/review/kern-desktop-22/T4.verdict.json)
Änderung: Anlegen und Ändern, Löschen und Prozessstart werden eigene Module.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Refactoring)
Abhängt von: T1

### T5 — R-0712, R-0729: Neue Verzeichnisse in die Liste der Risikopfade  [x]
Komponente: scripts · Dateien: scripts/dev/review-risk.txt
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- review_scripts_test) @41157422d 2026-12-31T11:51:10+01:00
Review: approve (.ah-out/review/kern-desktop-22/T5.verdict.json)
Änderung: Fünf Zeilen, damit die aus `enrollment.rs` und `frpc.rs` geschnittenen Dateien, `credman.rs` (aus dem Umfeld von `keyring_store.rs`), `password.rs` und `password/*` `security` auslösen.
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: keine (interne Prüfliste)
Abhängt von: T1, T3

### T6 — R-0712, R-0729: frpc.rs und enrollment.rs teilen  [x]
Komponente: desktop-rs desktop-ui · Dateien: apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/frpc/config.rs, apps/desktop/src-tauri/src/frpc/files.rs, apps/desktop/src-tauri/src/frpc/process.rs, apps/desktop/src-tauri/src/frpc/reconcile.rs, apps/desktop/src-tauri/src/frpc/tests.rs, apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/enrollment/csr.rs, apps/desktop/src-tauri/src/enrollment/client.rs, apps/desktop/src-tauri/src/enrollment/export.rs, apps/desktop/src-tauri/src/enrollment/identity.rs, apps/desktop/src-tauri/src/enrollment/reset.rs, apps/desktop/src-tauri/src/enrollment/renew.rs, apps/desktop/src-tauri/src/enrollment/tests.rs, apps/desktop/ui/src/lib/bridge/types.parity.test.ts
Evidenz: run.sh[quick] desktop-rs desktop-ui: 2 passed, 0 failed, 16 skipped, 0 test-skips @5348cb5ff 2026-12-30T12:55:11+01:00
Review: approve (.ah-out/review/kern-desktop-22/T6.verdict.json)
Änderung: Zuschnitt nach der Tabelle der Spec; die Prüfung der Server-Konfiguration steht danach allein in `frpc/config.rs`. Beide Dateien sind Risikopfade und laufen zusammen durch `security`. `types.parity.test.ts` liest `enrollment.rs`: `RenewRequest` und `Answer` stehen danach in `enrollment/renew.rs` und wechseln im selben Commit die Liste, die Herkunftsangaben nennen die neuen Dateien.
Verify: bash scripts/dev/verify.sh desktop-rs desktop-ui --strict
Doku: keine (internes Refactoring)
Abhängt von: T1, T2

### T7 — R-0711: connection/rdp.rs nach Plattform trennen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/connection/rdp/unix.rs, apps/desktop/src-tauri/src/connection/rdp/windows.rs, apps/desktop/src-tauri/src/connection/rdp/tests.rs, apps/desktop/src-tauri/src/connection/rdp/args_tests.rs, apps/desktop/src-tauri/src/connection/rdp/file.rs, apps/desktop/src-tauri/src/connection/rdp/rdp_file_tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @0dedcdc1c 2026-12-30T12:59:29+01:00
Review: approve (.ah-out/review/kern-desktop-22/T7.verdict.json)
Änderung: Der xfreerdp-Weg und der mstsc-Weg werden eigene Module hinter je einem `cfg`, der Inhalt der `.rdp`-Datei `connection/rdp/file.rs`; der Unix-Block aus `open_rdp` wird `open_rdp_unix`, das Gegenstück zu `open_rdp_windows`. Die Tests ziehen mit um.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Refactoring)
Abhängt von: T3

### T8 — Entwicklerdoku nennt die neuen Dateien  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, docs/features/kern-desktop-22.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @c5c80d808 2026-12-30T13:04:41+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Stellen, die verschobenen Code einer Datei zuordnen, nennen die neue; trifft keine zu, `[~]`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/ DE+EN
Task-Review: am Ende
Abhängt von: T3, T4, T6, T7

### T10 — Herkunftsangaben im Bridge-Test  [~] in T6: ohne sie wäre der Test nach T6 rot
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.parity.test.ts
Änderung: Die Begründungen in `NOT_ON_THE_BRIDGE` nennen die Dateien, in denen die Typen jetzt stehen. `ResetOutcome` bleibt in `enrollment.rs`, das der Test liest.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/bridge/types.parity.test.ts
Doku: keine (Test)
Abhängt von: T3, T6

### T9 — R-0713: Umgang mit einer unlesbaren Portkarte  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/port_registry.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/commands/tests.rs, apps/desktop/src-tauri/src/tunnel.rs, apps/desktop/src-tauri/src/frpc/tests.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, docs/features/kern-desktop-22.md, changelog.d/kern-desktop-22.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @30e53c7ea 2026-12-31T12:07:11+01:00
Review: approve (.ah-out/review/kern-desktop-22/T9.verdict.json)
Änderung: Eine Karte, die sich nicht lesen lässt, gilt beim Prüfen einer Verbindung nicht mehr als leer; der Tunnelabgleich legt sie beiseite und schreibt eine neue. Erst der rote Test.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/developer/desktop.html, docs/admin/frp-tunnel.html (DE+EN), changelog.d/kern-desktop-22.md
Abhängt von: T2
