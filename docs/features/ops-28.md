<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-28 — Datenbank-Restore in einer Transaktion, Paket-Download in der CI mit Frist

Roadmap R-2619, R-2631.

## Problem
- **R-2619:** `scripts/pg-restore.sh` löscht mit `--clean` zuerst die vorhandenen Tabellen. Bricht `pg_restore` danach
  ab, etwa an einem abgeschnittenen Dump, sind die vorherigen Daten weg.
- **R-2631:** Der CI-Job `pkg-repo` lädt seine Pakete mit `apt-get install` ohne Frist. Ein Spiegel, der hängt, hält den
  Job bis zu dessen Grenze von 20 Minuten auf und kostet den Platz in der Merge Queue.

## Ziel
`pg-restore.sh` spielt den Dump ganz ein oder lässt die Datenbank, wie sie war. Der Job `pkg-repo` wiederholt einen
hängenden Download. Nicht-Ziel: `restore.sh` (liest jeden Dump schon vor der Rückfrage ganz durch), `release.yml`.

## Komponenten
`scripts/pg-restore.sh`, `scripts/tests/pg_restore_test.sh`, `.github/workflows/ci.yml`, Betriebsdoku DE und EN.
Keine API, keine Migration.

## Entscheidungen
- `pg_restore --single-transaction`: Es schließt `--exit-on-error` ein. Bisher lief ein Restore nach einem Fehler weiter
  und endete mit einem Fehler; jetzt endet er am ersten und ändert nichts.
- Der Job nutzt `.github/scripts/apt_cache.sh install`: Nur der Download hat eine Frist, `dpkg` wird nie beendet. Einen
  Cache der Archive bekommt der Job nicht, es sind wenige Pakete.

## Risiken und Rollback
Die Tabellen sind während des ganzen Restores gesperrt; die Dienste warten so lange. Rollback: Revert der Commits.

## Doku-Impact
`docs/admin/betrieb.html` und `docs/en/admin/operations.html`: ein Satz zu `pg-restore.sh`. CHANGELOG-Fragment.

## Offene Fragen
Keine.
