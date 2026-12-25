<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-18 — Geräte-Identität bei Lesefehlern, HTTPS-Tunnel, RDP ohne H.264

Roadmap: R-2593, R-2600, R-2602 (Kevin 2026-12-25).

## Problem / Motivation

- R-2593: Das Zurücksetzen der Geräte-Identität und die Neuregistrierung behandeln einen Lesefehler des Schlüsselbunds wie
  ein Gerät ohne Identität.
- R-2600: Steht in den Domains eines HTTPS-Tunnels vorn ein leerer Eintrag (`,a.example.com`), öffnet der Desktop die
  gespeicherte Adresse der Verbindung statt der Domain des Tunnels. Der Server nimmt seit kern-frp-19 den ersten nicht
  leeren Eintrag.
- R-2602: Die RDP-Profile LAN und Breitband geben `/gfx:avc444` bzw. `/gfx:avc420` mit. FreeRDP lehnt beide beim Lesen der
  Optionen ab, wenn es ohne H.264 gebaut ist, und startet dann nicht. Das betrifft die Pakete von Ubuntu 24.04.

| Paket | `/buildconfig` | `/gfx:avc444`, `/gfx:avc420` | `/gfx:rfx` |
|---|---|---|---|
| Ubuntu 24.04, FreeRDP 2.11.5 und 3 | `WITH_GFX_H264=OFF` | Exit 24, kein Verbindungsversuch | angenommen |
| Debian 12, FreeRDP 2.11.7 | `WITH_GFX_H264=ON` | angenommen | angenommen |
| Debian 13, FreeRDP 3.15.0 | `WITH_GFX_H264=ON` | angenommen | angenommen |

## Ziel und Nicht-Ziele

- Scheitert das Lesen des Schlüsselbunds, enden Zurücksetzen und Neuregistrierung mit dieser Meldung, bevor etwas gelöscht
  oder ein Einmal-Token eingelöst wird.
- Der Desktop nimmt die erste nicht leere Domain eines HTTPS-Tunnels.
- LAN und Breitband nehmen RemoteFX (`/gfx:rfx`), wenn der Client ohne H.264 gebaut ist; sonst bleibt es bei AVC.
- Nicht: die Profile Auto und Niedrig, der eingebettete RDP-Client, Windows.

## Betroffene Komponenten und Dateien

Desktop-Backend (`enrollment.rs`, `tunnel.rs`, `connection/rdp.rs`), Entwickler-Doku.

## Trade-offs

Der Client wird nach seiner Bauart gefragt (`/buildconfig`), nicht nach seiner Version: Ob H.264 dabei ist, entscheidet
die Distribution. Nennt die Ausgabe nichts dazu, bleibt es beim heutigen Verhalten.

## Risiken und Rollback

Ein Schlüsselbund, der einen Eintrag nicht herausgibt, verhindert Zurücksetzen und Neuregistrierung. Ein dauerhaft
beschädigter Eintrag tut das nicht: Unter Windows liegen lange Werte in Teilen, und fehlt ein Teil oder ist der Kopf
unlesbar, meldet der Leser das als eigenen Fehler (`KeyringDamaged`); beide Wege gehen dann weiter wie bisher. Rollback per Revert, keine Daten ändern sich.

## Doku-Impact

`docs/developer/desktop.html` DE+EN (H.264 im RDP-Client des Systems), Changelog.
