# ops-19 — Backup-Ordner, Rollback-Restore, Upgrade-Pfad-Test — Task-Ledger
Status: erledigt · Branch: feature/ops-19 · Review: pro Task
Spec: docs/features/ops-19.md (Roadmap R-1841, R-1846, R-1849, R-1847)
Heavy: linux-full — docker-compose.yml (pg-backup), install/update/restore; die Ebene all fährt upgrade-path (v0.47.0 → HEAD) und backup-restore auf der VM
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — pg-backup: eigener Ordner backups/pg, uid postgres ohne Capabilities (R-1841)  [x]
Komponente: server · Dateien: docker-compose.yml, scripts/pg-backup.sh, scripts/pg-restore.sh, apps/server/tests/test_compose_hardening.py, apps/server/tests/test_env_parity.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @0c6203d9a 2026-11-29T19:41:12+01:00
Review: approve (.ah-out/review/ops-19/T1.verdict.json)
Änderung: `pg-backup` mountet `./backups/pg:/backups`, läuft mit `user:` der uid/gid `postgres` des Images und `cap_drop: [ALL]`. Hinweise in `pg-backup.sh`/`pg-restore.sh` auf den neuen Hostpfad. Test: Mount, user und cap_drop im Compose.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_compose_hardening.py tests/test_env_parity.py
Doku: → T6

### T2 — install.sh und update.sh legen backups/pg an und ziehen alte Dumps um (R-1841)  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/update.sh, scripts/tests/install_test.sh, scripts/tests/update_test.sh, scripts/tests/backup_restore_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @3b3017bc6 2026-11-29T20:05:07+01:00
Review: approve (.ah-out/review/ops-19/T2.verdict.json)
Änderung: Beide legen `backups/pg` (0700, uid postgres des Images) in einem Wegwerf-Container an, ohne Symlinks zu folgen. `update.sh` verschiebt `backups/*.dump` dorthin (ersetzt die chmod-Schleife von R-1761, owner-only bleibt). Scheitert es: Warnung, kein Abbruch. Tests: Ordner, Rechte, Umzug, Symlink nicht gefolgt.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: → T6
Abhängt von: T1

### T3 — update.sh: Rollback nach Migration behält die restore.sh der Zielversion (R-1846)  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @0c559de4f 2026-11-29T20:21:18+01:00
Review: approve (.ah-out/review/ops-19/T3.verdict.json)
Änderung: Der Zweig „Datenbank schon migriert“ kopiert `${EXTRACT}/scripts/restore.sh` nach `scripts/restore-<ziel>.sh` (0755) und nennt diese Datei unter `Back:`. Gilt auch für den Zweig UNVOLLSTAENDIG. Test: erst rot (Hinweis nennt `./scripts/restore.sh`), dann die Datei vorhanden und gleich der des Ziels.
Beweis: arch-monitoring-neu-p1c T13 2026-11-27, Probe postgres:18-alpine: v0.47.0-restore.sh rc=1 (cannot drop constraint checks_pkey); main scripts/update.sh, Zweig „already migrated“
Dedup-Key: bug:update:scripts/update.sh:rollback_restore_hint
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Doku: → T6

### T4 — upgrade_path_test: db-init des Release-Stacks auf die Vorversion pinnen (R-1849)  [x]
Komponente: scripts · Dateien: scripts/tests/upgrade_path_test.sh, scripts/tests/lib_e2e_stack.sh, scripts/tests/lib_e2e_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @9663167de 2026-11-29T20:34:25+01:00
Review: approve (.ah-out/review/ops-19/T4.verdict.json)
Änderung: `compose.prev.yml` setzt `db-init: image: $GHCR/server:$PREV_VER`. Ein Selbsttest im Skript prüft, dass jeder Dienst des Release-Compose mit `server`-, `gateway`-, `ca-issuer`- oder `monitoring`-Image einen Pin bekommt.
Beweis: origin/main@5d59fe5bf scripts/tests/upgrade_path_test.sh compose.prev.yml ohne db-init; v0.47.0 docker-compose.yml db-init `${SERVER_IMAGE:-…/server:latest}`
Dedup-Key: bug:upgrade-path:db-init-latest
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (Test-Harness)

### T5 — Token per Umgebung an upgrade_exceptions.py und e2e_api.py (R-1847)  [x]
Komponente: scripts · Dateien: scripts/tests/upgrade_path_test.sh, scripts/tests/upgrade_exceptions.py, scripts/tests/e2e_api.py, scripts/tests/lib_e2e_stack.sh, scripts/tests/lib_e2e_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @e7b748151 2026-11-29T20:47:46+01:00
Review: approve (.ah-out/review/ops-19/T5.verdict.json)
Änderung: Beide Helfer lesen das Token aus `AH_E2E_TOKEN`, kein Argument mehr; die Aufrufer setzen die Variable nur für den Aufruf.
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (Test-Harness)

### T6 — Doku: Ort der Dumps, Backup-Check, Rollback-Hinweis, Changelog (R-1841, R-1846)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/admin/installation.html, docs/en/admin/installation.html, changelog.d/ops-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @7fbecce42 2026-11-29T20:52:43+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Dumps unter `backups/pg/`, Rechte und Anlegen durch `update.sh`; Backup-Check mit Hostpfad; Rollback nach Migration nennt `scripts/restore-<ziel>.sh`. Changelog ohne Umlaute.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T7 — Härtung des Dump-Ordners aus der Branch-Prüfung (R-1841)  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/install.sh, scripts/tests/update_test.sh, scripts/tests/install_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @0fb5f1b92 2026-11-30T01:24:06+01:00
Review: approve (.ah-out/review/ops-19/T7.verdict.json)
Änderung: Der Durchgang über `backups/pg` folgt keinem Link mehr (chown und Umzug der Dumps). Dazu aus dem Review: Gleichheitstest des Skripts in install.sh und update.sh, toter Stub im install_test entfernt, Hinweis mit `sudo ls`. Test: Aufrufe ohne Link-Folgen, Link am Ziel bleibt unberührt.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: keine (keine Verhaltensänderung für Nutzer)
Abhängt von: T2

## Entscheidungen
- Kevin 2026-11-29: R-1841 als eigener Dump-Ordner `backups/pg`, pg-backup als uid postgres ohne Capabilities.
- Kevin 2026-11-29: R-1846: der Rollback behält die restore.sh der Zielversion als eigene Datei.
- T4: upgrade_path_test ist ein schwerer Schritt (VM, AH_ALLOW_REAL) und läuft nicht über verify.sh scripts. Die Pin-Prüfung ist darum `e2e_release_pins_off` in lib_e2e_stack.sh; lib_e2e_stack_test beweist sie hermetisch, upgrade_path_test ruft sie vor dem Start des Release-Stacks (Sammellauf). Gegenprobe mit der docker-compose.yml von v0.47.0: ohne Pin meldet sie db-init=…/server:latest, mit Pin nichts.
- T5: Der Wrapper `e2e_api <token> <op>` behält seine Form und reicht das Token als `AH_E2E_TOKEN` weiter, damit die rund 50 Aufrufer in den Desktop-E2E-Skripten unverändert bleiben. In beiden Helfern liest nur der Kommandozeilen-Einstieg die Variable; `e2e_api.main(argv)` bleibt intern gleich, damit `scripts/dev/tests/test_e2e_api.py` (Harness-Pfad) unberührt bleibt. `upgrade_exceptions.py` bekommt ein `main(argv)`, das das Token für die API-Befehle nach `<base>` einsetzt; ohne Variable bricht es ab. Alle Fälle hermetisch in lib_e2e_stack_test.
