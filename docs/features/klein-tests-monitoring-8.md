<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-8 — Katalog-Testhelfer teilen (R-2397)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `monitoring-b` (TMB-18). Nur pytest-Testcode unter
`apps/monitoring/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2397 (TMB-18):** die Katalog-Tests definieren dieselben Helfer je Datei neu: `_status` 44, `_block` 36,
  `_found` 31, `_container` 34, `_unit` 24, `_bind` 25. Ein Vergleich der AST-Körper zeigt: `_unit` (19 Dateien),
  `_block` (16 + 7 Dateien) und `_bind` (18 Dateien, dazu `nextcloud` mit einem Docstring) sind in je einer Gruppe wortgleich. `_status`, `_found` und
  `_container` tragen dagegen Modulnamen, Konfig-Quellen und Container-Schemata der jeweiligen Datei und sind keine
  Kopien. Die vier abweichenden Bindungstests (`nextcloud_aio`, `adminhelper`, `db`, `jitsi`) unterscheiden sich im
  Rückgabewert und in der Signatur, sind also keine Fassungen desselben Tests.

## Ziel & Nicht-Ziele
Ziel: die drei wortgleichen Gruppen in ein gemeinsames Modul `apps/monitoring/tests/_catalog_helpers.py` ziehen
(`block`, `unit`, `bind`); jede Datei importiert es (`from ._catalog_helpers import …`, wie `_helpers.py`).
Nicht-Ziele: `_status`, `_found`, `_container` und die abweichenden `_block`-/`_unit`-/`_bind`-Fassungen (Rest
„bei Gelegenheit“, kein verfrühter Parameter-Baukasten, YAGNI); Produktcode; Testinhalt ändern.

## Betroffene Komponenten & Dateien
Komponente `monitoring`, nur `apps/monitoring/tests/`: neues `_catalog_helpers.py` mit `test_catalog_helpers.py` (T1);
die Katalog-Dateien der drei Gruppen (T2 bis T4).

## Trade-offs & Alternativen
Ein Test-Helfermodul statt `conftest`-Fixtures: die Helfer sind reine Fabriken, kein Zustand; `_helpers.py` zeigt
den Weg (relativer Import). `bind` bekommt Modul und `_found` als Argumente, die Datei behält einen Einzeiler
`_bind = partial(bind, MODULE, _found)`; ein Umbau aller Aufrufstellen wäre ein größerer Diff ohne Gewinn.

## Risiken & Rollback
Reiner Testumbau; ein Fehler zeigt sich sofort als roter Import oder Test. Jede Task ist einzeln zurücknehmbar.
Gegenprobe je Gruppe: den gemeinsamen Helfer mutieren, die Dateien der Gruppe werden rot, danach zurück.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
