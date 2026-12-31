<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ui-desktop-9: Terminal-Eingabe als roher IPC-Body

## Problem (R-2190)
`terminalWrite` (`apps/desktop/ui/src/lib/bridge/index.ts`) macht aus den getippten Bytes ein JSON-Zahlenarray
(`Array.from`). Ein eingefügter Text kostet so mehrere Zeichen IPC je Byte.

## Ziel und Nicht-Ziele
`terminal_write` bekommt die Bytes als rohen Body, die Sitzungs-Id im Header `terminal-id`. Kein verändertes
Verhalten. `terminal_broadcast` und die übrigen Befehle bleiben, wie sie sind.

## Befund zum Wire-Format (Tauri 2.12.6, Quelltext des Crates)
- `invoke(cmd, <Uint8Array>, { headers })` sendet über das Custom-Protocol `application/octet-stream`; im Befehl
  ist das `InvokeBody::Raw` (`scripts/process-ipc-message-fn.js`, `src/ipc/protocol.rs`).
- Scheitert das Custom-Protocol, geht die ganze Nachricht als JSON über `postMessage` (`scripts/ipc-protocol.js`);
  die Bytes kommen dann als Zahlenarray in `InvokeBody::Json` an. Der Befehl muss beides annehmen.
- Header reichen beide Wege weiter, wenn sie ein einfaches Objekt sind.

## Dateien
`commands.rs`, `commands/tests.rs`, `bridge/index.ts`, `bridge/invoke.test.ts`, `docs/developer/desktop.html` (DE+EN).

## Risiken und Rollback
Ein Fehler hier nimmt dem Terminal die Eingabe. jsdom und `cargo test` sehen den echten IPC-Weg nicht; das zeigen
die Desktop-Journeys im Sammellauf. Rollback: die zwei Commits zurücknehmen.

## Offene Fragen
Keine.
