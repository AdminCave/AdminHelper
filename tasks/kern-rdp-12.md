<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-rdp-12 — Eingebettetes RDP: Tunnelweg, Desktopgröße, Bild-WebSocket — Task-Ledger
Status: erledigt · Branch: feature/kern-rdp-12 · Review: pro Task
Spec: docs/features/kern-rdp-12.md (Roadmap R-2053, R-2054, R-2055)
Heavy: linux-full — Desktop-Journey rdp-embedded.live.js im Sammellauf (Ursprung des Webviews auf Linux)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Eingebettetes RDP nur durch einen laufenden Visitor  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/mod.rs, tasks/kern-rdp-12.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @29297e22d 2026-12-10T09:19:09+01:00
Review: approve (.ah-out/review/kern-rdp-12/T1.verdict.json)
Änderung: R-2053: `prepare` lehnt eine STCP-Zuordnung ohne Visitor des laufenden frpc (`via_tunnel`, Typ `stcp`,
`!via_visitor`) mit einer Meldung ab, die den Tunnel nennt und sagt, dass er erst laufen muss; kein Passwort wird
geladen. Der Test `session_info_shows_the_tunnel_prepare_resolved` bekommt eine Visitor-Bindung, ein neuer Test
zeigt die Ablehnung mit leeren `bindings` (vor dem Fix rot).
Beweis: R-2053, Audit 2026-12-09 an main@970875b74 (Code-Lesung, Test `mod.rs:968-993` pinnt die Kombination).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp_embedded::tests
Doku: → T4

### T2 — Obergrenze für die vom Server gemeldete Desktopgröße  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/frame_ws.rs, apps/desktop/src-tauri/src/rdp_embedded/session.rs, tasks/kern-rdp-12.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @b699b6894 2026-12-10T09:24:06+01:00
Review: approve (.ah-out/review/kern-rdp-12/T2.verdict.json)
Änderung: R-2054: Eine Desktopgröße über `SCREENS * 8192 * 8192` Pixeln beendet die Sitzung mit eigener Meldung,
bevor `Framebuffer` Puffer oder Vollbild dafür anlegt. Test: eine zu große Aktualisierung legt keinen Puffer an und
beendet die Sitzung; 2 x 8192 x 8192 bleibt erlaubt.
Beweis: R-2054, Audit 2026-12-09 an main@970875b74 (Code-Lesung `frame_ws.rs:668-671`).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp_embedded::
Doku: → T4

### T3 — Bild-WebSocket: Ursprung prüfen, überzählige Verbindungen schließen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/frame_ws.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, tasks/kern-rdp-12.md, apps/desktop/src-tauri/src/rdp_embedded/session.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @a866a0c25 2026-12-10T09:34:13+01:00
Review: approve (.ah-out/review/kern-rdp-12/T3.verdict.json)
Änderung: R-2055: Der Handshake nimmt nur den `Origin` der eigenen Webviews an (aus der Tauri-Doku belegt, bevorzugt
zur Laufzeit aus der Webview-URL abgeleitet), sonst 403; ohne `Origin` ebenso. Über `MAX_PENDING_LOGINS` schließt
der Server eine neue Verbindung sofort, statt das Annehmen anzuhalten. Tests: fremder und fehlender Ursprung
scheitern im Handshake, der eigene meldet sich an; eine neunte stille Verbindung endet sofort, die Anmeldung des
Webviews läuft weiter.
Beweis: R-2055, Audit 2026-12-09 an main@970875b74 (Code-Lesung `frame_ws.rs:244`, `:305-313`).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp_embedded::
Doku: → T4

### T5 — UI-Meldung für den End-Code `desktop`  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, tasks/kern-rdp-12.md, apps/desktop/ui/src/lib/i18n/i18n.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @4f76fb926 2026-12-10T09:44:18+01:00
Review: approve (.ah-out/review/kern-rdp-12/T5.verdict.json)
Änderung: R-2054: `RdpEndCode` kennt `desktop` (aus T2); `rdp.end.desktop` DE+EN nennt, dass der Server einen zu großen
Desktop gemeldet hat. Test: der bestehende i18n-Test (`rdp.end.`-Präfix) und ein Wörterbuch-Eintrag je Sprache.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/i18n
Doku: → T4
Abhängt von: T2

### T4 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-12.md, tasks/kern-rdp-12.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @5f9de3a89 2026-12-10T10:18:08+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fehlerbild der neuen Meldung (FRP-Tunnel, DE+EN); Bild-WebSocket und Sitzung in der Entwickler-Doku (DE+EN);
Changelog-Fragment ohne Umlaute.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1, T2, T3

## Entscheidungen
- 2026-12-10 T2/T5: die eigene Meldung bei zu großem Desktop ist ein neuer End-Code `desktop` (Report::Failed); seine UI-Texte stehen in T5 (desktop-ui), weil ein Verify nur eine Komponente mit Testfilter fährt.
