# ops-23 — Betriebsskripte: Restore-Arbeitskopie, Werkzeug-Pins — Task-Ledger
Status: erledigt · Branch: feature/ops-23 · Review: am Ende
Spec: docs/features/ops-23.md (Roadmap R-2225, R-2227)
Heavy: none — nur scripts/restore.sh (hermetisch über restore_guard_test) und ein Entwicklerwerkzeug; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2225: Arbeitskopie der `.env` beim Restore mit gemeinsamem Präfix und im EXIT-Trap  [x]
Komponente: scripts · Dateien: scripts/restore.sh, scripts/tests/restore_guard_test.sh, changelog.d/ops-23.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- restore_guard_test) @29854712e 2026-12-15T15:51:43+01:00
Review: am Ende (Branch-Review)
Änderung: `mktemp ./.env.ah-restore.XXXXXX` statt `./.env.restore.XXXXXX`, der Pfad steht im EXIT-Trap. Neuer Fall in restore_guard_test: frischer Host, das Schreiben der Arbeitskopie scheitert; erwartet: Restore rot, keine `.env*`-Datei im Verzeichnis. Erst rot gegen den alten Stand.
Verify: bash scripts/dev/verify.sh scripts --strict -- restore_guard_test
Doku: changelog.d/ops-23.md

### T2 — R-2227: feste Versionen der Werkzeuge im Lizenz-Generator  [x]
Komponente: scripts · Dateien: scripts/gen-third-party-licenses.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @51b868a10 2026-12-15T16:04:43+01:00
Review: am Ende (Branch-Review)
Änderung: `go-licenses@v1.6.0`, `cargo install cargo-license --locked --version 0.7.0`, `pip-licenses==6.0.2`, `npx --yes license-checker@25.0.1`. Kein neuer Test (Spec, Trade-offs): Verify über den ganzen Skript-Block samt shellcheck.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (Entwicklerwerkzeug ohne dokumentiertes Verhalten)

## Entscheidungen
