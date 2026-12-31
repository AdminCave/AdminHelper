# klein-nachlese-52 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-52 · Review: pro Task
Spec: docs/features/klein-nachlese-52.md (Roadmap R-2669, R-2677)
Heavy: none — Tests, Kommentare und Doku, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2669: genau ein thread_local in credman.rs  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/context.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- context) @da386edb3 2026-12-31T15:29:24+01:00
Review: approve (.ah-out/review/klein-nachlese-52/T1.verdict.json)
Änderung: Der Quelltext-Test prüft zusätzlich, dass `credman.rs` genau ein `thread_local!` enthält; Gegenprobe mit
einem zweiten (rot).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- context
Doku: keine (Test)

### T2 — R-2677: Reste der Datei-Aufteilung im Rust-Code  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher/delete.rs, apps/desktop/src-tauri/src/launcher/spawn.rs, apps/desktop/src-tauri/src/launcher/edit.rs, apps/desktop/src-tauri/src/connection/rdp/file.rs, apps/desktop/src-tauri/Cargo.toml
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @b123a702a 2026-12-31T15:32:17+01:00
Review: approve (.ah-out/review/klein-nachlese-52/T2.verdict.json)
Änderung: Leerzeilen zwischen zusammengehörigen Konstanten entfernen, unnötiges `pub(super)` entfernen,
Modulkommentar und toten Doc-Link in `rdp/file.rs` berichtigen, die Verweise auf `frpc.rs` in `Cargo.toml` auf die
heutigen Dateien setzen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Kommentare und Sichtbarkeit)

### T3 — R-2677: Grund für `Answer` im Parity-Test  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.parity.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- types.parity) @4a59cc019 2026-12-31T15:38:44+01:00
Review: approve (.ah-out/review/klein-nachlese-52/T3.verdict.json)
Änderung: Der Grund nennt `Answer` nicht mehr „test-local stand-in“, sondern was der Typ im Code ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- types.parity
Doku: keine (Test)

### T4 — R-2677: Doku zur Portkarte (DE+EN)  [x]
Komponente: scripts · Dateien: docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @fc595d903 2026-12-31T15:45:29+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Abhilfe bei unlesbarer Portkarte auch für einen Server-Workspace ohne Tunnel; Dateiliste um
`port-registry.json.unreadable`; laufende Visitors können beim Neuaufbau der Karte neue lokale Ports bekommen (am
Code belegen).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Task-Review: am Ende
Doku: die vier Dateien

## Entscheidungen

- R-2677, feste Temp-Dateien älterer Versionen (`fsutil.rs`): nichts gelöscht. Dateien zu löschen wäre eine
  Verhaltensänderung, die der Dauerauftrag nicht deckt.
