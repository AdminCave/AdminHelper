<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-23 — Zweite Box im Wochenlauf, Token über stdin (R-2521, R-2460)

## Problem / Motivation

- R-2521: Der Wochenlauf bestätigt einen roten GUI-Schritt auf einer zweiten Box. Ihr Baum kommt aus einem frischen
  Worktree, der den gitignorierten frpc-Sidecar unter `apps/desktop/src-tauri/binaries/` nicht hat. `vm.py` synct mit
  `--delete` und löscht damit den Sidecar, den `scripts/vm/bootstrap_linux.sh` auf der Box abgelegt hat. Der nächste
  `tauri build` scheitert, bevor der Test beginnt.
- R-2460: Fünf Test-Skripte geben dem Agent das Provision-Token noch als Argument. Der Agent warnt davor. Zwei
  Fehlertexte des Agents nennen selbst noch `--token` bzw. `--api-key`.

## Ziel und Nicht-Ziele

- `scripts/vm/rsync-exclude.txt` nimmt den Ordner des Sidecars aus. Die Box behält die Fassung ihres Bootstraps, deren
  Version und Prüfsumme dort festgelegt sind.
- Die fünf Skripte geben das Token über stdin. Ein Test prüft alle Aufrufe des Agents in `scripts/tests/`.
- Die Fehlertexte nennen `--token-stdin` und `--api-key-stdin`.
- Nicht: `--token` und `--api-key` entfernen. Beide bleiben als veraltete Flags gültig.

## Trade-offs

Alternative zu R-2521: den Sidecar in den zweiten Worktree kopieren. Das hilft nur diesem einen Aufrufer; jeder
Worktree ohne Sidecar löscht ihn sonst weiter auf der Box.

## Risiken und Rollback

Eine lange lebende Box behält nach einem frp-Bump den alten Sidecar, bis ihr Bootstrap wieder läuft. Boxen sind
kurzlebig. Rollback per Revert.

## Doku-Impact

Keine Seite unter `docs/` nennt die Fehlertexte. Changelog-Eintrag für die Fehlertexte.
