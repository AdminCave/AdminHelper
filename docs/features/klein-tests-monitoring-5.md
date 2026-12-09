<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-5 — Testcode-Audit Monitoring, Teil A (R-2297, R-2299, R-2394, R-2395, R-2396)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `monitoring-a` (`.ah-out/audit/tests/monitoring-a.md`, lokal). Nur Tests;
kein Produktcode, keine API, keine Migration.

## Problem
- **R-2297 (TMA-09):** Bedingungs-Wartezeiten von 0,5 s und 5 s in `test_victoria.py` und 5-s-Toleranzen gegen die
  echte Uhr in `test_scheduler.py`, entgegen `.claude/rules/testing.md` (Fristen).
- **R-2299 (TMA-11):** Die Checker-Tests bauen Agent-Reports von Hand; die Golden-Dateien des Agenten
  (`apps/agent/internal/monitor/testdata/report/`) liest kein Monitoring-Test. Benennt der Agent ein Feld um und
  schreibt `go test -update` die Golden-Datei neu, bleibt die Monitoring-Suite grün.
- **R-2394 (TMA-13):** Drei Tests prüfen nur „wirft nicht“; der Rückgabewert von `emit_to_hub` (steuert den
  Glocken-Slot) und der Aufruf von `remove_job` bleiben offen.
- **R-2395 (TMA-14):** Zusicherungen auf wörtlichen deutschen Logtext (`execute_check(c1) fehlgeschlagen`) statt auf
  Logger, Ebene und Check-ID.
- **R-2396 (TMA-15):** Platzhalter `10.0.0.1`/`10.0.0.2` in `test_check_configs.py` statt RFC 5737.

## Ziel & Nicht-Ziele
Ziel: jede Zeile als Test, der grün ist und den Fund fängt (Gegenprobe je neuem Beweis-Instrument). Nicht-Ziele:
Produktcode ändern, `ci.yml` (Pfadfilter `changes`) ändern, neue Test-Abhängigkeiten.

**Nicht in diesem Zug (zurückgestellt, `--until` die Produkt-Zeile):** R-2239 (R-1947), R-2251 (R-1957), R-2252
(R-1958), R-2293 (R-1947), R-2294 (R-1955), R-2295 (R-1959), R-2296 (R-2009, R-2010, R-2011), R-2298 (R-2008, R-2012),
R-2393 (R-2139), R-2299 (Eintrag im Scope `monitoring` von `.github/scripts/ci_changes.py`, Harness). Ihre Tests wären bis zur Produkt-Korrektur rot, und ein roter Stand wird nicht committet
(CLAUDE.md §7); sie bauen nach der Korrektur.

## Betroffene Komponenten & Dateien
Nur `apps/monitoring/tests/`: neu `test_agent_golden_reports.py`; geändert `test_victoria.py`, `test_scheduler.py`,
`test_alerter_hub.py`, `test_execute_check.py`, `test_central_net.py`, `test_check_configs.py`, `test_central_rdap.py`.

## Entscheidungen im Zuschnitt
- R-2297: Bedingungswarten steigen auf 30 s (der Handler gibt seine Freigabe-Frist mit frei); Tests, die die Frist
  selbst prüfen (`write()` kehrt zurück, während der POST hängt; `close(timeout=0.1)`), sagen das im Kommentar. Die
  5-s-Toleranzen in `test_scheduler.py` fallen weg, wenn `add_check` die Uhr einspritzbar liest; sonst bleibt die
  Toleranz mit Kommentar.
- R-2299: gebaut und mit Gegenprobe grün, aber nicht in diesem Zug: der Test liest Golden-Dateien unter `apps/agent`,
  und `test_ci_changes` (Server-Suite) verlangt, dass jeder Pfad, den ein Python-Test nennt, im Scope seiner Suite
  liegt. Ohne Eintrag `apps/agent/internal/monitor/testdata/report/**` im Scope `monitoring` bliebe die PR-CI rot und
  liefe die Monitoring-Suite bei einer reinen Golden-Änderung nicht. Der Scope liegt im Harness (CLAUDE.md §4):
  Kevins Entscheidung; die Zeile ist `zurückgestellt`.
- R-2395: nur die Logzeile wird auf Logger, Ebene und Check-ID umgestellt. `_job_defaults`, `_next_start`,
  `_last_mail` und `_thread` haben keinen öffentlichen Zugang; für `_job_defaults` bräuchte es eine Modulkonstante im
  Produktcode, die übrigen sind der einzige Beobachter der Speicherbegrenzung und tragen ein Warum-Kommentar.

## Doku-Impact
Keine (nur Testcode).

## Risiken & Rollback
Gering: reine Tests. Der Vertragstest ist ein neues Beweis-Instrument und braucht eine Gegenprobe, sonst prüft er sich
selbst. Rollback je Task `git revert`.

## Offene Fragen
Keine.
