<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-17 — RDP mit FreeRDP 2, RDP-Journey, Geräte-Identität, Schlüsselbund (R-2571, R-2570, R-2595, R-2591)

## Problem / Motivation

- R-2571: Der Desktop übergibt das Tastaturlayout als `/kbd:layout:…,lang:…`. Das versteht nur FreeRDP 3. FreeRDP 2
  (`xfreerdp`, etwa in Debian 12 und Ubuntu 24.04) bricht damit ab, eine RDP-Verbindung startet nie.
- R-2570: Die Journeys prüfen die RDP-Verbindung an Log-Zeilen, die schon die Erreichbarkeitsprobe der App auslöst.
  Der Fehler aus R-2571 blieb deshalb unbemerkt.
- R-2595: Zwei Randfälle: Adressen mit nur einem Schrägstrich in der Anzeige, und eine Geräte-Identität, der das
  CA-Zertifikat fehlt.
- R-2591: Ohne Secret Service geht unter Linux kein Aufruf eines Server-Workspace durch. Das bleibt so (Kevin
  2026-12-25), steht aber nirgends in der Doku.

## Ziel und Nicht-Ziele

- FreeRDP 2 bekommt `/kbd:0x…` und `/kbd-lang:0x…`. Beide Optionen kennt jede 2.x-Version ab 2.0.0
  ([cmdline.h 2.0.0](https://github.com/FreeRDP/FreeRDP/blob/2.0.0/client/common/cmdline.h)); FreeRDP 3 behält die neue Form.
- Lässt sich die Version nicht lesen, bleibt es ohne RD-Gateway bei der Form von FreeRDP 3, wie bisher.
- Die Journeys zählen den Sitzungs-Client der App, erkennbar an einem eigenen Clientnamen im Log von xrdp.
- Nicht: ein Betrieb der Server-Workspaces ohne Secret Service.

## Betroffene Komponenten und Dateien

Desktop-Backend (`connection/rdp.rs`, `enrollment.rs`), Desktop-UI (`models/connection.ts`), Journeys
(`scripts/tests/desktop_e2e_connect*.sh`, zwei Specs), Doku.

## Risiken und Rollback

`xfreerdp --version` läuft jetzt vor jedem Start eines Clients, der nur `xfreerdp` heißt. Rollback per Revert.

## Doku-Impact

`docs/admin/benutzer.html`, `docs/admin/troubleshooting.html`, `docs/developer/desktop.html`, je DE und EN; Changelog.
