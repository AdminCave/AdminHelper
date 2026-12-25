<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-9 — Test-Luecken Monitoring (R-2505, R-2507)

## Problem / Motivation

- R-2505: Die Fixture `start` in `tests/test_template_overrides.py` faehrt den Lifespan; beim Stopp schliesst
  `drain_alerts` den echten `_alert_pool`. Fuer den Rest des pytest-Prozesses nimmt er keine Alarme mehr an.
- R-2507: `load_mutings` (viele Zeitpunkte auf einmal) hat keinen Paritaetstest gegen `load_muting` mit
  Ausnahmen, die an Bedingungen und Tags haengen.

## Ziel und Nicht-Ziele

Nur Tests. Kein Produktcode, kein sichtbares Verhalten, keine API.

## Doku-Impact

Keine.

## Risiken und Rollback

Reiner Testcode; Rollback per Revert.
