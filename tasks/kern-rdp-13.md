<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-rdp-13 — Desktop: Sitzungsende, Broadcast, Pin-Bestätigung, Host-Form, OpenH264-I/O — Task-Ledger
Status: erledigt · Branch: feature/kern-rdp-13 · Review: pro Task
Spec: docs/features/kern-rdp-13.md (Roadmap R-2180, R-2181, R-2183, R-2185, R-2186)
Heavy: linux-full — Terminal- und RDP-Pfad des Desktops laufen in den GUI-Journeys des Sammellaufs; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2180: Sitzungsende eskaliert nach einer Schonfrist zu SIGKILL  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/pty.rs, apps/desktop/src-tauri/src/process.rs, apps/desktop/src-tauri/src/main.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @aba816808 2026-12-14T21:45:37+01:00
Review: approve (.ah-out/review/kern-rdp-13/T1.verdict.json)
Beweis: Projekt-Audit 2026-12-09 DSR-08 · Dedup-Key: ref:desktop:pty.rs:audit-2026-12-09-dsr-08
Änderung: `close` sendet SIGHUP; ist das Programm nach der Schonfrist nicht beendet und nicht abgeholt, folgt SIGKILL (Unix). Test: ein Programm mit `trap '' HUP` endet nach der Schonfrist, ein normales wie bisher.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::
Doku: → T5

### T2 — R-2181: Broadcast wartet nicht auf eine Sitzung, die nicht liest  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/pty.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @289be219c 2026-12-14T21:57:07+01:00
Review: approve (.ah-out/review/kern-rdp-13/T2.verdict.json)
Beweis: Projekt-Audit 2026-12-09 DSR-09 · Dedup-Key: ref:desktop:pty.rs:audit-2026-12-09-dsr-09
Änderung: Schreiben je Sitzung ohne gegenseitiges Warten, Rückgabe zählt die binnen der Frist erreichten. Test: eine nicht lesende Sitzung hält den Broadcast an die übrigen nicht auf.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::
Doku: → T5

### T3 — R-2183: Pin-Bestätigung nur für das gemeldete Zertifikat  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/tofu.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @24a648491 2026-12-14T21:48:04+01:00
Review: approve (.ah-out/review/kern-rdp-13/T3.verdict.json)
Beweis: Projekt-Audit 2026-12-09 DSR-12 · Dedup-Key: ref:desktop:tofu.rs:audit-2026-12-09-dsr-12
Änderung: Das Melden einer Zertifikatsablehnung merkt Identität und Fingerabdruck im Prozess; `trust_with` nimmt nur dieses Paar an und verbraucht es. Test: nicht gemeldetes Paar abgelehnt, gemeldetes genau einmal angenommen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp_embedded::tofu::
Doku: → T5

### T4 — R-2185, R-2186: Host `name:port` mit klarer Meldung, OpenH264-I/O blockierend  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/mod.rs, apps/desktop/src-tauri/src/rdp_embedded/openh264.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @8e9bc703a 2026-12-14T21:57:23+01:00
Review: approve (.ah-out/review/kern-rdp-13/T4.verdict.json)
Beweis: Projekt-Audit 2026-12-09 DSR-14, DSR-15 · Dedup-Key: bug:desktop:mod.rs:audit-2026-12-09-dsr-14, ref:desktop:openh264.rs:audit-2026-12-09-dsr-15
Änderung: `prepare` lehnt einen Host mit genau einem `:` mit Hinweis aufs Port-Feld ab, `session_info` klammert nur IPv6; Tests mit `name:3390`, `2001:db8::10`, `[2001:db8::10]`. `ensure` prüft, entpackt und schreibt in `spawn_blocking`; die `openh264`-Tests bleiben grün.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp_embedded::
Doku: → T5

### T5 — Doku DE+EN  [x]
Komponente: desktop-rs · Dateien: docs/admin/index.html, docs/en/admin/index.html, docs/features/arch-ssh-terminal.md, changelog.d/kern-rdp-13.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @1568dcb82 2026-12-14T21:57:46+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Broadcast-Satz im Admin-Handbuch, Sitzungsende in arch-ssh-terminal.md, Changelog-Fragment (umlautfrei).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::
Doku: docs/admin/index.html, docs/en/admin/index.html, docs/features/arch-ssh-terminal.md, changelog.d/kern-rdp-13.md
Task-Review: am Ende

### T6 — Entwickler-Doku: Pin-Bestätigung und Broadcast-Zahl  [x]
Komponente: desktop-rs · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @ba032fa95 2026-12-14T22:13:56+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: Die Befehlstabelle zu `rdp_trust_certificate` nennt den Vertrag aus T3 (nur ein gemeldetes Paar, einmal), `terminal_broadcast` die Zahl der binnen zwei Sekunden erreichten Sitzungen (T2).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- pty::
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html
Task-Review: am Ende

## Entscheidungen
- T4 (R-2186): kein eigener Test fuer `spawn_blocking` in `ensure_on`, reines Wiring von Datei-I/O (CLAUDE.md §5 Ausnahme); die `openh264`-Tests decken Pruefen, Entpacken und Schreiben weiter ab.
