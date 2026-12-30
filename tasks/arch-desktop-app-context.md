<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# arch-desktop-app-context — Desktop: Workspace und Keyring als expliziter AppContext — Task-Ledger
Status: erledigt · Branch: feature/arch-desktop-app-context · Review: pro Task
Spec: docs/features/arch-desktop-app-context.md (Roadmap R-0710)
Heavy: linux-full — Anmeldung, Enrollment, Tunnel und RDP der Desktop-Journeys laufen über den neuen Kontext
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Metrik (Beweis-Konvention B, Refactor), gemessen auf main@91e4c38b3: 24 Aufrufe von `workspace::current()` im
Produktionscode, 4 Funktionsgruppen mit eigenem Testpfad (`workspace::current`, `keyring_store::{set,try_get,delete}`,
`enrollment::with_cell`, `enrollment::off_worker`). Ziel: beide 0. Jede Task fährt die ganze Rust-Suite, weil die
geänderten Signaturen durch alle Module gehen; mehr als acht Dateien je Task aus demselben Grund (der Compiler hält
Aufrufer und Funktion zusammen).

### T1 — AppContext und SecretStore einführen, storage und die Workspace-Commands darüber  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/context.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/diagnostics.rs, apps/desktop/src-tauri/src/sync.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/frpc.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @33b24a79c 2026-12-27T10:19:37+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T1.verdict.json)
Änderung: `context.rs` (neu, SPDX-Header) mit `AppContext` (Workspace, base, local_base, secrets), Trait `SecretStore` mit `OsKeyring` und dem Test-Speicher; `main.rs` registriert den Kontext in `setup`. `storage`, `workspace::context`, `diagnostics` und die Commands lesen Workspace und Pfade aus `&AppContext` statt aus `AppHandle` und `workspace::current`; die nur für Tests vorhandenen `*_in(base)`-Fassungen entfallen. Test: ein Command-Pfad über `spawn_blocking` in einem `multi_thread`-Test sieht Workspace und Keyring.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T5

### T2 — RDP-Passwörter und RDP-Start über den Kontext  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/password.rs, apps/desktop/src-tauri/src/connection/mod.rs, apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, apps/desktop/src-tauri/src/rdp_embedded/tofu.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/launcher.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @7008459d7 2026-12-27T10:51:00+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T2.verdict.json)
Änderung: `password.rs` nimmt `&AppContext` statt `base` und liest Workspace und Speicher daraus, auch im Windows-Code (`start_mstsc`, `load_password_for_mstsc`); ebenso der Fenstertitel von xfreerdp, `rdp_embedded::prepare` und `rdp_trust_certificate`.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interner Umbau ohne geändertes Verhalten)
Abhängt von: T1

### T3 — HTTP-Schicht und TOFU-Pins über den Kontext  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/context.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, apps/desktop/src-tauri/src/rdp_embedded/tofu.rs, apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/session.rs, apps/desktop/src-tauri/src/sync.rs, apps/desktop/src-tauri/src/proxy.rs, apps/desktop/src-tauri/src/notifications.rs, apps/desktop/src-tauri/src/renewal.rs, apps/desktop/src-tauri/src/tunnel.rs, apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @b1825e009 2026-12-27T11:03:20+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T3.verdict.json)
Änderung: `build_client` und alle Aufrufer nehmen `&AppContext`; Pin-Cache und Identitäts-Sperren wandern in den Kontext, der TOFU-Verifier hält Speicher und Pins als `Arc`. `seed_cached_pin` entfällt. Test: ein Handshake auf einem fremden Thread pinnt in den Speicher seines Kontexts, zwei Kontexte teilen keinen Pin.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interner Umbau ohne geändertes Verhalten)
Abhängt von: T1

### T4 — Geräte-Identität, HTTP-Client-Cache, frpc und Purge über den Kontext  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/context.rs, apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/renewal.rs, apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/sync.rs, apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/workspace.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @5dcb97503 2026-12-27T11:25:55+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T4.verdict.json)
Änderung: `IdentityCell` und `ClientCache` wandern in den Kontext, die Testpfade von `with_cell` und `off_worker` entfallen (Tests laufen über den Blocking-Pool wie die App). `frpc` nimmt Laufzeitordner und Port-Besitzer aus dem Kontext, `launcher::purge` ihren Workspace. Damit verlieren `workspace::{current,enter}`, die freien Keyring-Funktionen und beide thread-lokalen Nähte ihren letzten Aufrufer und entfallen. Test: zwei Kontexte teilen weder Identität noch Client.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interner Umbau ohne geändertes Verhalten)
Abhängt von: T2, T3

### T5 — Ambiente Zugänge entfernen, Wächter-Test, Entwicklerdoku  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/context.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/auth.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/frpc.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @d0c170a59 2026-12-27T11:30:58+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T5.verdict.json)
Änderung: `workspace::set_current` entfällt, der Kontext hält `Held` samt Sperre. Quelltext-Test: kein Modul außer `main.rs` nennt `OsKeyring`, keines führt einen thread-lokalen Ersatz ein. Doku DE+EN: `context.rs` im Architektur-Baum und ein Absatz zum Zugriff.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/developer/desktop.html DE+EN
Abhängt von: T4

### T6 — Purge-Zweig aus `main()` in eine eigene Funktion  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/main.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @e8a9d6c75 2026-12-30T09:46:05+01:00
Review: approve (.ah-out/review/arch-desktop-app-context/T6.verdict.json)
Änderung: `main` begrenzt seit R-0726 die Länge einer Funktion (`clippy.toml`, 229 Zeilen, so lang ist `main()` dort); mit der Verdrahtung des Kontexts hat `main()` nach dem Basis-Merge 232. Der Purge-Zweig in `setup` (Purge fahren, Ergebnis loggen, mit dem Exit-Code enden) wird `purge_and_exit(&AppContext, …) -> !`, ohne geändertes Verhalten: gleiche Log-Zeilen, gleiche Exit-Codes, der Kontext und damit die Sperre des Workspace leben bis zum Prozessende.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interner Umbau ohne geändertes Verhalten)
Abhängt von: T5

## Entscheidungen
- 2026-12-27 Plan: expliziter Parameter `&AppContext` statt Kontext im `SessionState` — die Abhängigkeit steht in der Signatur, und Identität und TOFU brauchen den Kontext auch ohne Sitzung.
- 2026-12-27 Plan: Identität, HTTP-Client und TOFU-Pins gehören in den Kontext — sie sind Abbilder des Keyrings; global antworteten sie einem Kontext mit dem Stand eines anderen.
- 2026-12-27 T4: der Abbau von `workspace::{current,enter}`, der freien Keyring-Funktionen und der thread-lokalen Nähte wandert aus T5 hierher — mit dem letzten Aufrufer sind sie toter Code, und `clippy -D warnings` ist rot. In T5 bleiben `Held` im Kontext, der Quelltext-Test und die Doku.
- 2026-12-27 T4/T5, ersetzte Tests: mit den ambienten Zugängen gehen die Tests, die nur sie prüften; jeder hat seinen Nachfolger am Kontext (gewollte Umstellung, keine Löschung ohne Ersatz). `keyring_store`: `each_thread_has_its_own_memory_keyring` und `the_memory_keyring_is_empty_again_after_its_guard` → `a_memory_keyring_shares_its_entries_with_its_clones_only`; `without_a_guard_a_test_reaches_no_store` → `a_context_without_a_keyring_reaches_no_store`. `workspace`: `current_without_a_workspace_is_an_error` → `context::the_launcher_has_no_workspace_and_no_workspace_dir`; `current_answers_the_entered_workspace_while_its_guard_lives` → `context::the_context_is_the_same_on_every_thread`; `a_process_takes_its_workspace_once` (T5) → `the_lock_is_held_as_long_as_any_clone_of_the_context_lives`.
- 2026-12-27 Metrik nachher (`d6d320b9b`): 0 Aufrufe von `workspace::current()`, 0 Funktionsgruppen mit eigenem Testpfad; Rust-Suite 1194 passed (vorher 1189).
- 2026-12-30 T6: `main()` teilen statt den Grenzwert in `clippy.toml` anheben — die Sperrklinke soll nur sinken; der Umbau kommt vor dem Basis-Merge, damit der Merge-Commit grün ist, und dieser senkt den Grenzwert auf die dann längste Funktion.
- 2026-12-30 Basis-Merge: `check_server_cert` und `start_tunnel` bleiben entfernt (R-0717 auf `main`), der Branch hatte sie nur umgestellt; `clippy.toml` sinkt von 229 auf 214 Zeilen, die Länge von `main()` nach T6. Rust-Suite auf dem Merge-Stand 1194 passed.
