# Server-Tests: Portwahl der Policy-Tests (klein-tests-server-15)

## Problem
- R-2589: `test_a_new_copy_that_takes_the_port_of_the_plugin_moves_it` war in der main-CI einmal rot (Run 51802173955).
  `_free_ports` wählt die zwei Ports aus dem ephemeren Bereich des Kernels; bis das Plugin auf `port + 1` neu startet,
  kann ein ausgehender Verbindungsaufbau diesen Port als Quellport belegt haben. Vermutung, am Job-Log nicht sichtbar.

## Ziel & Nicht-Ziele
`_free_ports` wählt unterhalb des ephemeren Bereichs. `_free_port` in `test_frps_supervisor.py` bleibt: die Datei
ändern offene Branches, und der rote Test nutzt sie nicht.

## Doku-Impact
Keine (nur Tests).

## Risiken & Rollback
Gering; Revert des Commits.
