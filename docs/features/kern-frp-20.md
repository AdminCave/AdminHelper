<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-20 — frps-Supervisor und seine Tests in Teile zerlegt (R-0730)

## Problem / Motivation

`apps/frps/frps-supervisor.sh` hat 1149 Zeilen, `apps/server/tests/test_frps_supervisor.py` 2848. Beides ist schwer zu
überblicken; wer eine Prüfung ändert, liest Prozesssteuerung, Status und Dashboard mit.

## Ziel und Nicht-Ziele

- Der Supervisor bleibt POSIX-sh mit demselben Aufruf und Verhalten. Seine Funktionen liegen nach Aufgabe in vier
  gesourcten Dateien unter `apps/frps/frps-supervisor/`; das Hauptskript behält Beschreibung, Einstellungen,
  Startprüfungen und die Schleife.
- Die Tests liegen nach Aspekt in eigenen Dateien, der Teststand (`Box`, Stubs, Zertifikate) in einem Hilfsmodul.
- Nicht: Python, neues Verhalten, geänderte Funktionen oder Tests.

## Lösung

Das Hauptskript sourct die Teile aus dem Ordner neben sich (`$(dirname "$0")/frps-supervisor/`); so stimmt der Pfad im Baum und
im Image. Fehlt ein Teil, endet es sofort mit Fehler. Funktionen wandern unverändert; ein Vergleich der sortierten Zeilen
vorher und nachher belegt es, ebenso Zahl und Namen der Tests.

## Risiken und Rollback

- Ein Teil fehlt im Image: Der `.dockerignore`-Test und die Image-Tests fangen es.
- Der CI-Schritt shellcheck prüft bisher nur das Hauptskript; er bekommt die Teile dazu.
- Rollback per Revert.

## Betroffene Komponenten

server (Tests), frps-Image, CI (`ci.yml`, `run.sh`: shellcheck). Doku: keine, die Nutzer-Doku nennt keine Dateien.
