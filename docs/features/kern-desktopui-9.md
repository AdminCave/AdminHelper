<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktopui-9 — Der Desktop lädt nur, was die Ansicht zeigt (R-2206, R-2083)

## Problem / Motivation

Die Tabs Verbindungen und Tunnel eines Servers laden die Listen aller Server und filtern im Client. Der
Ausnahme-Dialog lädt bei jedem Öffnen alle Objekte aller Server (bis zehn Seiten zu 1000), auch für eine Ausnahme auf
einem einzigen Objekt. Das Terminal passt sich bei jedem Zwischenschritt eines Ziehens neu an.

## Ziel und Nicht-Ziele

- `GET /api/connections` nimmt `server_id` wie `GET /api/frp/tunnels`; die beiden Tabs fragen damit.
- Der Ausnahme-Dialog lädt für enge Geltungen höchstens die Objekte des einen Servers, für weite (Check-Typ, Tag, Cluster,
  alle) erst, wenn die Geltung gewählt ist. Die Anzahl der übrigen weiten Geltungen steht erst nach der Auswahl da.
- `fit` läuft höchstens einmal je Bild.
- Nicht: Virtualisierung langer Listen (Kevin 2026-12-29).

## Lösung

Der Filter gilt nach der Rechteprüfung, er verengt nur. Der Verbindungs-Tab filtert zusätzlich im
Client nach, damit ein älterer Server, der den Parameter nicht kennt, keine fremden Einträge in den Tab bringt. Der
Tunnel-Tab filtert nicht nach; seine Route kannte `server_id` schon vorher.

## Datenmodell / API / Schnittstellen

`GET /api/connections?server_id=<id>` (optional, additiv); `X-Total-Count` zählt die gefilterte Menge.

## Risiken und Rollback

Neuer Desktop gegen alten Server: gleiches Verhalten wie heute. Rollback per Revert.

## Betroffene Komponenten

server (Route, OpenAPI-Snapshot), desktop-ui.
