<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-ca-20 — Dateimodus der Rotation, gemischte Testreihenfolge (R-2447, R-2448)

## Problem / Motivation

- R-2447: `rotation._replace` übergibt den Modus nur an `os.open`. Der umask des Prozesses verengt ihn: Unter 077
  entstehen die öffentlichen Zertifikate mit 0600 statt 0644. Die Tests pinnen deshalb umask 022.
- R-2448: Die lokalen Läufe mischen die Testreihenfolge mit `pytest-randomly` nur, wenn jemand es von Hand
  installiert hat. Der CA-Issuer nennt es nicht in `requirements-dev.txt`.

## Ziel und Nicht-Ziele

- `_replace` setzt den Modus mit `fchmod` auf dem offenen Deskriptor, bevor es schreibt.
- `apps/ca-issuer/requirements-dev.txt` nimmt `pytest-randomly` auf.
- Nicht: die Zertifikate des ersten Starts in `storage.py`. Sie entstehen mit dem umask des Containers (022).

## Risiken und Rollback

`run.sh` und der Schemathesis-Job installieren alle drei Dienste in ein Venv, dort mischt das Plugin auch Server und
Monitoring. Das lokale Venv trägt es schon lange, `schemathesis_determinism.sh` vergleicht je Test. Ein Lauf mit fester
Reihenfolge: `-p no:randomly`. Rollback per Revert.

## Doku-Impact

Keine Seite unter `docs/`; Changelog-Eintrag für den Dateimodus.
