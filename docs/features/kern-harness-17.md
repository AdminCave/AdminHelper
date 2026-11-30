# kern-harness-17: Signier- und Repo-Build-Skripte als Risikopfad und in Kevins Merge-Liste

Roadmap: R-1900 (Kevin 2026-11-30: angenommen, review-risk.txt und Merge-Liste). Harness-Pfade auf Kevins Wort
(CLAUDE.md §4).

## Problem / Motivation

Seit ci-27 (R-1874) liegt der Code, der im Release die Signierschluessel entschluesselt und die Pins prueft, in
`scripts/release/sign-windows-update-set.sh`, `sign-agent-repo.sh` und `sign-sha256sums.sh` statt im Heredoc von
`.github/workflows/release.yml`. `release.yml` ist Risikopfad und Kevins Merge; die drei Skripte sind beides nicht.
Dasselbe gilt schon vorher fuer `apps/agent/build-repo.sh` und `apps/agent/build-windows-update.sh`, die mit dem
Schluessel laufen. Eine spaetere Aenderung daran liefe ohne `security` und koennte von einer Session gemergt werden.

## Ziel & Nicht-Ziele

- **Ziel:** `scripts/release/sign-*.sh`, `apps/agent/build-repo.sh` und `apps/agent/build-windows-update.sh` stehen
  in `scripts/dev/review-risk.txt` (Abschnitt CI, release and install) und in der Merge-Liste aus CLAUDE.md §2 und
  `/feature-build` §4.7; ein Test in `review_scripts_test.sh` haelt sie als Risikopfad fest.
- **Nicht-Ziele:** keine Aenderung an den Skripten selbst; das read-only-Mounten (R-1901) bleibt eine eigene Zeile.

## Betroffene Komponenten & Dateien

Komponente `scripts`: `scripts/dev/review-risk.txt`, `scripts/tests/review_scripts_test.sh`, `CLAUDE.md`,
`.claude/skills/feature-build/SKILL.md`.

## Datenmodell / API / Migrationen

Keine.

## Trade-offs & Alternativen

`scripts/release/*` als Ganzes waere einfacher, nimmt aber auch Werkzeuge ohne Schluessel auf (`tree-digest.sh`,
`image-pins.sh`, Changelog). Empfehlung: nur die Skripte, die einen Schluessel bekommen, per Muster `sign-*.sh`.

## Risiken & Rollback

Mehr `security`-Laeufe und mehr PRs fuer Kevin; Rollback per Revert.

## Doku-Impact

Keine Nutzer-Doku; die Merge-Liste steht in CLAUDE.md und `/feature-build`.

## Offene Fragen

Keine.
