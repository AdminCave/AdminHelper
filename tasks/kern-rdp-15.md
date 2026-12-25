# Terminal-Gegendruck, RDP-Ende beim Abmelden — Task-Ledger
Status: erledigt · Branch: feature/kern-rdp-15 · Review: am Ende
Spec: docs/features/kern-rdp-15.md (Roadmap R-1971, R-2182)
Heavy: linux-full — Desktop-Journey Terminal (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Kreditfenster im PTY-Lesethread, Kommando terminal_ack  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/pty.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/build.rs, apps/desktop/src-tauri/src/capabilities.rs, apps/desktop/src-tauri/capabilities/default.json, apps/desktop/src-tauri/capabilities/terminal-window.json
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @f7a083269 2026-12-18T17:47:05+01:00
Review: am Ende (Branch-Review)
Änderung: R-1971. Der Lesethread wartet über 1 MiB unquittierter Bytes, bis `PtyRegistry::ack` quittiert; ein Sink-Wechsel und `closing` setzen zurück bzw. wecken. Neues Kommando `terminal_ack(id, bytes)` mit `may_reach`, in Handler, build.rs und Capabilities. Tests: Grenze hält an, Quittung löst, Schließen beim Warten endet, Sink-Wechsel setzt zurück. Sieben Dateien, weil ein Kommando an fünf Registrierstellen steht.
Beweis: Projekt-Audit 2026-12-09 DSR-01 · main@970875b74 pty.rs:273-285, commands.rs:937 (Code-Lesung)
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T3

### T2 — Oberfläche quittiert geparste Ausgabe  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/stores/terminals.ts, apps/desktop/ui/src/lib/stores/terminals.test.ts, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @28d89c1f3 2026-12-18T18:06:24+01:00
Review: am Ende (Branch-Review)
Änderung: R-1971. `bridge.terminalAck(id, bytes)`; `receive` gibt dem Sink einen Parse-Rückruf, der die Bytes sammelt und ab 64 KiB quittiert; gepufferte Daten (`pending`) quittiert der Flush in `attachTerminal`. Test: Quittung erst nach dem Parsen, in Schritten ab 64 KiB.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: docs/developer/desktop.html + docs/en/developer/desktop.html (Kommando-Tabelle, Fensterrechte; der IPC-Inventartest verlangt sie hier); Changelog → T3
Abhängt von: T1

### T3 — RDP-Sitzungen enden mit Logout und App-Ende; Doku  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, docs/features/arch-ssh-terminal.md, changelog.d/kern-rdp-15.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @a8ee9970f 2026-12-18T18:09:44+01:00
Review: am Ende (Branch-Review)
Änderung: R-2182. `logout` und `RunEvent::Exit` rufen `RdpSessions::stop_all` (dafür `pub(crate)`); Test am Quelltext wie die vorhandenen Exit-Tests in main.rs. Risikozeile „Viel Ausgabe“ in arch-ssh-terminal.md auf das Kreditfenster, Changelog-Fragment (umlautfrei).
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/features/arch-ssh-terminal.md, changelog.d/kern-rdp-15.md

### T4 — Fenster-Tests ohne feste 1-s-Frist; RDP-Lebensdauer in der Entwicklerdoku  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/pty.rs, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- pty::tests) @29ebbd272 2026-12-18T18:29:52+01:00
Review: am Ende (Branch-Review)
Änderung: Aus der Abschlussprüfung. Die Tests zum Kreditfenster warten auf das Erreichen des Fensters mit `WAIT` (`take_at_least`) statt aus der ersten ruhigen Sekunde zu schließen; die RDP-Lebensdauer in desktop.html (DE+EN) nennt Abmelden und App-Ende.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::tests
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html

### T5 — Test-Helfer des Fensters nur unter Unix (Clippy Windows rot in #835)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/pty.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- pty::tests) @efd9dd2f1 2026-12-18T19:19:48+01:00
Review: am Ende (Branch-Review)
Änderung: `take_until_quiet` und `take_at_least` rufen nur die `#[cfg(unix)]`-Tests; unter Windows sind sie toter Code und `clippy -D warnings` scheitert (PR-CI `Desktop-Backend (cargo test, Windows)`). Beide tragen `#[cfg(unix)]` wie `flood()`.
Beweis: PR #835, Lauf 50351595197, Job cargo clippy: `function take_until_quiet is never used` (src/pty.rs:858), `take_at_least` (:873)
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::tests
Doku: keine (nur Test-Code)

## Entscheidungen
- 2026-12-18: R-2184 fährt nicht mit (offene Frage an Kevin, Server-Feld oder lokal) → kern-rdp-16.
