<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-gateway-5 — Zugriffslog, Namensauflösung, Zertifikatswechsel (R-2577, R-2578, R-2596)

## Problem / Motivation

- R-2578: Die Maske des Zugriffslogs rechnet mit einer wohlgeformten Anfragezeile.
- R-2577: Nur das Gateway hält die Namen der Compose-Dienste in Dockers DNS (`dns_opt: ["ndots:1"]`).
- R-2596: Kein Test hält fest, dass die Prüfsumme der Zertifikate vor dem Start von nginx entsteht.

## Ziel und Nicht-Ziele

- Von einer Anfragezeile, die nginx verwirft (`$uri` leer), bleibt im Zugriffslog nur die Methode.
- `db-init` und `pg-backup` lösen interne Namen nur in Dockers DNS auf. Beide haben kein externes Ziel.
- `server`, `scheduler` und `monitoring`: offene Frage, siehe unten.
- Nicht: Dienste, die keine anderen Dienste ansprechen oder nur in internen Netzen liegen.

## Messung zu R-2577

Container in einem eigenen Netz, DNS des Hosts durch einen Mitschreiber ersetzt, Dienst `stopped` nicht gestartet:

| Optionen | Anfrage an das DNS des Hosts |
|---|---|
| keine | `stopped` |
| `ndots:1` | keine |
| `ndots:1`, Host mit Suchdomäne | `stopped.<Suchdomäne>` |
| `ndots:1` und `dns_search: .` | keine |

Namen mit Punkt lösen in jedem Fall auf. Kurze Namen externer Ziele (`nas`, `mail`) lösen mit beiden Optionen nicht
mehr auf.

## Risiken und Rollback

Eine verworfene Anfragezeile steht nicht mehr im Zugriffslog; Status und Adresse bleiben. Rollback per Revert.

## Doku-Impact

`docs/developer/index.html` DE und EN (Gateway-Betrieb); Changelog.

## Offene Fragen

- Sollen `server`, `scheduler` und `monitoring` beide Optionen bekommen? Dann brauchen Monitoring-Checks, Mailserver und
  andere externe Ziele einen vollen Namen oder eine Adresse. Empfehlung: nein, kurze Namen im eigenen Netz sind üblich.
