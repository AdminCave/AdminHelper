# Skript-Tests aus dem Audit, Teil 3 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-skripte-3 · Review: am Ende
Spec: docs/features/klein-tests-skripte-3.md (Roadmap R-0596, R-2367, R-2371)
Heavy: linux-full — desktop_e2e_connect.sh laeuft nur im Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Container vor dem Start zum Aufraeumen vormerken  [x]
Komponente: scripts · Dateien: scripts/tests/desktop_e2e_connect.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @7b606bdc5 2026-12-29T14:28:35+01:00
Review: am Ende (Branch-Review)
Änderung: Die vier `TARGETS+=` stehen vor ihrem `docker run`, wie in desktop_e2e_connect_tunnel.sh (R-0596).
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (Test-Infrastruktur)

### T2 — Geheimnis-Namen aus docker-compose.yml abgleichen  [x]
Komponente: scripts · Dateien: scripts/tests/diagnostics_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- diagnostics_test) @a7a89728f 2026-12-29T14:32:19+01:00
Review: am Ende (Branch-Review)
Änderung: Jeder geheimnisfoermige `${NAME}` aus docker-compose.yml steht in `SECRET_KEYS`; eine leere Liste ist rot (R-2367).
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: keine (nur Test)

### T3 — Projekt-Label an jedem Aufraeum-Aufruf  [x]
Komponente: scripts · Dateien: scripts/tests/uninstall_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- uninstall_test) @422229e26 2026-12-29T14:35:27+01:00
Review: am Ende (Branch-Review)
Änderung: Jeder `ps -aq`, `network ls -q` und `volume ls -q` im Stub-Log traegt das Label des Projekts, und alle drei kommen vor (R-2371).
Verify: bash scripts/dev/verify.sh scripts --strict -- uninstall_test
Doku: keine (nur Test)

### T4 — Sweep ganz ohne Filter zaehlen (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: scripts/tests/uninstall_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- uninstall_test) @2d467b04e 2026-12-29T14:48:40+01:00
Review: am Ende (Branch-Review)
Änderung: Ein `docker ps -aq` ohne jedes Argument zaehlt mit; der Test aus T3 sah ihn nicht (R-2371).
Verify: bash scripts/dev/verify.sh scripts --strict -- uninstall_test
Doku: keine (nur Test)
