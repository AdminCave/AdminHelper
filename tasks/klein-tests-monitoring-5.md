<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-5 — Testcode-Audit Monitoring, Teil A — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-5 · Review: pro Task
Spec: docs/features/klein-tests-monitoring-5.md (Roadmap R-2297, R-2299, R-2394, R-2395, R-2396)
Heavy: none — nur Python-Testcode unter apps/monitoring/tests, kein Stack-, Gateway-, PKI-Produkt- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2297 — Bedingungswarten auf 30 s, Fristtests benannt (TMA-09)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_victoria.py, apps/monitoring/tests/test_scheduler.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @ce94621b8 2026-12-09T22:51:11+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-5/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMA-09 · apps/monitoring/tests/test_victoria.py:241 · Dedup-Key: ref:monitoring:test_victoria.py:testaudit-2026-12-09-tma-09
Semantik: `.claude/rules/testing.md`, Punkt „Fristen“: „Ein Test wartet auf eine Bedingung mit einer Obergrenze von mindestens 30 s (Abfrage in kurzen Abständen) […] Ausgenommen ist ein Test, der die Frist selbst prüft; er sagt das in einem Kommentar.“
Änderung: In `test_victoria.py` steigen die sechs `entered.wait(5)`/`first_done.wait(5)`, die `join(5)`/`join(10)` und die `release.wait(10)` der Handler auf 30 s; `caller.join(0.5)` mit `assert not caller.is_alive()` prüft die Frist selbst (`write()` kehrt zurück, während der POST hängt) und trägt dazu einen Kommentar, ebenso `close(timeout=0.1)`. In `test_scheduler.py` fallen die 5-s-Toleranzen weg, wenn `add_check` die Uhr einspritzbar liest, sonst bleiben sie mit Kommentar. Gegenprobe: ein `write()`, das auf den POST wartet, macht den Fristtest weiter rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_victoria.py tests/test_scheduler.py
Doku: keine (nur Tests)

### T2 — R-2394 — drei „wirft nicht“-Tests prüfen Rückgabe und Aufruf (TMA-13)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_alerter_hub.py, apps/monitoring/tests/test_scheduler.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @dfd5fafec 2026-12-09T22:52:31+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-5/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMA-13 · apps/monitoring/tests/test_alerter_hub.py:192 · Dedup-Key: ref:monitoring:test_alerter_hub.py:testaudit-2026-12-09-tma-13
Semantik: keine Stelle in docs/ — der fehlende Test selbst ist der Fund (`emit_to_hub` gibt `False` zurück, wenn der Push scheitert; `app/alerter.py:621,651`)
Änderung: `test_best_effort_swallows_errors` und `test_non_2xx_response_does_not_raise` verlangen `emit_to_hub(...) is False`; `test_remove_check_is_idempotent` verlangt, dass `remove_job` mit `mon_some-check-id` aufgerufen wurde. Gegenprobe: ein `emit_to_hub`, das bei einer Ausnahme `True` zurückgibt, macht den Test rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alerter_hub.py tests/test_scheduler.py
Doku: keine (nur Tests)

### T3 — R-2395 — Logzeile über Logger, Ebene und Check-ID (TMA-14)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_execute_check.py, apps/monitoring/tests/test_central_net.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @7e91d082b 2026-12-09T22:53:25+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-5/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMA-14 · apps/monitoring/tests/test_scheduler.py:215 · Dedup-Key: ref:monitoring:test_scheduler.py:testaudit-2026-12-09-tma-14
Semantik: keine Stelle in docs/ — Konvention für neue Strings ist Englisch (Memory english-user-facing-strings), ein deutscher Logtext ist Altbestand
Änderung: `test_a_transition_whose_commit_fails_is_not_logged` prüft die Fehlerzeile über Logger `monitor.engine`, Ebene ERROR und die Check-ID statt über den wörtlichen Text. In `test_central_net.py` tragen `_next_start` und `_last_mail` einen Kommentar, dass sie der einzige Beobachter der Speicherbegrenzung sind. `_job_defaults` und `client._thread` bleiben (kein öffentlicher Zugang; eine Konstante `JOB_DEFAULTS` wäre Produktcode). Gegenprobe: eine Fehlerzeile auf Ebene WARNING macht den Test rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_execute_check.py tests/test_central_net.py
Doku: keine (nur Tests)

### T4 — R-2396 — Platzhalter nach RFC 5737 (TMA-15)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_check_configs.py, apps/monitoring/tests/test_central_rdap.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @650becb6f 2026-12-09T22:55:28+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-5/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMA-15 · apps/monitoring/tests/test_check_configs.py:65 · Dedup-Key: ref:monitoring:test_check_configs.py:testaudit-2026-12-09-tma-15
Semantik: keine Stelle in docs/ — Konvention aus Memory test-placeholder-ips-rfc5737 (neue Test-Adressen nur 192.0.2.x, 198.51.100.x, 203.0.113.x)
Änderung: `10.0.0.1` und `10.0.0.2` in den fünf Stellen von `test_check_configs.py` werden `192.0.2.1` und `192.0.2.2`. In `test_central_rdap.py` bleibt `example.de` (die Registry-Zuordnung braucht die TLD `de`) und trägt einen Kommentar dazu.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_check_configs.py tests/test_central_rdap.py
Doku: keine (nur Tests)

### T5 — R-2299 — Golden-Dateien des Agenten laufen durch die Checker (TMA-11)  [~] (verschoben: der Test liest Dateien unter apps/agent und braucht einen Eintrag im Scope monitoring von .github/scripts/ci_changes.py (Harness, Kevins Bereich); ohne ihn ist test_ci_changes in der Server-Suite rot)
Komponente: monitoring · Dateien: apps/monitoring/tests/test_agent_golden_reports.py
Beweis: Testcode-Audit 2026-12-09 TMA-11 · apps/monitoring/tests/test_smart_checker.py:38 · Dedup-Key: ref:monitoring:test_smart_checker.py:testaudit-2026-12-09-tma-11
Semantik: `apps/agent/internal/monitor/report_golden_test.go:20-25`: „The report's wire contract (R-0688): each block as the monitoring service receives it, held in testdata/report/<name>.json.“
Änderung: Neue Datei (SPDX): je Golden-Datei von `smart`, `zfs`, `docker`, `proxmox`, `system_state` und ihren „unavailable“-Formen liest der Test sie aus `apps/agent/internal/monitor/testdata/report/` (fehlt sie, ist er rot, nicht übersprungen) und schickt sie durch den zuständigen Checker: kein Wurf, der erwartete Status. Dazu je Block ein Schlüssel, der in einer Kopie umbenannt wird und das Ergebnis ändert. Gegenprobe: ein im Checker umbenanntes Feld macht den Test rot; danach zurückgesetzt.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_golden_reports.py
Doku: keine (nur Tests)

## Entscheidungen
- 2026-12-09: T5 verschoben. Der Test (25 Fälle, Gegenprobe rot/grün gefahren) liest Golden-Dateien unter apps/agent; `apps/server/tests/test_ci_changes.py` wird dadurch rot, solange der Scope `monitoring` in `.github/scripts/ci_changes.py` sie nicht nennt. Harness-Pfad, Kevins Wort nötig (CLAUDE.md §4).
