<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ops-23 — Betriebsskripte: Arbeitskopie der `.env` beim Restore, feste Werkzeug-Versionen im Lizenz-Generator

Roadmap: R-2225 (REF), R-2227 (REF). Die übrigen zwölf Zeilen des Zugs (R-1982, R-2098, R-2099, R-2103, R-2221,
R-2222, R-2223, R-2224, R-2226, R-2228, R-2229, R-2433) überlappen den offenen Branch `feature/ops-21`
(`scripts/install.sh`, `update.sh`, `uninstall.sh`, `diagnostics.sh`, `agent-install.sh`, `install_test.sh`) und
fahren in `ops-24`.

## Problem / Motivation
- **R-2225:** `scripts/restore.sh` legt auf einem frischen Host die `.env` aus dem Backup über eine Arbeitskopie
  `./.env.restore.XXXXXX` an (`restore.sh:499-501`). Der EXIT-Trap (`restore.sh:46`) räumt nur `STAGE` und `HOLD`,
  und `uninstall.sh` löscht nur `.env.ah-*` (`uninstall.sh:166`). Bricht der Lauf zwischen `mktemp` und `mv` ab
  (volles Dateisystem), bleibt eine Datei mit allen Secrets liegen, die kein Skript mehr entfernt.
- **R-2227:** `scripts/gen-third-party-licenses.sh` installiert `go-licenses@latest` (`:46`), `cargo-license` ohne
  Version (`:61`), `pip-licenses` ohne Version (`:31`) und startet `npx --yes license-checker` ohne Version (`:73`).
  Auf der Entwicklermaschine läuft so die jeweils neueste fremde Version mit Zugriff auf den Checkout, und das
  Inventar ist nicht reproduzierbar.

## Ziel & Nicht-Ziele
- Ziel R-2225: die Arbeitskopie heißt `.env.ah-restore.XXXXXX` (das Muster, das `uninstall.sh` schon räumt) und steht
  im EXIT-Trap; nach einem Abbruch zwischen Anlegen und `mv` bleibt keine `.env.*`-Datei zurück.
- Ziel R-2227: feste Versionen — `go-licenses@v1.6.0` (heutiges `@latest` des Moduls v1; v2 ist ein anderer
  Modulpfad), `cargo install cargo-license --locked --version 0.7.0`, `pip-licenses==6.0.2`,
  `npx --yes license-checker@25.0.1`; Stand der Registries 2026-12-15.
- Nicht-Ziele: ein allgemeines Pin-Gate über `scripts/` (bräuchte einen neuen Test im Block von `run.sh`, den
  `feature/ci-31` ändert); ein Update-Mechanismus für die Pins.

## Betroffene Komponenten & Dateien
`scripts/restore.sh`, `scripts/tests/restore_guard_test.sh`, `scripts/gen-third-party-licenses.sh`,
`changelog.d/ops-23.md`. Komponente `scripts` (hermetische Skript-Tests, shellcheck).

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Versionen aus den Registries gelesen (`go list -m -versions github.com/google/go-licenses`, `cargo search
cargo-license`, `pip index versions pip-licenses`, `npm view license-checker version`).

## Trade-offs & Alternativen
- R-2225: Trap allein reicht nicht für `kill -9`; das gemeinsame Präfix fängt diesen Rest über `uninstall.sh`. Beides
  zusammen, wie im Audit vorgeschlagen.
- R-2227: Test. Der Lizenz-Generator ist ein Entwicklerwerkzeug mit Netzwerkzugriff und ohne Test; ein hermetischer
  Test mit Stubs bräuchte einen Eintrag in `AH_SCRIPT_TESTS_DEFAULT` (`run.sh`, überlappt `feature/ci-31`). Die Task
  verifiziert mit dem ganzen Skript-Block samt shellcheck; Ausnahme nach CLAUDE.md §5 (reines Plattform-I/O:
  Werkzeug-Installation aus dem Netz).

## Risiken & Rollback
Gering. Rollback je Task per Revert.

## Doku-Impact
`changelog.d/ops-23.md` (R-2225 als Fixed). Der Lizenz-Generator ist nicht nutzerseitig dokumentiert; keine
`docs/`-Seite beschreibt Restore-Arbeitsdateien.

## Offene Fragen
Keine.
