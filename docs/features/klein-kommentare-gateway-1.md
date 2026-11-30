<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-kommentare-gateway-1

## Problem / Motivation
R-1880: In `apps/gateway/nginx.conf` steht der Warum-Kommentar zu den `$request_uri`-Guards der :8444-Plane
(nginx waehlt die Location nach der normalisierten URI, `proxy_pass` ohne URI-Teil leitet die URI aber unveraendert
weiter) erst am Webhook-Trigger. Dieselben Guards schuetzen schon `provision/activate`, die erste weiterleitende
Location mit Guard; dort fehlt die Begruendung.

## Ziel & Nicht-Ziele
Ziel: der Kommentar steht vor `provision/activate` und gilt ausdruecklich fuer alle Guards der Plane; der Kommentar am
Webhook verweist darauf. Nicht-Ziel: Direktiven, Regexe oder Verhalten aendern.

## Betroffene Komponenten & Dateien
`apps/gateway/nginx.conf` (nur Kommentare). Der Gateway-Container-Test liest die Datei und prueft die Guards.

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
Keine; Kommentare wandern, kein Wortlaut geht verloren.

## Risiken & Rollback
Kommentarzeilen in einer Sicherheitsdatei: der Diff darf nur `#`-Zeilen aendern (Gegenprobe im Review). Revert des Commits.

## Doku-Impact
Keine (interner Kommentar).

## Offene Fragen
Keine.
