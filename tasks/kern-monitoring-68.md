# Monitoring: Dämpfung je Stufe — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-68 · Review: pro Task
Spec: docs/features/kern-monitoring-68.md (Roadmap R-2013)
Heavy: linux-full — Alembic-Revision des Monitoring-Dienstes, die der Stack beim Start fährt
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2013: Stufenzähler und Obergrenze in der Dämpfung  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_engine.py, apps/monitoring/app/models.py, apps/monitoring/alembic/versions/d5f7a9c1e3b6_state_stage_count.py, apps/monitoring/tests/test_damping_per_stage.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_damping_per_stage.py) @65e717680 2026-12-23T11:48:30+01:00
Review: approve (.ah-out/review/kern-monitoring-68/T1.verdict.json)
Änderung: Revision auf c4e6a8b0d2f5 legt `monitor_states.stage_count` an (Integer, NOT NULL, Default 0); `_damp` zählt `stage_count` gegen `last_raw_status` und hält einen Stufenwechsel eines bestehenden Problems, bis `stage_count ≥ consecutive_fails` oder `fail_count ≥ 2 × consecutive_fails` mit schlimmerem Rang (Spec, Regel); `_write_state` schreibt beide Felder. Neue Datei mit SPDX-Header.
Beweis: Projekt-Audit 2026-12-09 (MOE-12) · check_engine.py `_damp`/`effective_status`: nach 3× warning schlägt 1× critical durch · Dedup-Key: bug:monitoring:check_engine.py:audit-2026-12-09-moe-12
Test: die vier Beispiele der Spec über `apply_result` (erst rot: 3× w, 1× c → critical heute), dazu NULL in `last_raw_status` wie heute, `same_run` zählt nicht weiter, Erholung unverändert; Migration up/down.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_damping_per_stage.py
Doku: → T2

### T2 — Doku: Dämpfung je Stufe  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-68.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @506e44533 2026-12-23T11:53:41+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Admin-Doku (Dämpfungs-Parameter) und Entwickler-Doku (`apply_result`, `stage_count`, `last_raw_status`) DE + EN; CHANGELOG-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

## Entscheidungen
- T1: Ein Ergebnis, das schon gezählt wurde (`same_run`), entscheidet so wie beim ersten Mal. Den Stufenhalt umgehen kann nur eine stille Neubewertung, die das Ergebnis ändert (Fund des reviewers in Runde 1).
- T1: `test_migrations_smoke.py` läuft mit `verify.sh monitoring` nur als test-skip, weil dort kein `DATABASE_URL` gesetzt ist. Deshalb bleibt das Verify bei `test_damping_per_stage.py`. Der Postgres-Lauf über beide Dateien gegen die Test-DB des Worktrees steht im Commit-Body. Die Lücke im Harness ist als R-2554 zurückgestellt.
- T1: Die dritte Prüfrunde gilt nur der Verify-Zeile im Ledger. Der Code-Baum ist derselbe, den Runde 2 freigegeben hat. Grundlage ist Kevin 2026-12-23: „Du darfst alles entscheiden.“
