<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-24 — Betriebsskripte: Grenzfälle, Ablauf des Agent-Repos

Roadmap R-1982, R-2099, R-2103, R-2221, R-2222, R-2223, R-2224, R-2226, R-2228, R-2433 (Einzelheiten in
der privaten Roadmap). Nicht in diesem Zug: R-2229 (Aufbewahrung von Update-Backups; automatisches Löschen von
Backups ist eine Entscheidung über Nutzerdaten und wartet auf Kevin) und R-2098 (gemeinsame Sperre der
Betriebsskripte; sie ändert `backup.sh` und `restore.sh`, die das offene feature/ops-22 umbaut).

## Problem / Motivation
- R-1982: Die `Release`-Datei des apt-Repos trägt `Valid-Until` = Bauzeit + 180 Tage. Ohne Update des Servers lehnt
  apt danach auf jedem Agent-Host das Repo ab; keine Warnung, keine Doku, `agent-install.sh` meldet Netz/TLS/GPG.
- R-2099: `update.sh --ref` auf einen Stand vor PostgreSQL 18 startet auf dem alten oder einem leeren Volume.
- R-2103: `uninstall.sh` prüft nicht, ob die Container des Projektnamens zu diesem Verzeichnis gehören.
- R-2221: `install.sh` erkennt den Checkout-Modus allein an `./docker-compose.yml`.
- R-2222: `diagnostics.sh` meldet auf jeder Bundle-Installation „(no VERSION file)“.
- R-2223: `"${BACKUP_ARGS[@]}"` ist unter `set -u` mit bash < 4.4 ein Fehler, wenn das Feld leer ist.
- R-2224: der Swap in `update.sh` löscht jede `scripts/*.sh`, die nicht im Manifest steht, auch eigene.
- R-2226: `install.sh`, `agent-install.sh`, `agent-install-bsd.sh` laufen unter `curl | bash` ohne `main()`-Hülle;
  ein abgerissener Download führt einen Teil des Skripts aus.
- R-2228: `agent-install.sh` richtet das Repo für amd64 ein, ohne die Architektur zu prüfen.
- R-2433: `install.sh --yes` ohne `--domain` fragt die Domain ab, sobald ein Terminal da ist; `install_test.sh`
  hängt deshalb in tmux, und `run.sh` kennt kein Zeitlimit je Skript-Test.

## Ziel & Nicht-Ziele
Ziel: jede Stelle bricht mit klarer Meldung ab, bevor sie etwas ändert, oder arbeitet wie dokumentiert. Nicht-Ziele:
Laufzeit des Repos ändern oder neu signieren (`build-repo.sh` bleibt), Aufbewahrung von Backups (R-2229), neue
Plattformen für den Agenten.

## Betroffene Komponenten & Dateien
- `scripts/install.sh` (Domain-Abfrage, Checkout-Erkennung, `main()`-Hülle, Liste der ausgelieferten Pfade)
- `scripts/update.sh` (`--ref`-Prüfung PG17/18, `BACKUP_ARGS`, Swap, `--check`-Hinweis auf `Valid-Until`)
- `scripts/uninstall.sh` (`working_dir`)
- `scripts/diagnostics.sh` (Version aus den Pins in `.env`, `Valid-Until` des Repos)
- `scripts/agent-install.sh` (Architektur, Meldung bei abgelaufenem Repo, `main()`), `scripts/agent-install-bsd.sh`
  (`main()`)
- `scripts/tests/run.sh` (Zeitlimit je Skript-Test)
- Tests: `install_test.sh`, `update_test.sh`, `uninstall_test.sh`, `diagnostics_test.sh`, `agent_install_test.sh`,
  `agent_install_bsd_test.sh`

## Datenmodell / API / Migrationen
Keine. Neue Datei im Installationsverzeichnis: die Liste der ausgelieferten Pfade (R-2224), geschrieben von
`install.sh` und `update.sh`.

## Externe Integrationen
apt: `Valid-Until` im `Release` (Debian Repository Format, https://wiki.debian.org/DebianRepository/Format), apt
meldet ein abgelaufenes `Release` als „is expired“.

## Trade-offs & Alternativen
- R-2224: ohne Liste (Installation älter als dieser Zug) gilt das heutige Verhalten, damit alte Stände weiter
  aufräumen; ab dem ersten Update mit Liste löscht der Swap nur, was im alten Stand ausgeliefert war und im neuen
  fehlt. Alternative „nur dokumentieren, dass `scripts/` dem Release gehört“: verworfen, eigener Inhalt ginge weiter
  still verloren.
- R-2099: Abbruch ohne Bestätigungsweg. Ein Downgrade über die PG-Grenze braucht einen Restore aus dem Backup des
  alten Stands; eine getippte Bestätigung würde nur den kaputten Start erlauben.
- R-1982: Warnung 30 Tage vor dem Ablauf, nicht ein längeres Fenster: die Frist ist bewusst gegen Freeze/Replay
  gesetzt (Kommentar in `apps/agent/build-repo.sh`).

## Risiken & Rollback
`install.sh`, `update.sh` und `agent-install.sh` wirken ohne Release auf Nutzer. Jede Task ist einzeln
zurücknehmbar; der Swap ist die heikelste Stelle (Tests mit Stub-Docker, Sammellauf `install`
und `upgrade_path`).

## Doku-Impact
`docs/admin/installation.html` (DE + EN; dort stehen Installation, Update und Deinstallation; `betrieb.html` baut
feature/ops-22 um): Zwei-Schritt-Installation mit Prüfung,
Frist des Agent-Repos und was zu tun ist, `--yes` ohne Domain-Abfrage, eigene Skripte unter `scripts/`.
`docs/admin/agent-deployment.html` (DE + EN): nur amd64, Meldung bei abgelaufenem Repo. CHANGELOG über
`changelog.d/ops-24.md`.

## Offene Fragen
- R-2229 (nicht in diesem Zug): Soll `update.sh` alte Update-Backups selbst löschen (Empfehlung: nein, nur Hinweis
  mit Größe von `backups/` und eine Option `backup.sh --keep N`, die der Betreiber setzt)?
- R-2098 (nicht in diesem Zug): fährt in ops-25, sobald feature/ops-22 gemergt ist.
