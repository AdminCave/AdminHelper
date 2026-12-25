<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-17 — RDP mit FreeRDP 2, RDP-Journey, Geräte-Identität, Schlüsselbund — Task-Ledger
Status: aktiv · Branch: feature/kern-desktop-17 · Review: pro Task
Spec: docs/features/kern-desktop-17.md (Roadmap R-2571, R-2570, R-2595, R-2591)
Heavy: linux-full — Desktop-Journeys
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — RDP startet auch mit FreeRDP 2 (R-2571)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, changelog.d/kern-desktop-17.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- connection::rdp) @33149b13c 2026-12-25T18:22:38+01:00
Review: approve (.ah-out/review/kern-desktop-17/T1.verdict.json)
Änderung: Das Tastaturlayout richtet sich nach der Hauptversion; `freerdp_major` läuft vor jedem Start.
Beweis: `apps/desktop/src-tauri/src/connection/rdp.rs:501` baut nur die Form von FreeRDP 3; `cmdline.c` 2.11.5 liest `/kbd` als Zahl oder Layoutnamen und endet mit „Could not identify keyboard layout“.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- connection::rdp
Doku: changelog.d/kern-desktop-17.md

### T2 — Journeys: RDP zählt erst mit der Anmeldung an xrdp (R-2570, R-2571)  [ ]
Komponente: desktop-e2e · Dateien: scripts/tests/desktop_e2e_connect.sh, scripts/tests/desktop_e2e_connect_tunnel.sh, apps/desktop/e2e/test/specs/rdp-connect.live.js, apps/desktop/e2e/test/specs/tunnel-connect.live.js
Änderung: Ein Wächter setzt eine Marke, sobald xrdp die Anmeldung weitergibt; Spec und Skript warten auf sie statt auf eine Pause und `wait_rdp_log`. Eigenes `XDG_CONFIG_HOME`, weil xfreerdp dort Zertifikate merkt.
Beweis: `scripts/tests/desktop_e2e_connect.sh:59` und `scripts/tests/desktop_e2e_connect_tunnel.sh:60` treffen auf „connect“; das loggt xrdp schon bei einer reinen TCP-Verbindung.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (nur Test)
Abhängt von: T1

### T3 — Anzeige von Adressen mit einem Schrägstrich (R-2595)  [ ]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/lib/models/connection.test.ts, changelog.d/kern-desktop-17.md
Änderung: `displayUrl` trennt bei `http` und `https` das Schema so ab wie der URL-Parser, unabhängig von der Zahl der Schrägstriche.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/connection.test.ts
Doku: changelog.d/kern-desktop-17.md

### T4 — Geräte-Identität ohne CA-Zertifikat ist ein Fehler (R-2595)  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-17.md
Änderung: Hat das Gerät Schlüssel und Zertifikat, aber kein CA-Zertifikat, meldet `pinned_ca_fingerprint` einen Fehler statt „nicht registriert“.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enrollment
Doku: changelog.d/kern-desktop-17.md

### T5 — Doku: Server-Workspaces brauchen unter Linux einen Secret Service (R-2591)  [ ]
Komponente: scripts · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-17.md
Änderung: Voraussetzung beim Registrieren, Meldung und Abhilfe in der Fehlerbehebung, FreeRDP-Versionen in der Entwickler-Doku.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task (DE+EN) · changelog.d/kern-desktop-17.md
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-25: alle vier Zeilen angenommen; R-2591: gesperrt lassen, dokumentieren.
- Der Branch baut auf den fertig geprüften Branches der PRs #872, #874 und #875 auf (gleiche Dateien); der PR dieses Zugs öffnet erst nach deren Merge.
- T2 wird vor dem PR auf einer VM belegt: dort ist FreeRDP 2 installiert.
