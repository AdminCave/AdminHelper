<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# Harness-Nachlese Testcode-Audit, Teil 1 — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-19 · Review: pro Task
Spec: docs/features/kern-harness-19.md (Roadmap R-2427, R-2428, R-2431, R-2432)
Heavy: none — nur hermetische Skript- und pytest-Tests der Harness, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2427: Zeile `excluded:` nach der Summary ist keine fremde Ausgabe  [x]
Komponente: scripts · Dateien: scripts/dev/log-digest.sh, scripts/tests/log_digest_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- log_digest_test) @c59c6d452 2026-12-15T13:47:33+01:00
Review: approve (.ah-out/review/kern-harness-19/T1.verdict.json)
Änderung: `log-digest.sh` lässt nach der Summary auch `excluded: …` zu (die Zeile, die `run.sh` bei `--exclude` schreibt). Neuer Fall in `log_digest_test.sh` mit einem Log samt `excluded:`-Zeile, erst rot.
Beweis: Testcode-Audit 2026-12-09 THX-11 · main@970875b74 scripts/dev/log-digest.sh:87-93, scripts/tests/run.sh:1174
Verify: bash scripts/dev/verify.sh scripts --strict -- log_digest_test
Doku: keine (interner Digest, Zeilenformat nicht dokumentiert)

### T2 — R-2428: mawk-Zweig und Index-Lesefehler überspringen nicht still  [x]
Komponente: scripts · Dateien: scripts/tests/log_digest_test.sh, scripts/vm/tests/test_vm.py
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- log_digest_test) @9325faa61 2026-12-15T13:58:42+01:00
Review: approve (.ah-out/review/kern-harness-19/T2.verdict.json)
Änderung: Fehlt mawk, endet `log_digest_test.sh` nach den übrigen Fällen mit Exit 75 (SKIP, den `--strict` rot zählt) statt grün. Der Index-Lesefehler in `test_vm.py` (rsync-Exclude-Test) wird ein Fehlschlag mit Grund oder ein Skip, den `run.sh` als Pflicht-Skip wertet; welche Form, entscheidet der Bau nach `test_skip_is_required` in `run.sh`.
Beweis: Testcode-Audit 2026-12-09 THX-12 · main@970875b74 scripts/tests/log_digest_test.sh:237-239, scripts/vm/tests/test_vm.py:1636
Verify: bash scripts/dev/verify.sh scripts --strict -- log_digest_test
Doku: keine (Testverhalten)
Abhängt von: T1

### T3 — R-2431: Tests für format-file.sh, bake.sh und forget-webgui-cert.php  [x]
Komponente: scripts · Dateien: scripts/tests/dev_vm_helpers_test.sh, scripts/tests/run.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- dev_vm_helpers_test) @e8190acbd 2026-12-15T14:04:48+01:00
Review: approve (.ah-out/review/kern-harness-19/T3.verdict.json)
Änderung: Neue Testdatei (SPDX-Header per `reuse annotate`) mit Shims auf PATH: format-file.sh (Pfad als Argument und aus Hook-JSON, fehlende Datei, Formatierer je Endung, immer Exit 0), bake.sh (falsches Profil Exit 2, Exit von `vm.py bake` wird durchgereicht, Erfolgszeile). Registriert in `AH_SCRIPT_TESTS_DEFAULT`. Die PHP-Datei nur mit einem lokal verfügbaren Interpreter, sonst eine eigene Roadmap-Zeile (Spec, Trade-offs).
Beweis: Testcode-Audit 2026-12-09 THX-15 · main@970875b74 scripts/dev/format-file.sh:1, scripts/vm/bake.sh:1, scripts/vm/opnsense/forget-webgui-cert.php:1
Verify: bash scripts/dev/verify.sh scripts --strict -- dev_vm_helpers_test
Doku: keine (neuer Test)

### T4 — R-2432: Sperr-Test ohne feste Frist  [x]
Komponente: scripts · Dateien: scripts/dev/tests/test_roadmap.py
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- log_digest_test) @ea059bde6 2026-12-15T14:10:48+01:00
Review: approve (.ah-out/review/kern-harness-19/T4.verdict.json)
Änderung: `test_a_writer_waits_for_the_lock` wartet nicht mehr fest eine Sekunde, sondern auf ein Signal, dass der Schreiber die Sperre angefragt hat (etwa über einen Marker oder `/proc/<pid>/wchan` bzw. die Sperrliste), und prüft erst dann, dass er wartet. Gegenprobe: ein Schreiber ohne Sperre macht den Test rot.
Beweis: Testcode-Audit 2026-12-09 THX-16 · main@970875b74 scripts/dev/tests/test_roadmap.py:608
Verify: bash scripts/dev/verify.sh scripts --strict -- log_digest_test
Doku: keine (Test)

## Entscheidungen
- Kevins Annahme der Harness-Zeilen am 2026-12-09 ist sein Wort für diese Harness-Änderungen (CLAUDE.md §4).
- Verschoben nach kern-harness-20 (Überlappung mit offenen Branches): R-2276, R-2277, R-2384, R-2424, R-2425, R-2426, R-2429, R-2430.
- T3: forget-webgui-cert.php bleibt ohne Test, weder Dev-Box noch CI haben einen PHP-Interpreter; eigene Zeile R-2523.
