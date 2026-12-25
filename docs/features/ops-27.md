<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-27 — Betriebsskripte: Nachlese zu Restore, Sperre und Meldungen

Roadmap R-2528, R-2536, R-2537, R-2538, R-2539, R-2542, R-2544.

## Problem
- **R-2538:** `restore.sh` prüft die Version, bevor feststeht, welche `.env` gilt. Fehlt `.env`, steht aber schon ein
  Datenbank-Volume, vergleicht es das Backup mit dessen eigener `env.new` und meldet Gleichstand; Compose startet
  danach ohne diese Datei.
- **R-2536:** `semver()` prüft zeilenweise und gibt die ganze Eingabe aus. Beide Aufrufer liefern heute eine Zeile.
- **R-2537:** `stage_base_ok` prüft nur das Verzeichnis selbst, nicht die Ordner darüber. Der Rückfall auf `TMPDIR`
  läuft ohne Prüfung.
- **R-2539:** Der Test w4 sucht `^Fortfahren`; unter `--yes` steht die Frage nie da, der Test kann nicht fallen.
  Spec und Ledger zu ops-22 nennen `pg_restore -l`, gebaut ist `pg_restore -f /dev/null`.
- **R-2542:** Sperrdatei und Zielordner von `--keep` werden nach der Prüfung über ihren Namen erneut geöffnet.
- **R-2544:** `backup_count` zählt fremde Archive mit, `--keep` nicht. `.adminhelper-ops.lock` fehlt in `.gitignore`.
  `restore.sh` legt die Sperrdatei auch in einem Ordner an, der keine Installation ist.
- **R-2528:** Meldungen und Doku zum Agent-Repo und zu `.shipped-paths` stimmen nicht genau; ein Fehler von
  `docker compose ps` oder `docker inspect` beendet `update.sh` ohne Meldung.

## Ziel
Die Versionsprüfung vergleicht mit der Datei, die Compose liest. Prüfung und Zugriff treffen dasselbe Objekt.
Meldungen sagen, was geschieht. Nicht-Ziel: neue Optionen, ein anderes Backup-Format.

## Komponenten
`scripts/restore.sh`, `scripts/backup.sh`, `scripts/update.sh`, `scripts/diagnostics.sh`, ihre Tests unter
`scripts/tests/`, `.gitignore`, Doku. `scripts/uninstall.sh` meldet Fehler von `docker ps` und `docker inspect` schon
(seit ops-24) und bleibt. Keine API, keine Migration.

## Entscheidungen
- Ein Staging-Ordner zählt nur, wenn auch jeder Ordner darüber dem Aufrufer oder root gehört und für andere nicht
  beschreibbar ist (oder das Sticky-Bit trägt). Fällt `TMPDIR` durch, bricht `restore.sh` ab und nennt `AH_STAGE_DIR`.
- Ein Release ohne `.shipped-paths` lässt die ältere Liste stehen. Das bleibt so: eine veraltete Liste behält höchstens
  ein Skript zu viel, ohne Liste löschte das nächste Update eigene Skripte. Der Kommentar sagt es.

## Risiken und Rollback
`restore.sh` bricht jetzt ab, wo ein Ordner über dem `TMPDIR` fremd beschreibbar ist; `AH_STAGE_DIR` ist der Ausweg.
Rollback: Revert des Merges.

## Doku-Impact
Agent-Verteilung (Meldung von `agent-install.sh`) und Betrieb (Staging beim Restore), DE und EN, Changelog.

## Offene Fragen
Keine.
