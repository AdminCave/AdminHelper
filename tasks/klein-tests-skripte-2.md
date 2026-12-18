<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-skripte-2 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-skripte-2 · Review: pro Task
Spec: docs/features/klein-tests-skripte-2.md (Roadmap R-2375, R-2376, R-2377, R-2380, R-2421, R-2422, R-2423)
Heavy: linux-full — integration_stack_test.sh und sse_push_e2e.sh brauchen Docker (nächtlicher Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2375: Valid-Until nach Dauer prüfen  [x]
Komponente: scripts · Dateien: scripts/tests/repo_build_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @87357d2e3 2026-12-10T17:18:49+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-14 · Dedup-Key: ref:scripts-tests:repo_build_test.sh:testaudit-2026-12-09-tsh-14
Semantik: apps/agent/build-repo.sh setzt `Valid-Until` auf +180 Tage (Kommentar dort); keine Stelle in docs/ nennt die Dauer
Änderung: Abstand `Valid-Until` minus `Date` (beide aus dem Release, `LC_ALL=C date -d`) in Tagen berechnen und auf 179..181 prüfen. Gegenprobe: 18 statt 180 Tage im Bauskript → rot; `repo_build_test.sh` läuft nicht in der hermetischen Liste, die Session fährt es von Hand (Beleg im Ledger), Heavy: Sammellauf.
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test
Doku: keine (Tests)

### T2 — R-2376: sse_push_e2e ohne feste Ports, Namen und Schlaf  [x]
Komponente: scripts · Dateien: scripts/tests/sse_push_e2e.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @cc12d8583 2026-12-10T17:29:27+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-15 · Dedup-Key: ref:scripts-tests:sse_push_e2e.sh:testaudit-2026-12-09-tsh-15
Semantik: keine Stelle in docs/ — Testhygiene (.claude/rules/testing.md: Abfragen mit mindestens 30 s Obergrenze)
Änderung: freie Ports und je Lauf eindeutige Containernamen (Muster `lib_e2e_stack.sh:238-252`), Logs nach `$DATA_DIR`; statt `sleep 2` das Ereignis im Abstand von 1 s bis zu 30 s wiederholen, bis der Stream es zeigt. Lauf von Hand (Docker) als Beleg im Ledger.
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test
Doku: keine (Tests)

### T3 — R-2377: Fristen unter 30 s und apk-Abruf im Stack-Test  [x]
Komponente: scripts · Dateien: scripts/tests/integration_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @eff672b49 2026-12-10T17:37:53+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-16 · Dedup-Key: ref:scripts-tests:integration_stack_test.sh:testaudit-2026-12-09-tsh-16
Semantik: keine Stelle in docs/ — Testhygiene (30-s-Regel)
Änderung: die sieben `until_ok 10|20` auf 30 oder 60 anheben (Abfrage endet beim ersten Erfolg); „apk failed“ im `gnutls_probe` als Infrastruktur melden, nicht als Produktfehler. `bash -n` und der Lauf im Sammellauf als Beleg.
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test
Doku: keine (Tests)

### T4 — R-2380: e2e_teardown beendet nur eigene Prozesse  [x]
Komponente: scripts · Dateien: scripts/tests/lib_e2e_stack.sh, scripts/tests/lib_e2e_stack_test.sh, scripts/tests/integration_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @41032bdcf 2026-12-10T17:58:11+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-19 · Dedup-Key: ref:scripts-tests:lib_e2e_stack.sh:testaudit-2026-12-09-tsh-19
Semantik: keine Stelle in docs/ — Teardown soll nur beenden, was der Lauf startete
Änderung: die beiden `pkill -9 -f` fallen weg; der Teardown beendet nur PIDs, die die Desktop-Suiten selbst registrieren (merken beim Start von tauri-driver). Test in `lib_e2e_stack_test.sh`: ein fremder Prozess mit passendem Namen überlebt, ein registrierter wird beendet. Aufrufer der Desktop-Suiten ziehen mit.
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (Tests)

### T5 — R-2421, R-2422: negierte Pipe-Assertions und root-SKIP  [x]
Komponente: scripts · Dateien: scripts/tests/heavy_test.sh, scripts/tests/ledger_test.sh, scripts/tests/agent_install_bsd_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @4d6030a16 2026-12-10T18:11:24+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-21, TSH-22 · Dedup-Key: ref:scripts-tests:heavy_test.sh:testaudit-2026-12-09-tsh-21
Semantik: keine Stelle in docs/ — Testhygiene (`diagnostics_test.sh:98-101` zeigt die sichere Form)
Änderung: die negierten Assertions (`heavy_test.sh:493,1195,1206,1553,1844`, `ledger_test.sh:119,135`) lesen den Erzeuger erst in eine Variable, dann `grep -q … <<<`; als root sammelt `agent_install_bsd_test.sh` ein Teil-SKIP und endet mit 75 (wie `install_test.sh`). Gegenprobe je Muster (Erzeuger mit SIGPIPE-Stub).
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test agent_install_bsd_test heavy_test
Doku: keine (Tests)

### T6 — R-2423: Platzhalter-Adressen nach RFC 5737  [x]
Komponente: scripts · Dateien: scripts/tests/review_scripts_test.sh, scripts/tests/upgrade_path_test.sh, scripts/tests/session_status_test.sh, scripts/tests/iter_flags_test.sh, scripts/tests/vm_wrappers_test.sh, scripts/tests/multibox_test.sh, scripts/tests/heavy_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @571b223f7 2026-12-10T18:30:25+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSH-23 · Dedup-Key: ref:scripts-tests:review_scripts_test.sh:testaudit-2026-12-09-tsh-23
Semantik: keine Stelle in docs/ — Konvention aus dem Gedächtnis (RFC 5737 für neue Testadressen)
Änderung: `10.0.0.x` → `192.0.2.x` (gleiche Endziffer), die private Adresse in `review_scripts_test.sh` durch eine erfundene aus 198.51.100.0/24 ersetzen; Erwartungswerte in denselben Tests mitziehen. Wo ein Test die Maskierung privater Adressen prüft, bleibt eine eindeutig erfundene private Adresse.
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test session_status_test iter_flags_test vm_wrappers_test multibox_test heavy_test
Doku: keine (Tests)

### T7 — Changelog-Fragment  [x]
Komponente: scripts · Dateien: changelog.d/klein-tests-skripte-2.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @153ee94f9 2026-12-10T18:34:14+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: ein Eintrag unter `### Changed`: der E2E-Teardown beendet nur noch tauri-driver und App des eigenen Laufs (R-2380).
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test
Doku: changelog.d/klein-tests-skripte-2.md
Task-Review: am Ende

### T8 — Nachbesserung aus der Abschlussprüfung  [x]
Komponente: scripts · Dateien: scripts/tests/lib_e2e_stack_test.sh, scripts/tests/multibox_test.sh, scripts/tests/repo_build_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @fa5072fc5 2026-12-10T19:05:43+01:00
Review: approve (.ah-out/review/klein-tests-skripte-2/T8.verdict.json)
Änderung: lib_e2e_stack_test wartet bis 30 s auf das Ende der eigenen Prozesse statt `sleep 0.5` (Zombie zählt als tot); zwei Nits: veralteter Diagnose-grep in multibox_test, `local` für die Fenster-Variablen in repo_build_test.
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test multibox_test run_flags_test
Doku: keine (Tests)

## Entscheidungen
- 2026-12-10 (Session): `repo_build_test.sh`, `integration_stack_test.sh`, `upgrade_path_test.sh` stehen nicht in der hermetischen Skript-Liste von run.sh; ihr Verify ist `run_flags_test` (Syntax- und Lint-Gate des Blocks), der Beleg ist ein Lauf von Hand bzw. der Sammellauf.
- 2026-12-10 (Session): R-2074, R-2190 → klein-tests-desktopui-2; R-2206, R-2083, R-2420, R-2374 `blockiert`; R-2378, R-2379 → klein-ci-restore-1 (Kevin-Merge-Pfade).
