<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-19 — Go-Stufe des frps-Images, erster Hostname eines Tunnels (R-2573, R-2587)

## Problem / Motivation

- R-2573: Die Build-Stufe des frps-Images nutzt Go 1.27.4. Aktuell ist 1.27.5, mit dem CI und Release schon bauen.
- R-2587: Die automatische Verbindung eines HTTPS-Tunnels nimmt den ersten Eintrag der Hostnamen-Liste, auch einen
  leeren. Mit `,app.example` entsteht keine Verbindung, obwohl frpc den Tunnel unter `app.example` anmeldet.

## Ziel und Nicht-Ziele

- `golang:1.27.5-alpine` mit Digest.
- `_first_domain` nimmt den ersten nicht leeren Eintrag, wie der Generator von `frpc.toml`.
- Nicht: `toolchain` in `apps/agent/go.mod` und die Test-VMs. Beide sind Untergrenzen, kein Artefakt entsteht mit ihnen.

## Risiken und Rollback

Ein Patch-Release von Go; die Image-Tests bauen das Image. Rollback per Revert.

## Doku-Impact

Keine Seite unter `docs/`; Changelog.
