<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktopui-1 — Testcode-Audit Desktop-UI, Teil 1 (R-2267, R-2269, R-2351, R-2352)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `ui-a` (`.ah-out/audit/tests/ui-a.md`, lokal). Nur Testcode unter
`apps/desktop/ui/src/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2267 (TUA-03):** `activateMonitoring`/`deactivateMonitoring` kommen in keinem Test echt vor (nur `vi.fn()` im
  Seiten-Mock); der 30-s-Takt, „kein doppelter Takt“, „Stopp beendet Takt und Nachlade-Timer“ sind ungeprüft.
- **R-2269 (TUA-05):** `types.parity.test.ts` („scans every serde type“) liest nur die oberste Ebene von `src-tauri/src`;
  14 serde-Typen in `connection/` und `rdp_embedded/` bleiben unsichtbar.
- **R-2351 (TUA-07):** Event-Namen (`listen`/`emit`), IPC-Argumentschlüssel und die WebSocket-Nachrichten des eingebetteten
  RDP sind nur handgepflegt; der Inventartest vergleicht nur Kommandonamen.
- **R-2352 (TUA-08):** `types.contract.test.ts` liest `enum` nie und vergleicht keine Pfade/Methoden der Wrapper mit
  `paths` der OpenAPI-Snapshots.

## Ziel & Nicht-Ziele
Ziel: jede Zeile hat einen Test, der an der benannten Eigenschaft rot wird (Gegenprobe je Task). Nicht-Ziele:
Produktcode ändern; die übrigen 20 Store-Funktionen aus TUA-03 (nur Takt und Nachlade-Timer).

## Zurückgestellt (Produktentscheidung oder Test erst mit der Korrektur)
- R-2265: Soll nach fehlgeschlagenem lokalen Laden (verweigern/nachfragen) entscheidet Kevin mit R-1968.
- R-2266: Soll nach fehlgeschlagenem `/status`-Poll (behalten oder leeren) entscheidet Kevin mit R-1975.
- R-2268: die Falltabelle ist für `host:port` zuerst rot (UIL-01); mit der Korrektur R-1972, dazu ein Rust-Teil.
- R-2353: Audit sagt „bis dahin nichts ändern“; die vier Tests werden mit R-2062, R-2189, R-2063 ersetzt.

## Betroffene Komponenten & Dateien
Komponente `desktop-ui`: neu `lib/stores/monitoring.lifecycle.test.ts` (T1), `lib/bridge/types.parity.test.ts` (T2),
`lib/bridge/ipc.inventory.test.ts` (T3), `lib/api/types.contract.test.ts` (T4).

## Trade-offs
- T1: eigene Testdatei statt `monitoring.test.ts` zu vergrößern; der Store ist ein Modul-Singleton, also Stopp im
  `afterEach` und Fake-Timer mit `finally`.
- T3: Rust-Quelltext per Ausdruck zu lesen ist spröde; Mindestzähler und ein Selbsttest mit erfundenem Namen sichern das.

## Risiken & Rollback
Nur Testcode; Rollback ist `git revert` der Task-Commits. Ein erweiterter Scanner (T2, T3) kann zuerst rot werden; echte
Abweichungen werden dann als Roadmap-Zeile gemeldet, nie durch Abschwächen des Tests versteckt.
