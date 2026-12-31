# klein-nachlese-48 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-48 · Review: pro Task
Spec: docs/features/klein-nachlese-48.md (Roadmap R-0760, R-2681, R-2683)
Heavy: linux-full — apps/agent ändert sich; nächtlicher Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-0760: Agent-Bericht maskiert Provisioning-Tokens statt `ah_`  [x]
Komponente: agent · Dateien: apps/agent/internal/diagnostics/diagnostics.go, apps/agent/internal/diagnostics/diagnostics_test.go, changelog.d/klein-nachlese-48.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @d1f0d0f55 2026-12-31T16:25:34+01:00
Review: approve (.ah-out/review/klein-nachlese-48/T1.verdict.json)
Änderung: Die Regel `ah_…` wird zu `adminhelper_prov_…`; der Test belegt es mit einem solchen Token (erst rot).
Verify: bash scripts/dev/verify.sh agent --strict
Doku: changelog.d/klein-nachlese-48.md

### T2 — R-0760: Desktop maskiert Provisioning-Tokens statt `ah_`  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- diagnostics) @79a2440c5 2026-12-31T16:39:52+01:00
Review: approve (.ah-out/review/klein-nachlese-48/T2.verdict.json)
Änderung: Wie T1 für `redact`; Kommentare nennen das neue Format.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics
Doku: keine (im Fragment aus T1)

### T3 — R-2681: Fenster-Test leitet jeden terminal_/sftp_-Befehl ab  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- commands::) @0ba1f5fb6 2026-12-31T16:47:57+01:00
Review: approve (.ah-out/review/klein-nachlese-48/T3.verdict.json)
Änderung: Die Ableitung erfasst auch `tauri::WebviewWindow` und Befehle ohne Fenster-Parameter; letztere stehen
ausdrücklich in einer Liste. Der Kommentar zu `terminal_close_all` sagt nur, was gilt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- commands::
Doku: keine (Test)

### T4 — R-2681: Test-Verzeichnisse nur noch über `RemovedDir`  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp/tests.rs, apps/desktop/src-tauri/src/storage/tests.rs, apps/desktop/src-tauri/src/pty.rs, apps/desktop/src-tauri/src/sftp.rs, apps/desktop/src-tauri/src/terminal.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @4574d5423 2026-12-31T16:53:27+01:00
Review: approve (.ah-out/review/klein-nachlese-48/T4.verdict.json)
Änderung: `RemoveDir` und die Drop-Logik von `TempDir` nutzen `test_dir::RemovedDir`; `remove_dir_all` am Testende
entfällt, wo der Wächter es schon tut; ein Verzeichnis ohne Wächter in `sftp.rs` bekommt einen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (Tests)

### T5 — R-2683: Satz zu den neuen Ports und Zählweise des thread_local-Tests  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/context.rs, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- context) @a171c7ee8 2026-12-31T16:56:54+01:00
Review: approve (.ah-out/review/klein-nachlese-48/T5.verdict.json)
Änderung: Die Doku sagt, dass jeder Workspace mit laufendem frpc neue Ports bekommen kann, auch der schreibende.
Der Test zählt zusätzlich die `static` im Block von `credman.rs` (genau eines).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- context
Doku: docs/developer/desktop.html DE+EN

## Entscheidungen
- R-2681: `port_registry.rs:392` bleibt, `feature/klein-nachlese-44` ändert die Datei.
- R-2681: `docs/features/klein-tests-desktop-10.md` bleibt, die Spec eines gemergten Zugs ist Verlauf.
