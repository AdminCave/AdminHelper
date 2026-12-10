<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-1 — Testcode-Audit Desktop-UI, Teil 1 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-desktopui-1 · Review: pro Task
Spec: docs/features/klein-tests-desktopui-1.md (Roadmap R-2267, R-2269, R-2351, R-2352)
Heavy: none — nur UI-Testcode unter apps/desktop/ui, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2267 — Monitoring-Takt: 30 s, nicht doppelt, Stopp schweigt  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/monitoring.lifecycle.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @6cc6e7011 2026-12-10T08:06:03+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-1/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-03 · Dedup-Key: bug:desktop-ui:monitoring.test.ts:testaudit-2026-12-09-tua-03
Änderung: Neue Testdatei mit Fake-Timern gegen den echten Store (API gemockt): Start lädt einmal und nach 30 s erneut, ein zweiter Start verdoppelt den Takt nicht, `deactivateMonitoring` beendet Takt und den Nachlade-Timer von `runCheck` (2 s). Gegenprobe: Intervall-Clear, Stopp und `clearTimeout` einzeln entfernen macht je einen Test rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/monitoring.lifecycle.test.ts
Doku: keine (nur Tests)

### T2 — R-2269 — Paritätsscan liest alle Ebenen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.parity.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @0d52aaf96 2026-12-10T08:26:14+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-1/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-05 · Dedup-Key: bug:desktop-ui:types.parity.test.ts:testaudit-2026-12-09-tua-05
Änderung: Der Scan von „every serde type under src-tauri“ geht rekursiv und erfasst auch `pub(crate)`; jeder Typ, der nicht über die Bridge geht, steht mit Begründung in `NOT_ON_THE_BRIDGE`; die über die Bridge gehenden Typen aus `connection/` und `rdp_embedded/` kommen in den Feldvergleich. Selbsttest des Scanners mit Beispielbaum. Echte Abweichungen (`SessionEntry`) werden Roadmap-Zeilen, nie abgeschwächt. Gegenprobe: ein Typ in einem Unterverzeichnis ohne Eintrag macht den Scan rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/bridge/types.parity.test.ts
Doku: keine (nur Tests)

### T3 — R-2351 — Event-Namen, Argumente und WebSocket-Nachrichten gegen Rust  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/ipc.inventory.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e4fdfd448 2026-12-10T08:49:30+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-1/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-07 · Dedup-Key: ref:desktop-ui:ipc.inventory.test.ts:testaudit-2026-12-09-tua-07
Änderung: Der Inventartest prüft zusätzlich: jedes `listen('x')` hat ein `emit` in Rust und umgekehrt (Mindestzähler 14); die `t`-Varianten von `ClientMessage` in `frame_ws.rs` gegen die der UI; die Argumentschlüssel je `invoke` gegen die Parameter des `#[tauri::command]` (camelCase). Selbsttest: ein erfundener Name wird gemeldet. Gegenprobe: umbenannter Event-Name, Parameter und `t`-Variante machen je einen Test rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/bridge/ipc.inventory.test.ts
Doku: keine (nur Tests)

### T4 — R-2352 — HTTP-Pfade, Methoden und Enum-Werte gegen die OpenAPI-Snapshots  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.contract.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @348734a99 2026-12-10T09:03:06+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-1/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-08 · Dedup-Key: ref:desktop-ui:types.contract.test.ts:testaudit-2026-12-09-tua-08
Änderung: Der Vertragstest liest `(Methode, Pfad)` der Wrapper aus `lib/api/*.ts` und verlangt jeden in `paths` der Snapshots (`${id}` zu `{id}` normalisiert); Literal-Unions werden mit `enum` des Servers verglichen. Selbsttest wie die vorhandenen Drift-Regeln. Gegenprobe: ein umbenannter Pfad und ein Enum-Wert weniger machen je einen Test rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/api/types.contract.test.ts
Doku: keine (nur Tests)

## Entscheidungen
- Zurückgestellt bis zur Produktentscheidung bzw. -korrektur: R-2265 (R-1968), R-2266 (R-1975), R-2268 (R-1972), R-2353 (R-2062).
