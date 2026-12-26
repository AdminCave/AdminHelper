# klein-ci-restore-1 — Tests für Signier-Wrapper und Restore-Skripte, Restore-Probe auf PRs

## Problem
- R-2378: `scripts/release/sign-sha256sums.sh`, `sign-agent-repo.sh` und `sign-windows-update-set.sh` laufen in keinem
  Test, `scripts/gen-third-party-licenses.sh` hat keinen, `scripts/pg-restore.sh` nur Stubs.
- R-2379: `backup_restore_test.sh` läuft nachts und im Sammellauf, nie auf dem PR, der `backup.sh` oder `restore.sh`
  ändert.

## Ziel und Nicht-Ziele
Jedes der fünf Skripte hat einen Test, der seine Abbrüche und seinen Erfolgsweg fährt. Kein Signierskript wird
geändert: wo ein Fingerabdruck gepinnt ist, ersetzt der Test ihn nur in seiner Kopie. `nightly.yml` läuft zusätzlich
auf PRs, die Backup, Restore oder die Compose-Dateien ändern. Kein neuer Pflicht-Check (Ruleset ist Kevins Sache).

## Doku-Impact
`docs/developer/` (CI/CD, DE+EN): die Auslöser des Nightly-Workflows.

## Risiken
`nightly.yml` hat einen Pfadfilter je Workflow: auf solchen PRs läuft auch der Schemathesis-Job (rund 30 min, blockiert
nichts). `pg_restore_test.sh` braucht Docker und meldet ohne einen SKIP.
