<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-15 — Sammellauf: Infra-Marker und Fehlercode-Abkürzung enger

Zug aus R-1816 (REF, Harness-Pfad auf Kevins Wort).

## Problem / Motivation

Der Sammellauf (`scripts/tests/heavy.sh`) stuft einen roten Schritt an zwei Stellen milder ein, als er sollte:

1. `infra_marker` (`scripts/tests/heavy.sh:270`) liest jede Zeile des Teil-Logs, auch die Ausgabe der Tests. Eine
   Zeile `Error response from daemon: … no space left on device` aus der Ausgabe eines einzelnen Tests macht den
   ganzen Teil `UNVERIFIED` statt `FAIL`.
2. `error_code` (`scripts/tests/heavy.sh:894`) nimmt jeden Node-Code `ERR_*` als Signatur. Hat die Gegenprobe eines
   Schritts mit diesem Code `extern` ergeben, gilt jeder spätere Kandidat mit demselben Code ohne eigene Box als
   `extern` (R-1127). Generische Codes wie `ERR_MODULE_NOT_FOUND` oder `ERR_INVALID_ARG_TYPE` können so eine zweite
   Regression verdecken.

## Ziel & Nicht-Ziele

Ziel:
- Eine volle Box zählt nur, wenn ihre Spur außerhalb jedes Schritt-Blocks steht (Ausgabe der Wrapper) oder in
  mindestens zwei Schritt-Blöcken (`### <Schritt>`, die Kopfzeile von `run.sh`). Eine volle Platte lässt jeden
  späteren Schritt scheitern; eine Fixture steht in einem Test.
- `error_code` nimmt nur noch `UND_ERR_*` und die Netz-Codes von Node (`ERR_SOCKET_*`, `ERR_TLS_*`, `ERR_SSL_*`,
  `ERR_HTTP_*`, `ERR_HTTP2_*`) als Signatur (Kevin 2026-11-28).

Nicht-Ziele:
- Die übrigen Muster von `infra_marker` (vm.py-Gründe, Wrapper-Ablehnungen) bleiben, sie sind schon am Präfix
  verankert.
- errno-Codes (`ECONNREFUSED` …) bleiben ohne Signatur, wie heute.

## Betroffene Komponenten & Dateien

`scripts/tests/heavy.sh` (`infra_marker`, `error_code`), `scripts/tests/heavy_test.sh` (Fälle zu R-1284 und R-1127).

## Datenmodell / API / Migrationen

Keine.

## Externe Integrationen

Keine. Die Node-Fehlercodes stehen unter https://nodejs.org/api/errors.html#nodejs-error-codes.

## Trade-offs & Alternativen

- **Zwei Schritt-Blöcke statt Einrückung:** `run.sh` gibt die Ausgabe der Schritte ungefiltert weiter; Einrückung
  oder Spaltenanfang unterscheiden Test und Docker nicht. Die Kopfzeile `### ` setzt `run.sh` selbst. Restrisiko:
  Füllt sich die Platte erst im letzten Schritt, steht die Spur nur in einem Block; der Schritt wird ein
  FAIL-Kandidat und geht in die Wiederholung und die Gegenprobe auf einer zweiten Box. Das ist die strengere
  Richtung.
- **Positivliste statt Negativliste für Codes:** Eine Negativliste generischer Codes wächst mit jeder Node-Version;
  die Positivliste nennt nur, was eine Störung außerhalb des Codes anzeigt.

## Risiken & Rollback

Ein Lauf, der heute `UNVERIFIED` oder `extern` ergäbe, kann `FAIL` oder `reg` werden; das ist der Zweck. Rollback:
`git revert` des Task-Commits.

## Doku-Impact

Keine (interne Einstufung des Sammellaufs; der Report-Aufbau bleibt).

## Offene Fragen

Keine. Kevin hat die Zeile am 2026-11-27 angenommen und Punkt 2 am 2026-11-28 eingeengt.
