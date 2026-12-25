<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-14 — Server-Test ohne fremde Warnungen

## Problem
- **R-2535:** `test_a_private_key_file_is_used_without_a_warning` (`apps/server/tests/test_secret_key_file.py`) sammelt
  die WARNING aller Logger. Eine Resolver-Warnung aus `app.core.middleware` (Hintergrund-Aufloesung) fiel in einem
  CI-Lauf hinein und machte ihn rot. Dieselbe Abfrage steht an zwei weiteren Stellen der Datei.

## Ziel
Die Tests der Datei pruefen nur die Warnungen von `adminhelper.config`. Kein Produktcode.

## Doku-Impact
Keine (nur Test).

## Risiken
Keine: die gepruefte Meldung kommt aus `adminhelper.config`.
