# ops-20 — Dump-Ordner, behaltene restore-Datei, Upgrade-Pfad-Test

Roadmap: R-1876, R-1877, R-1878, R-1879 (Nachlese aus ops-19).

## Problem / Motivation
- **R-1876:** Der Durchlauf über `backups/pg/` in `install.sh` und `update.sh` (`PG_DIR_SH`) setzt Eigentümer
  und Rechte der Dumps als root. Der Eigentümer läuft seit ops-19 mit `chown -h`; die Rechte (`chmod go=`) setzt
  er weiter als root über Einträge in einem Ordner, den `pg-backup` beschreibt.
- **R-1877:** Ist `backups/pg` kein Ordner, verweigert der Durchlauf und warnt; der anschließende Start des Stacks
  bindet den Pfad trotzdem ein. Die Betriebsdoku sagt, `pg-backup` sieht nur diesen Ordner.
- **R-1878:** Nach einem Rollback behält `update.sh` die `restore.sh` der Zielversion als
  `scripts/restore-<version>.sh`; der Name entsteht aus `--ref` ohne Prüfung der Form.
- **R-1879:** `upgrade_path_test.sh` startet das letzte Release mit gepinnten Images; `frps` fehlt darin, das
  Release-Compose fällt für ihn auf `frps:latest` zurück, und `e2e_release_pins_off` kennt `frps` nicht.

## Ziel & Nicht-Ziele
- Ziel: `PG_DIR_SH` setzt Rechte in `backups/pg/` nur noch mit den Rechten des Dump-Benutzers; ein Link an Stelle
  von `backups/pg` wird durch einen Ordner ersetzt (das Ziel des Links bleibt unberührt), eine Datei dort wird
  weiter verweigert.
- Ziel: der Dateiname der behaltenen restore-Datei kommt nur aus einer Version der Form `X.Y.Z[-suffix]`, sonst
  ein fester Name.
- Ziel: der Upgrade-Pfad-Test pinnt `frps` auf die Vorversion und prüft es.
- Nicht-Ziel: der Durchlauf über `backups/` selbst (dort schreibt nur root bzw. ein alter `pg-backup`), Umbau von
  `backup.sh`/`restore.sh`.

## Betroffene Komponenten & Dateien
- `scripts/update.sh:101-114`, `scripts/install.sh:274-287` (`PG_DIR_SH`, identischer Text, `install_test.sh`
  vergleicht beide Blöcke).
- `scripts/update.sh:1159` (`keep="scripts/restore-${TARGET_VER}.sh"`).
- `scripts/tests/upgrade_path_test.sh:135-157` (`compose.prev.yml`), `scripts/tests/lib_e2e_stack.sh:129`
  (`e2e_release_pins_off`), `scripts/tests/lib_e2e_stack_test.sh`.
- Tests: `scripts/tests/update_test.sh` (7g hält heute die Verweigerung des Links fest und wird angepasst),
  `scripts/tests/install_test.sh`.

## Datenmodell / API / Migrationen
Keine. Kein Vertrag zwischen Komponenten berührt.

## Externe Integrationen
Keine neuen. Das Postgres-Image (`postgres:18-alpine`) bringt `gosu` mit (`/usr/local/bin/gosu`); `setpriv` ist dort
nur das BusyBox-Applet ohne `--reuid`. Geprüft am gepinnten Digest am 2026-11-30.

## Trade-offs & Alternativen
- Rechte ohne Linkfolge: Linux kennt kein `lchmod`; statt einer Prüfung vor dem `chmod` (bleibt ein Wettlauf) läuft
  der `chmod` in `backups/pg/` als uid/gid des Dump-Benutzers. Empfehlung: so, denn er kann dann nur Dateien
  ändern, die diesem Benutzer ohnehin gehören.
- Link an Stelle von `backups/pg`: weiter verweigern und `pg-backup` nicht starten (Dienst fehlt still) gegen
  Link entfernen und Ordner anlegen (Dumps landen wieder unter `./backups/pg/`, Warnung nennt es). Empfehlung:
  ersetzen, weil die Doku genau diesen Ordner zusagt; wer die Dumps woanders will, verlinkt `backups/` als Ganzes.

## Risiken & Rollback
`install.sh`/`update.sh` wirken ohne Release nicht; jede Task ist einzeln zurücknehmbar. Ein Admin mit einem
absichtlich gesetzten Link verliert ihn (Warnung im Lauf, Doku-Satz).

## Doku-Impact
`docs/admin/betrieb.html` und `docs/en/admin/operations.html`: ein Satz zum Link an Stelle von `backups/pg`;
`changelog.d/ops-20.md`. R-1878 und R-1879 ohne dokumentierten Einfluss.

## Offene Fragen
Keine.
