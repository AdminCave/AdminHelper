<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-2 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-desktopui-2 · Review: pro Task
Spec: docs/features/klein-tests-desktopui-2.md (Roadmap R-2355, R-2356, R-2357, R-2358, R-2415, R-2416, R-2417)
Heavy: none — nur jsdom-Tests und ein Kommentar, kein Stack-, Gateway- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2355: Zeitstempel mit Offset an den Aufrufern  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitoring.test.ts, apps/desktop/ui/src/lib/models/maintenance.test.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e821241ef 2026-12-14T08:16:17+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-11 · Dedup-Key: ref:desktop-ui:monitoring.test.ts:testaudit-2026-12-09-tua-11
Änderung: Falltabelle (ohne Zone, `Z`, `+00:00`, `+0200`, Bruchteile, leer, Unsinn) für `formatCheckTime` mit `TZ=Europe/Berlin`, dazu je ein Offset-Fall für die Aufrufer in `maintenance.ts` und `monitorExceptions.ts`. Gegenprobe: `withZone` hängt immer `Z` an → rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- monitoring.test.ts maintenance.test.ts monitorExceptions.test.ts
Doku: keine (Tests)

### T2 — R-2356: globale Frist 30 s, Settle-Helfer  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/vitest.setup.ts, apps/desktop/ui/vitest.config.ts, apps/desktop/ui/src/lib/stores/terminals.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @f15b5f6ff 2026-12-14T08:28:59+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-12 · Dedup-Key: ref:desktop-ui:connections.test.ts:testaudit-2026-12-09-tua-12
Änderung: `configure({ asyncUtilTimeout: 30_000 })` in `vitest.setup.ts`, `testTimeout` in `vitest.config.ts` passend (Kommentar: Regel testing.md), der Settle-Helfer in `terminals.test.ts` wartet per `vi.waitFor` auf die Wirkung. Gegenprobe: ein `waitFor` auf eine nie erfüllte Bedingung wartet nachweislich länger als 1 s (Probe-Datei, nicht committet).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- 
Doku: keine (Tests)

### T3 — R-2357: Sitzungs-Invariante am Verhalten  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/session.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @5e93112c5 2026-12-14T08:40:05+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-14 · Dedup-Key: ref:desktop-ui:session.test.ts:testaudit-2026-12-09-tua-14
Änderung: Neuer Test: `hydrate()` im Server-Modus ohne Anmeldung ruft über die Bridge nur `workspaceContext` und `loadSettings` auf (aufzeichnender Proxy), `session` bleibt null; der Namenstest bleibt. Gegenprobe: `hydrate` ruft `bridge.fetchConnectionsJwt` → rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- session.test.ts
Doku: keine (Tests)

### T4 — R-2358: Fake-Timer und Singleton-Zustand  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/stores/connectFlow.test.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @8237bbe89 2026-12-14T08:50:05+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-15 · Dedup-Key: ref:desktop-ui:connectflow.test.ts:testaudit-2026-12-09-tua-15
Änderung: `afterEach(() => vi.useRealTimers())` im Block `markRdpError race guard` (die Aufrufe im Testkörper entfallen); der Test „server list signal“ stellt seinen Ausgangszustand her (fehlgeschlagenes `loadServers` vorweg) statt ihn anzunehmen. Gegenprobe: `-t` auf den Test allein und die Datei mit `--sequence.shuffle` laufen grün; eine fehlschlagende Assertion im ersten Test lässt den zweiten grün.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- connectFlow.test.ts monitoring.test.ts
Doku: keine (Tests)

### T5 — R-2415: tokens.test.ts ohne Mockup-Baum, mit Mindestzähler  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/styles/tokens.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @3776c3e7c 2026-12-14T08:55:55+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-16 · Dedup-Key: ref:desktop-ui:tokens.test.ts:testaudit-2026-12-09-tua-16
Änderung: Deklarationen nur aus Produktdateien außerhalb von `mockups/` sammeln, Mockup-Nutzungen gegen beide Mengen prüfen, `used.size` über einer Untergrenze; Selbsttest mit erfundener Eigenschaft. Gegenprobe: eine nur im Mockup deklarierte Eigenschaft in einer Produktkomponente → rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- tokens.test.ts
Doku: keine (Tests)

### T6 — R-2417: Platzhalter-Adressen nach RFC 5737  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/ServerConnectionModal.test.ts, apps/desktop/ui/src/lib/models/frpTunnel.test.ts, apps/desktop/ui/src/lib/models/connection.test.ts, apps/desktop/ui/src/lib/api/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7f869962c 2026-12-14T09:00:49+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-19 · Dedup-Key: ref:desktop-ui:connection.test.ts:testaudit-2026-12-09-tua-19
Änderung: `1.2.3.4` und `10.0.0.x` durch 192.0.2.x ersetzen (gleiche Werte je Datei einheitlich). Gegenprobe: Grep über `src/` nach den alten Werten leer; Tests grün.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- ServerConnectionModal.test.ts frpTunnel.test.ts connection.test.ts api/monitoring.test.ts
Doku: keine (Tests)

### T7 — R-2416: Kommentar zu CHECK_SHARED  [x]
Komponente: scripts · Dateien: apps/desktop/ui/scripts/sync-from-web.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @06fc850aa 2026-12-14T09:05:58+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T7.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TUA-18 · Dedup-Key: ref:desktop-ui:sync-from-web.sh:testaudit-2026-12-09-tua-18
Änderung: Der Kommentar vor `CHECK_SHARED` nennt, dass `types.contract.test.ts` in Web und Desktop dieselben drei Typen feldweise gegen den Server-Snapshot hält und die Liste bewusst nicht wächst. Nur Kommentar, kein Verhalten.
Verify: bash scripts/dev/verify.sh scripts --strict -- sync_check_test
Doku: keine (Tests)

### T8 — R-2356: Frist auch fuer vi.waitFor  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/vitest.setup.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7e36cc3e3 2026-12-14T09:34:12+01:00
Review: approve (.ah-out/review/klein-tests-desktopui-2/T8.verdict.json)
Beweis: Abschlusspruefung 2026-12-14: `asyncUtilTimeout` wirkt nur auf testing-library; `vi.waitFor` behaelt 1 s (vitest `timeout = 1e3`), 65 von 66 Stellen unter `src/` ohne Frist, darunter die sechs in `connectFlow.test.ts` (TUA-12)
Aenderung: `vitest.setup.ts` setzt fuer `vi.waitFor` ohne eigene Frist 30 s (Optionsobjekt oder Zahl bleiben gueltig); Kommentar nennt beide Wege. Gegenprobe: ein `vi.waitFor` auf eine erst nach 1,5 s erfuellte Bedingung besteht (Probe-Datei, nicht committet); ohne die Zeile in `vitest.setup.ts` rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- connectFlow.test.ts terminals.test.ts
Doku: keine (Tests)

## Entscheidungen
- 2026-12-14 (Session): R-2354 → kern-desktopui-3 (Tests zu UIL-03..06 mit den Produktkorrekturen R-2058..R-2061); R-2074, R-2190 → klein-nachlese-32 (E2E braucht Display, IPC-Vertrag ist Kevins Bereich).
