<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-gateway-6 — Der Stack-Test belegt, dass das Gateway neues TLS-Material selbst lädt (R-2374)

## Problem / Motivation

Seit R-2238 vergleicht das Gateway alle 60 s eine Prüfsumme seines TLS-Materials und lädt nginx neu. Der Rotationstest
startet den Container aber von Hand neu. Fiele die Schleife aus, bliebe jeder Test grün, und ein laufendes Gateway
zeigte sein Zertifikat bis zum Ablauf.

## Ziel und Nicht-Ziele

- Nach `rotate-intermediates` und dem Neustart des `ca-issuer` wartet der Test, bis das Gateway ein Leaf des neuen
  Zwischenzertifikats zeigt, ohne es neu zu starten, und belegt am `StartedAt`, dass der Container derselbe Lauf ist.
- Nicht: Änderungen an Gateway oder Issuer; der Neustart des `ca-issuer` bleibt, er stellt das Material neu aus.

## Lösung

`ca_rotation` ersetzt `restart gateway` durch das Warten auf den Aussteller des gezeigten Leafs. Die Frist ist
zwei Prüfintervalle plus Reserve (150 s). Alle folgenden Prüfungen laufen danach gegen das neu geladene Gateway.

## Risiken und Rollback

Der Test dauert bis zu einer Minute länger. Rollback per Revert.

## Betroffene Komponenten

scripts (Stack-Test). Doku: keine, kein sichtbares Verhalten.
