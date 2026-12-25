<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-22 — Backup und Restore: Prüfen vor dem Löschen, Staging, Versionen

Roadmap R-2097, R-2100, R-2101, R-2220 (Projekt-Audit 2026-12-09, OPS-05, OPS-08, OPS-09, OPS-16).

## Problem / Motivation
- **R-2097:** `restore.sh` leert ein Volume (`restore_volume`, `find /dst -mindepth 1 -delete`) und entpackt erst
  danach. Die Vorprüfung gilt nur dem äußeren Archiv. Ein abgeschnittenes `ca-pki.tar.gz` fällt deshalb erst auf,
  wenn die laufende CA schon gelöscht ist. Die Prüfung von `server-data.tar.gz` (Pfade, Links) läuft ebenfalls erst
  nach dem Stopp des Stacks und nach den Volumes. `backup.sh` (`dump_dir`) nimmt jedes nicht leere Teilarchiv an,
  ohne zu prüfen, ob es lesbar ist.
- **R-2100:** Beide Skripte legen ihr Staging mit `mktemp -d` in `$TMPDIR` an, meist `/tmp` und oft ein tmpfs. Das
  Backup braucht dort einmal die Archivgröße, das Restore zweimal (Kopie in `HOLD`, entpackt in `STAGE`). Ein volles
  tmpfs bricht das Backup-first jedes Updates ab.
- **R-2101:** `MANIFEST.txt` nennt nur Zeitpunkt und VictoriaMetrics-Umfang. Ein Backup einer neueren Version in
  einer älteren Installation scheitert erst, nachdem Volumes und Datenbanken überschrieben sind. Der Schlussstart
  `docker compose up -d` wartet nicht auf die Healthchecks, die Meldung lautet trotzdem „Fertig“.
- **R-2220:** Die Zwischendatei `env.new` liegt im selben Verzeichnis wie der entpackte Archivinhalt. Ein
  Archivmitglied dieses Namens ohne `env.sanitized` wird so ungefiltert zur `.env` eines frischen Hosts.

## Ziel & Nicht-Ziele
Ziel:
- Restore prüft alles, was es einspielt, bevor es etwas ändert. Backup schreibt nur lesbare Teilarchive.
- Das Staging liegt auf der Platte neben Ziel bzw. Installation, nicht im RAM-Dateisystem.
- Das Manifest trägt die Versionen. Restore bricht vor jeder Änderung ab, wenn das Backup aus einer neueren
  App-Version stammt als die Installation, und meldet erst „Fertig“, wenn der Stack gesund ist.
- Zwischendateien entstehen außerhalb des entpackten Archivs.

Nicht-Ziele:
- Kein Entpacken in ein neues Volume mit Tausch.
- Keine Prüfung des freien Platzes.
- Keine neue Option zum Übergehen der Versionsprüfung.
- R-2098, R-2099, R-2103, R-2221 und R-1982 laufen in ops-23, weil sie Dateien von feature/ops-21 teilen.

## Betroffene Komponenten & Dateien
- `scripts/backup.sh`: `STAGE` (Zeile 50), `dump_dir` (Zeile 60–78), Manifest (Zeile 328–338).
- `scripts/restore.sh`: `STAGE`/`HOLD` (Zeile 44–46), Vorprüfung (Zeile 79–90), `env.new` (Zeile 257–318),
  `restore_volume` (Zeile 509–515), `server-data` (Zeile 526–552), Schlussstart (Zeile 668–669).
- Test: `scripts/tests/restore_guard_test.sh` (hermetisch mit Docker-Stub). Der echte Rundlauf
  `scripts/tests/backup_restore_test.sh` läuft im Sammellauf.
- Doku: `docs/admin/betrieb.html`, `docs/en/admin/operations.html` (Backup/Restore).

## Datenmodell / API / Migrationen
- Keine API und keine Migration.
- `MANIFEST.txt` bekommt die Zeilen `app_version:`, `alembic_server:`, `alembic_monitor:` und `pg_version:`.
  Bestehende Zeilen bleiben, damit ältere `restore.sh` sie weiter anzeigen.
- Die App-Version liest `backup.sh` wie `update.sh` (`installed_version`): den Tag von `SERVER_IMAGE` in `.env`,
  sonst `unknown`.

## Externe Integrationen
- Docker Compose `up --wait`/`--wait-timeout` (ab v2.17; `update.sh` setzt die Version schon voraus).
- `gzip -t`, `tar tzf`, `pg_restore -f /dev/null` im gepinnten postgres-Hilfs-Image (`--network none`), so wie `restore.sh`
  es bereits nutzt.

## Trade-offs & Alternativen
- **Staging-Ort:**
  - Backup: im Ausgabeverzeichnis. `write_archive` verlangt dort ohnehin Unix-Eigentümer und -Modi.
  - Restore: im Installationsverzeichnis, mit `AH_STAGE_DIR` übersteuerbar. Das Verzeichnis neben dem Archiv
    scheidet aus, weil es fremd oder ein Mount sein kann.
- **Versionsprüfung:**
  - Abbruch nur bei „Backup neuer als Installation“, beide Seiten als Release-Version lesbar.
  - Ein älteres Backup läuft wie bisher (`pg_restore` und Alembic migrieren vorwärts). Dazu gehört der Rollback-Pfad
    von `update.sh`, der das Backup der älteren Version einspielt.
  - Fehlt eine Angabe (altes Backup, Tag `latest`/`main`), gibt es eine Warnung statt eines Abbruchs.
  - Die PostgreSQL-Version steht nur informativ im Manifest: die App-Version legt sie fest.
- **Inneres Prüfen:** `tar tzf` liest jedes Teilarchiv einmal ganz. Das verlängert ein Restore mit
  `victoria-data`, verhindert aber das Löschen auf Verdacht.

## Risiken & Rollback
- Ein Backup-Ziel ohne Unix-Modi scheitert schon heute in `write_archive`. Mit dem Staging dort scheitert es früher,
  aber mit derselben Meldung.
- `up --wait` kann bei langsamem Start den Timeout reißen (`AH_WAIT_TIMEOUT`, Standard 600 s wie `update.sh`).
  Die Daten sind dann eingespielt, die Meldung sagt das.
- Rollback: Revert der Task-Commits. Das Archivformat bleibt abwärtsverträglich.

## Doku-Impact
`docs/admin/betrieb.html` und `docs/en/admin/operations.html`, Abschnitte Backup und Restore:
- Ort des Stagings und `AH_STAGE_DIR`
- Prüfung vor jeder Änderung
- Versionsprüfung und Manifest
- Warten auf gesunden Stack

Dazu das Changelog-Fragment.

## Offene Fragen
Keine. Abbruch statt Übergehen bei neuerem Backup folgt dem Lösungsvorschlag der angenommenen Zeile R-2101.
