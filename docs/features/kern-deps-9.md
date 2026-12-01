<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Lint-Werkzeug der Web- und Desktop-Oberfläche nachziehen (kern-deps-9)

Roadmap: R-1913. Kevin 2026-12-01: angenommen.

## Problem

Der Dependency Audit vom 2026-12-01 ist rot: `npm audit --audit-level=high` meldet in den Lockfiles von
`apps/web`, `apps/desktop/ui` und `apps/desktop/e2e` `cross-spawn` 7.0.6 (behoben ab 7.1.0), dazu moderate Advisories
für `minimatch` und `glob`. Alle stecken in der Lint-Kette (`eslint`, `typescript-eslint`; in e2e auch
`create-wdio`), nicht im ausgelieferten Bundle.

## Ziel und Nicht-Ziele

Ziel: `npm audit fix --package-lock-only` je Lockfile, ohne `--force` und ohne Änderung an `package.json`;
`npm audit --audit-level=high` grün in allen drei Verzeichnissen, in `apps/web` und `apps/desktop/ui` ganz ohne
Vulnerability. Nicht-Ziel: die moderaten Funde in `apps/desktop/e2e`, die nur ein Major-Sprung der wdio-Kette löst
(`npm audit fix --force`); sie liegen unter der Gate-Schwelle und gehen als eigene Roadmap-Zeile weiter.

## Betroffene Dateien

`apps/web/package-lock.json`, `apps/desktop/ui/package-lock.json`, `apps/desktop/e2e/package-lock.json`,
`changelog.d/kern-deps-9.md`.

## Risiken und Rollback

`eslint` 10.14 → 10.16 und `typescript-eslint` 8.72 → 8.74 liegen im Caret-Bereich der `package.json`, können aber
neue Lint-Befunde bringen; das `Verify:` jeder Task fährt Lint, Typprüfung und Unit-Tests der Komponente.
`minimatch` springt transitiv auf 11.x, im erlaubten Bereich seiner Nutzer. Rollback: Revert der Commits.

## Doku-Impact

Nur der CHANGELOG-Eintrag (`### Security`).
