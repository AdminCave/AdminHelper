<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-nachlese-8 — Nachlese: Nits aus ops-27 und den Kern-Zügen vom 2026-12-25

Roadmap: R-2594, R-2599 (Kevin 2026-12-25).

## Problem / Motivation

R-2594 (ops-27):

- `backup.sh`, `restore.sh`, `update.sh` und `diagnostics.sh` lesen die installierte Version aus der ersten Zeile
  `SERVER_IMAGE=` der `.env`. Compose nimmt bei doppelten Zeilen die letzte.
- `ops_lock_open` steht wortgleich in `backup.sh`, `restore.sh` und `update.sh`. Kein Test hält die Kopien gleich.
- `docs/admin/betrieb.html` (EN `operations.html`) nennt für die Versionsprüfung nur die `.env`; `restore.sh` nimmt zuerst
  die Umgebung.
- `changelog.d/ops-24.md` hat eine Zeile von 130 Zeichen.

R-2599 (Kern-Züge):

- `POST /api/users` und der Bootstrap lesen den neuen Benutzer nach dem Commit noch einmal. Löscht ihn jemand in der Zeit,
  antwortet der Server mit 500, obwohl der Benutzer angelegt und im Audit vermerkt ist.
- Der Healthcheck von frps rechnet die Lesefrist einmal je Runde; eine Runde kann sie dreimal ausschöpfen (Dashboard,
  Policy-Plugin, dessen Start).
- `scripts/vm/box_space.sh` endet ohne Hinweis, wenn sich `target/` nicht ganz löschen lässt.
- Kommentare in `release.yml`, `install_plan.go`, `ssh.rs`, `launcher.rs`; Tests, die etwas offen lassen: Fehlertext von
  `provision.Run`, Link an Stelle eines Workspace-Ordners, Grenze der Anonymisierung.

## Ziel und Nicht-Ziele

- Jeder Punkt ist behoben oder hier verworfen.
- Verworfen: Wer in den Installationsordner schreiben darf, kann die Sperrdatei zwischen Prüfung und Öffnen gegen eine FIFO
  tauschen; das Skript bleibt dann stehen, geschrieben wird nichts. Anhalten kann er es auch, indem er die Sperre hält.
- Schon erledigt: die Rust-Prüfung in `audit.yml` (ci-35).

## Betroffene Komponenten und Dateien

Server (`modules/users`), frps-Supervisor, `scripts/{backup,restore,update,diagnostics}.sh`, `scripts/vm/box_space.sh`, `release.yml` (nur ein
Kommentar), Agent, Desktop-Backend, Admin-Doku.

## Datenmodell, API, Migrationen

Keine. Die Antwort von `POST /api/users` behält ihre Form.

## Risiken und Rollback

Der Healthcheck meldet einen hängenden Supervisor um zwei Lesefristen später (Standard: 10 s). Rollback per Revert.

## Doku-Impact

`docs/admin/betrieb.html` DE+EN (Versionsprüfung, Healthcheck von frps), Changelog.
