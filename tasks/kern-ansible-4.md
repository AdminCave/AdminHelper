# Ansible startet über einen laufenden STCP-Visitor — Task-Ledger
Status: erledigt · Branch: feature/kern-ansible-4 · Review: am Ende
Spec: Roadmap R-1926
Heavy: none — Auflösung einer Verbindung im Desktop (Rust-Funktion und TS-Prüfung), beide unit-getestet; kein Stack-, Gateway-, PKI- oder Install-Pfad, die Desktop-Journeys ändern sich nicht
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Beweis: Probe-Test `visitorMissing(auto, {connection: {...auto}, viaTunnel: true, tunnelType: 'stcp'}, [stcp])` mit
`auto` = `127.0.0.1:6022` und STCP-Mapping `visitorPort: 6022` (laufender Visitor, dessen lokaler Port der Server-Port
ist, wie `free_port` ihn bevorzugt: `apps/desktop/src-tauri/src/port_registry.rs:293`), gefahren mit
`bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/ansible.probe.test.ts`: dreimal identisch
`AssertionError: expected true to be false`.
Dedup-Key: bug:desktop:ansible.ts:visitorMissing
HEAD: 120e94654
Semantik: docs/admin/ansible.html — „Vor dem Start löst der Client jede gewählte Verbindung wie <em>Verbinden</em> auf,
auch über einen FRP-Tunnel. Läuft der Tunnel-Visitor einer STCP-Verbindung nicht, startet der Lauf nicht und die
Meldung nennt den Server“: ein laufender Visitor lässt den Lauf starten.

Ursache: `visitorMissing` (`apps/desktop/ui/src/lib/models/ansible.ts:60`) schließt aus „Ziel nach der Auflösung
unverändert“ auf „kein Visitor“. `resolve_connection` (`apps/desktop/src-tauri/src/tunnel.rs:80`) schreibt das Ziel
auf `127.0.0.1:<lokaler Port>` um; ist der lokale Port der Server-Port und das Ziel schon `127.0.0.1:<Server-Port>`
(die automatische Verbindung des Servers), bleibt es gleich, obwohl der Visitor läuft.

### T1 — Rust meldet, ob ein laufender Visitor das Ziel stellt  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/tunnel.rs, apps/desktop/src-tauri/src/rdp_embedded/tofu.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @2f5431c4c 2026-12-02T13:45:50+01:00
Review: am Ende (Branch-Review)
Änderung: `ResolvedConnection` bekommt `via_visitor: bool` (serde `viaVisitor`), wahr genau dann, wenn
`resolve_connection` das Ziel einem Visitor des laufenden frpc zuordnet (STCP-Mapping mit `visitor_at`, oder
`literal_visitor`). Tests: Mapping und Literal mit `local_port == server_port` ergeben `via_visitor` und ein
unverändertes Ziel; STCP ohne Binding, HTTPS-Mapping und direkte Verbindung ergeben `false`. Die Test-Konstruktoren
in `rdp_embedded` tragen das Feld.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- tunnel::
Doku: keine (internes Feld der IPC-Antwort; docs/admin/ansible.html beschreibt das gewollte Verhalten schon)
Beweis: siehe Kopf
Dedup-Key: bug:desktop:ansible.ts:visitorMissing

### T2 — Ansible-Prüfung liest das Feld statt das Ziel zu vergleichen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/models/ansible.ts, apps/desktop/ui/src/lib/models/ansible.test.ts, changelog.d/kern-ansible-4.md, apps/desktop/ui/src/pages/Ansible.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @58c670a12 2026-12-02T13:56:12+01:00
Review: am Ende (Branch-Review)
Änderung: `ResolvedConnection.viaVisitor: boolean`; `visitorMissing` ist für eine STCP-Auflösung `!viaVisitor`
und bleibt für ein nicht aufgelöstes Loopback-Ziel am Visitor-Port eines aktiven STCP-Mappings wahr. Der Test aus dem
Beweis (lokaler Port = Server-Port, Visitor läuft → `false`) kommt dazu, die bestehenden Fälle bleiben.
Changelog-Fragment unter `### Fixed`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/ansible.test.ts src/pages/Ansible.test.ts src/lib/bridge/types.parity.test.ts
Doku: changelog.d/kern-ansible-4.md
Abhängt von: T1
Beweis: siehe Kopf
Dedup-Key: bug:desktop:ansible.ts:visitorMissing

## Entscheidungen
- Kevin 2026-12-02: diktiert, jetzt bauen, Nachrelease 0.48.2 (R-1926 einzeln, BUG mit Nutzerwirkung).
