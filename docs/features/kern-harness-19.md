<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-19 — Harness-Nachlese aus dem Testcode-Audit (Teil 1)

Roadmap: R-2427, R-2428, R-2431, R-2432 (Testcode-Audit 2026-12-09, Kevin 2026-12-09 angenommen).

## Problem je Zeile
- **R-2427** — `scripts/dev/log-digest.sh:87-93` lässt nach der Summary-Zeile von `run.sh` nur `required (strict)`,
  `strict-failed`, `artifact` und `failed` zu. `run.sh:1174` schreibt bei `--exclude` zusätzlich `excluded: …`;
  der Digest hält die Summary dann für fremde Ausgabe und meldet „no closing summary“ bei einem vollständigen Lauf.
- **R-2428** — zwei Tests überspringen still: der mawk-Zweig in `scripts/tests/log_digest_test.sh:238` gibt ohne
  mawk nur eine Zeile aus und endet grün (kein Exit 75, also kein SKIP für `--strict`); `scripts/vm/tests/test_vm.py:1636`
  überspringt bei einem Lesefehler des Git-Index, ohne dass der Skip als Pflicht-Skip zählt.
- **R-2431** — `scripts/dev/format-file.sh`, `scripts/vm/bake.sh` und `scripts/vm/opnsense/forget-webgui-cert.php`
  haben keinen Test.
- **R-2432** — `scripts/dev/tests/test_roadmap.py:608` wartet fest eine Sekunde vor der Negativ-Assertion „der
  Schreiber wartet auf die Sperre“; die Frist kann den Test nur falsch grün machen (ein Schreiber, der die Sperre
  ignoriert, aber langsamer startet, besteht).

## Ziel und Nicht-Ziele
Jede der vier Stellen beweist, was sie behauptet, oder sagt, dass sie es nicht tut. Keine neuen Harness-Funktionen,
kein Umbau von `run.sh` außer der Registrierung einer neuen Testdatei.

## Betroffene Komponenten und Dateien
Komponente `scripts`: `scripts/dev/log-digest.sh`, `scripts/tests/log_digest_test.sh`, `scripts/vm/tests/test_vm.py`,
`scripts/dev/format-file.sh` (nur lesend), `scripts/vm/bake.sh` (nur lesend), eine neue Testdatei unter
`scripts/tests/` samt Eintrag in `AH_SCRIPT_TESTS_DEFAULT` (`scripts/tests/run.sh:753`), `scripts/dev/tests/test_roadmap.py`.

## Datenmodell, API, Migrationen
Keine.

## Externe Integrationen
Keine. PHP läuft nur auf der OPNsense-Box; weder die Dev-Box noch die CI haben `php`.

## Trade-offs und Alternativen
- R-2431, PHP-Datei: ein hermetischer Test braucht einen PHP-Interpreter. Empfehlung: der Test prüft die Datei mit
  `php`, wenn vorhanden, und meldet sonst einen SKIP (Exit 75), den `--strict` rot zählt — das wäre auf jeder Box rot.
  Daher: Format-File und Bake bekommen ihre Tests in dieser Task; die PHP-Datei bekommt einen Test nur, wenn ein
  Interpreter ohne Netz verfügbar ist, sonst eine eigene Roadmap-Zeile (Entscheidung beim Bau, dokumentiert unter
  `## Entscheidungen`).
- Neue Testdatei statt `vm_wrappers_test.sh`: die liegt in einem offenen Branch (feature/klein-tests-skripte-2).
  Die Registrierung in `run.sh:753` liegt außerhalb der Hunks von feature/ci-31; vor dem PR `git merge-tree` gegen
  beide Branches.

## Risiken und Rollback
Nur Test- und Harness-Code; jede Task ein Commit, einzeln revertierbar. Risiko: ein strengerer Digest oder Test macht
einen bisher grünen Lauf rot — gewollt, wenn er vorher falsch grün war.

## Doku-Impact
Keine: die Seiten unter `docs/developer/` beschreiben den Digest nicht auf Zeilenebene; die Änderungen sind intern.

## Offene Fragen
Keine an Kevin. Nach kern-harness-20 verschoben (offene Branches ändern dieselben Dateien): R-2276, R-2277
(feature/ci-31, `scripts/tests/run.sh`), R-2424, R-2384, R-2426, R-2425, R-2429, R-2430
(feature/klein-tests-skripte-2: `ledger_test.sh`, `review_scripts_test.sh`, `iter_flags_test.sh`, `vm_wrappers_test.sh`).
