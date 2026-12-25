<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-skripte-2 — Skript-Tests härten

Zug der Klein-Session (Roadmap R-2375, R-2376, R-2377, R-2380, R-2421, R-2422, R-2423; Quelle: Testcode-Audit
2026-12-09, TSH-14..TSH-23). Nur Testcode unter `scripts/tests/`, kein Produktcode, keine Harness-Datei aus
`scripts/dev/review-risk.txt`.

## Problem je Zeile
- **R-2375:** `repo_build_test.sh` prüft `Valid-Until` nur auf die Datumsform; eine Änderung der 180 Tage bliebe grün.
- **R-2376:** `sse_push_e2e.sh` nutzt feste Ports/Containernamen, Logs unter festem `/tmp`-Namen, schläft fest 2 s und
  gibt dem Empfang 5 s (Regel: Abfragen mit mindestens 30 s Obergrenze).
- **R-2377:** Sieben `until_ok`-Fristen in `integration_stack_test.sh` liegen unter 30 s; `apk add` holt mitten im Test
  ein Paket aus dem Netz, ein Netzfehler sähe wie ein Produktfehler aus.
- **R-2380:** `e2e_teardown` beendet per `pkill -9 -f` jeden Prozess des Nutzers mit `tauri-driver` oder
  `target/debug/adminhelper` in der Kommandozeile, auch in Suiten ohne Desktop-App.
- **R-2421:** Negierte Assertions `erzeuger | grep -q … && bad || ok` unter `pipefail`: ein SIGPIPE des Erzeugers läse
  sich als „kein Treffer“.
- **R-2422:** Als root entfällt „non-root refused“ in `agent_install_bsd_test.sh` ohne SKIP und Zähler.
- **R-2423:** Platzhalter-Adressen außerhalb RFC 5737 in sieben Testdateien; eine liegt in einem privaten /24, das einem
  echten Labornetz entsprechen kann (Wert hier nicht wiederholt).

## Ziel und Nicht-Ziele
Jede Zeile bekommt ihren Test oder ihre Härtung, mit Gegenprobe. Kein neuer Produktcode, kein Umbau der Suiten.

## Betroffene Dateien
`scripts/tests/repo_build_test.sh`, `sse_push_e2e.sh`, `integration_stack_test.sh`, `lib_e2e_stack.sh` (+
`lib_e2e_stack_test.sh`), `heavy_test.sh`, `ledger_test.sh`, `agent_install_bsd_test.sh`, `review_scripts_test.sh`,
`upgrade_path_test.sh`, `session_status_test.sh`, `iter_flags_test.sh`, `vm_wrappers_test.sh`, `multibox_test.sh`.

## Aus dem Zug genommen (Gate-Bericht)
- R-2074, R-2190: Desktop-Zeilen, in `klein-tests-desktopui-2` (E2E braucht Display; `terminal_write` ist IPC-Vertrag).
- R-2206, R-2083: `blockiert`, Kevins Entscheidung zu sichtbarem Verhalten.
- R-2420: `scripts/tests/run.sh` ist Harness-Pfad, `blockiert` bis Kevins Wort.
- R-2374: `blockiert`; seit #784 lädt das Gateway selbst nach, der Test braucht einen Stack-Lauf auf einer VM.
- R-2378, R-2379: in `klein-ci-restore-1` (Signier-Wrapper-Test und `nightly.yml` sind Kevin-Merge-Pfade).

## Doku-Impact
Keine (Testcode). Changelog-Fragment `changelog.d/klein-tests-skripte-2.md` für den sichtbaren Teil (Teardown beendet
fremde Prozesse nicht mehr).

## Risiken
`integration_stack_test.sh` und `sse_push_e2e.sh` laufen nur mit Docker: `Heavy: linux-full` (nächtlicher Sammellauf);
`sse_push_e2e.sh` wird zusätzlich von Hand gefahren (Dev-Box hat Docker). Erwartungswerte in den Tests, die
Platzhalter-Adressen vergleichen, ziehen mit.

## Offene Fragen
Keine.
