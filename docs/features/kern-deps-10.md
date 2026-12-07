<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Desktop-E2E-Abhängigkeiten und Abklingzeit für Bumps (kern-deps-10)

Roadmap: R-1915, R-1916. Kevin 2026-12-07: beide angenommen.

## Problem

- **R-1915:** `npm audit` in `apps/desktop/e2e` meldet 15 Advisories: 14 moderate in der wdio-Kette (`glob`
  ≤ 14.0.5, `minimatch` ≤ 11.0.9, über `mocha`, `readdir-glob`/`archiver`, `@wdio/*`) und seit dem 2026-11-27 eine
  hohe in `ws` 8.0.0–8.22.2 (über `webdriver`). Die hohe macht den Dependency Audit (`--audit-level=high`) beim
  nächsten Lauf rot. `npm audit fix --force` schlägt einen Major-Rückschritt auf `@wdio/mocha-framework` 9 vor.
  `apps/web` und `apps/desktop/ui` sind sauber (Probe auf Kopien, 0 Vulnerabilities).
- **R-1916:** Dependency-Bumps laufen agent-getrieben (`DEVELOPMENT.md`). kern-deps-9 hob mehrere Pakete auf
  Versionen, die keine 48 Stunden alt waren. Eine frisch veröffentlichte Version ist das typische Einfallstor einer
  kompromittierten Lieferkette; sie wird meist binnen Tagen erkannt und zurückgezogen.

## Ziel und Nicht-Ziele

Ziel R-1915: `npm audit` in `apps/desktop/e2e` ohne Vulnerability. Weg (Probe auf einer Kopie des Lockfiles):
- die `@wdio/*`-Pakete und `webdriverio` auf 10.2.0 (zieht `ws` 8.23.1);
- in `package.json` `overrides` für `glob` (`^14.0.7`) und `minimatch` (`^11.0.10`). `mocha` 12.0.3 (neueste)
  verlangt `glob ^13` und `minimatch ^10`, `readdir-glob` 3.0.0 `minimatch ^10`; keine Version dieser Reihen ist
  behoben. Beide rufen nur `glob.sync`/`glob.hasMagic`, `minimatch()` und `Minimatch#match` auf; die
  Changelogs von glob 14 und minimatch 11 ändern diese Aufrufe nicht (entfernt sind `makeRe`, `debug`, interne
  `Pattern`-Methoden, die nur mochas Watch-Modus berührt, den wdio nicht nutzt).

Ziel R-1916: eine Abklingzeit von 7 Tagen für jede Version, die ein Bump neu ins Lockfile bringt, als Regel in
`DEVELOPMENT.md` (Abschnitt Dependency-Updates), mit dem npm-Weg `npm install --before=<Datum>` und dem Weg für
pip, cargo und go (Veröffentlichungsdatum im Registry nachsehen). Ausnahme: ein Sicherheitsfix ohne ältere behobene
Version; dann die neueste, begründet im Commit-Body. Dieser Zug löst mit `--before=2026-12-01` auf (am 2026-12-07
mindestens sechs Tage): `glob` 14.0.7 und `minimatch` 11.0.10 sind die ältesten behobenen Versionen (Ausnahme),
`glob` 14.0.8 vom 2026-12-06 bleibt draußen; begründet im Commit-Body von T1.

Nicht-Ziele: ein Werkzeug, das die Abklingzeit erzwingt (Skript oder Hook wäre ein Harness-Pfad); Bumps außerhalb
von `apps/desktop/e2e`.

## Betroffene Dateien

`apps/desktop/e2e/package.json`, `apps/desktop/e2e/package-lock.json`, `DEVELOPMENT.md`,
`changelog.d/kern-deps-10.md`.

## Risiken und Rollback

wdio 10.1 → 10.2 ist ein Minor-Sprung; die Overrides heben `mocha` und `readdir-glob` über die Major-Grenze ihrer
Abhängigkeit. Das `Verify:` fährt nur Lint und Unit-Tests der E2E-Harness; ob die Specs mit der neuen Kette laufen,
zeigt erst die Desktop-GUI-E2E im Sammellauf (`Heavy: linux-full`). Rollback: Revert des Commits.

## Doku-Impact

`DEVELOPMENT.md` (Abklingzeit); CHANGELOG-Fragment `### Security` für R-1915.
