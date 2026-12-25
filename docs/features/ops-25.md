<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-25 — Betriebsskripte: Sperre gegen parallele Läufe, Backups begrenzen

Roadmap: R-2098 (BUG), R-2229 (FEAT). Quelle: Projekt-Audit 2026-12-09 (OPS-06, OPS-25).

## Problem
- **R-2098:** `update.sh`, `backup.sh` und `restore.sh` prüfen nicht, ob gerade ein anderer dieser Läufe im selben
  Installationsverzeichnis arbeitet. Ein Backup während eines Updates sichert einen halben Stand, ein Restore während
  eines Backups packt Daten, die gerade ersetzt werden, zwei Updates tauschen dieselben Dateien.
- **R-2229:** Jedes Update legt über `backup.sh` ein Vollbackup in `backups/` an; nichts begrenzt deren Zahl. Kevin
  2026-12-22: kein automatisches Löschen, nur ein Hinweis im Update und `backup.sh --keep N`.

## Ziel
- Eine Sperrdatei im Installationsverzeichnis (`flock`, nicht blockierend): ein zweiter Lauf bricht sofort ab, ohne
  etwas zu ändern, und nennt den Grund. Ein Lauf, den ein anderer startet (`update.sh` ruft `backup.sh`, `update.sh`
  startet sich nach dem Holen der neuen Version neu), erbt die Sperre über eine Umgebungsvariable und sperrt nicht
  erneut.
- `backup.sh --keep N` löscht nach einem erfolgreichen Backup die ältesten `adminhelper-backup-*.tar.gz` im Zielordner,
  bis N übrig sind (N ≥ 1; das gerade geschriebene bleibt immer). Ohne `--keep` löscht es nichts.
- `update.sh` nennt nach dem Backup die Zahl der Vollbackups und, ab mehr als drei, den Befehl
  `./scripts/backup.sh --keep N` zum Aufräumen.

## Nicht-Ziele
- Kein automatisches Löschen durch das Update (Kevin 2026-12-22).
- Keine Sperre für `pg-restore.sh`, `install.sh` oder den Dienst `pg-backup`.

## Betroffene Dateien
`scripts/update.sh`, `scripts/backup.sh`, `scripts/restore.sh`, `scripts/tests/restore_guard_test.sh`,
`scripts/tests/update_test.sh`, `docs/admin/betrieb.html`, `docs/en/admin/operations.html`, `changelog.d/ops-25.md`.

## Trade-offs
- Sperrdatei im Installationsverzeichnis statt in `backups/`: `backups/` fehlt auf einem frischen Host, und
  `--output` kann woanders liegen; die Sperre gilt dem Stack, nicht dem Zielordner.
- Vererbung per Umgebungsvariable statt geerbtem Deskriptor: ein Kindprozess, der die Datei neu öffnet, bekäme sonst
  eine eigene Sperre und wartete auf den Elternprozess. Wer die Variable selbst setzt, umgeht die Sperre bewusst.
- Der Deskriptor der Sperre geht an Kindprozesse; ein langlebiger Nachfahre (Daemon) hielte sie über das Ende des
  Laufs. Lange Läufe ohne Ende sind in diesen Skripten nicht vorgesehen; der Test prüft, dass die Sperre nach dem Lauf
  frei ist.

## Risiken & Rollback
Ein Fehler in der Sperre blockiert Update, Backup oder Restore. Abbruch ist sicher (nichts geändert); Rollback:
Revert der Tasks. `flock` (util-linux) ist auf den unterstützten Hosts vorhanden; fehlt es, bricht das Skript mit
Hinweis ab.

## Doku-Impact
`docs/admin/betrieb.html` (DE+EN): Abschnitt Backup nennt die Sperre und `--keep N`; der Satz „die Backups räumt kein
Skript weg“ wird ersetzt. Changelog-Fragment.

## Offene Fragen
Keine (R-2229 von Kevin 2026-12-22 entschieden).
