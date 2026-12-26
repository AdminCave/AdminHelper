<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-18 — Geräte-Identität bei Lesefehlern, HTTPS-Tunnel, RDP ohne H.264 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-18 · Review: pro Task
Spec: docs/features/kern-desktop-18.md (Roadmap R-2593, R-2600, R-2602)
Heavy: linux-full — Desktop-Journeys (Registrierung, Tunnel, RDP)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Zurücksetzen und Neuregistrieren melden einen Lesefehler (R-2593)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-18.md, apps/desktop/src-tauri/src/keyring_store.rs, docs/features/kern-desktop-18.md, apps/desktop/src-tauri/src/error.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- enrollment) @45f30cd47 2026-12-25T21:08:24+01:00
Review: approve (.ah-out/review/kern-desktop-18/T1.verdict.json)
Änderung: `leaf_fingerprint` und `pending_replaces` geben den Fehler des Schlüsselbunds weiter, wenn er nicht antwortet (ein beschädigter Eintrag sperrt nicht); `reset_identity`, `enroll_at` und der Browser-Export brechen damit ab.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enrollment
Doku: changelog.d/kern-desktop-18.md

### T2 — HTTPS-Tunnel: erste nicht leere Domain (R-2600)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/tunnel.rs, changelog.d/kern-desktop-18.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- tunnel) @6f1355e2e 2026-12-25T21:11:52+01:00
Review: approve (.ah-out/review/kern-desktop-18/T2.verdict.json)
Änderung: `resolve_connection` überspringt leere Einträge der Domainliste.
Beweis: reviewer branch kern-frp-19 2026-12-25 · apps/desktop/src-tauri/src/tunnel.rs:106 @a945309da
Dedup-Key: bug:desktop:tunnel.rs:custom_domains
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- tunnel
Doku: changelog.d/kern-desktop-18.md

### T3 — RDP-Profile LAN und Breitband ohne H.264 (R-2602)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-18.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- rdp) @9cd3a72bc 2026-12-25T21:32:10+01:00
Review: approve (.ah-out/review/kern-desktop-18/T3.verdict.json)
Änderung: Der Start fragt den Client bei diesen beiden Profilen nach `/buildconfig`; bei `WITH_GFX_H264=OFF` gibt er `/gfx:rfx` mit.
Beweis: reviewer task kern-desktop-17 T1 2026-12-25 · Container ubuntu:24.04, freerdp2-x11 2.11.5 und freerdp3-x11: rc 24 beim Lesen der Optionen
Dedup-Key: bug:desktop:rdp.rs:performance_args-h264
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp
Doku: docs/developer/desktop.html DE+EN · changelog.d/kern-desktop-18.md

## Entscheidungen
- Kevin 2026-12-25: alle drei Zeilen angenommen; ohne H.264 nehmen beide Profile RemoteFX.
- Der Branch baut auf feature/kern-desktop-17 auf (gleiche Dateien); der PR dieses Zugs öffnet erst nach dessen Merge.
