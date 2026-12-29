<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ops-29 — backup.sh verschlüsselt das Archiv auf Wunsch (R-0630)

## Problem / Motivation

Das Archiv von `backup.sh` trägt Intermediate-Schlüssel, Datenbank-Dumps und die Geheimnisse der `.env`. Auf dem Host
schützt es der Modus 0600; eine Kopie auf einem NAS oder an einem fremden Ort schützt nichts.

## Ziel und Nicht-Ziele

- `backup.sh --age EMPFÄNGER` und `backup.sh --gpg FINGERABDRUCK` schreiben `adminhelper-backup-<ts>.tar.gz.age` bzw.
  `.gpg`. Ohne Schalter bleibt alles, wie es ist.
- Werkzeug und Empfänger werden vor dem Dump mit einer Probe geprüft; fehlt etwas, bricht das Backup ab, ohne etwas zu
  schreiben. Nie fällt es auf Klartext zurück.
- `--keep N` und die Zählung in `update.sh` rechnen verschlüsselte Archive mit.
- `restore.sh` erkennt ein verschlüsseltes Archiv am Namen und nennt den Befehl zum Entschlüsseln.
- Nicht: Entschlüsseln in `restore.sh`, Schlüsselverwaltung, Verschlüsselung der Backups von `update.sh` und `pg-backup`,
  Passphrasen.

## Lösung

Nur öffentliche Schlüssel: Der Host kann seine eigenen Backups nicht lesen. `tar` schreibt durch das Werkzeug in dieselbe
geprüfte Datei wie bisher, der Rest (sync, Umbenennen, Aufräumen) bleibt. GPG nimmt nur einen vollen Fingerabdruck (40
oder 64 Hexzeichen) und `--trust-model always`: der Fingerabdruck bestimmt den Schlüssel, ein Name nicht.

## Risiken und Rollback

- Wer den privaten Schlüssel verliert, verliert die Backups; die Doku sagt das und rät zu einer Probe.
- Die Teile liegen während des Laufs weiter im Klartext im Zielordner (0700); die Doku nennt es.
- Rollback per Revert; vorhandene verschlüsselte Archive lassen sich immer mit age oder gpg öffnen.

## Betroffene Komponenten

scripts (Backup, Restore, Update). Doku: `docs/admin/betrieb.html`, `docs/en/admin/operations.html`, Changelog.
