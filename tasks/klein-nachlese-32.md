<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-32 — Nachlese kern-monitoring-66/-67/-68 und kern-web-7 (R-2510, R-2513, R-2549, R-2557) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-32 · Review: pro Task
Spec: docs/features/klein-nachlese-32.md (Roadmap R-2510, R-2513, R-2549, R-2557)
Heavy: none — Tests, Kommentare und Doku in Monitoring, Web und Desktop-UI ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Monitoring-Tests: Helfer vor den Test, Kommentar zu den Barrieren (R-2557, R-2510)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_damping_per_stage.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_admin_router.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_damping_per_stage.py tests/test_exceptions_api.py tests/test_admin_router.py) @35f872bf5 2026-12-23T13:32:58+01:00
Review: approve (.ah-out/review/klein-nachlese-32/T1.verdict.json)
Änderung: `_state` steht in `test_damping_per_stage.py` vor dem ersten Test, der ihn nutzt. Die Barrieren `_meet_first` und `_Meet.token_urlsafe` sagen im Kommentar, dass mit der Sperre das Ablaufen der zwei Sekunden der Normalfall ist (der zweite Thread kommt erst nach dem ersten) und die Prüfung danach trägt. Keine Logik ändert sich.
Beweis: reviewer kern-monitoring-68 #848 (R-2557) · apps/monitoring/tests/test_damping_per_stage.py:50; reviewer kern-monitoring-66 T6+T7 (R-2510) · test_exceptions_api.py:1491, test_admin_router.py:74 · Dedup-Key: REF:monitoring:klein-nachlese-32:barrier-comments
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_damping_per_stage.py tests/test_exceptions_api.py tests/test_admin_router.py
Doku: keine (Reihenfolge und Kommentar in Tests)

### T2 — Monitoring: Entwarnung nach der Antwort belegen, Docstring ended_reason (R-2510)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/models.py, apps/monitoring/tests/test_alert_clear_after_answer.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_alert_clear_after_answer.py) @d3041e34e 2026-12-23T13:36:30+01:00
Review: approve (.ah-out/review/klein-nachlese-32/T2.verdict.json)
Änderung: Der Docstring von `MonitorException` nennt bei `ended_reason` auch `expired` (Scheduler, `scheduler.py:304`). Neuer Test: die Tag-Routen, der Tag-Abgleich (`_send_clears_in_background`) und `take_builtin_update` geben die Entwarnung weiter, nachdem die Antwort raus ist (nicht vorher, nicht gar nicht); jede Probe mit Gegenprobe, die den Aufruf an `send_all_clears` bzw. `BackgroundTasks` ausschaltet und rot zeigt. Ist ein Weg ohne Produktänderung nicht belegbar, steht er als `[~]` mit Grund, ohne Abschwächung.
Beweis: reviewer kern-monitoring-66 T3+T6 (R-2510) · apps/monitoring/app/models.py:737, apps/monitoring/app/routers/templates.py:75-90, apps/monitoring/app/tag_sync.py:208-236 · Dedup-Key: REF:monitoring:klein-nachlese-32:clears-after-answer
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_alert_clear_after_answer.py
Doku: keine (Test und Docstring)

### T3 — Monitoring: Downgrade-Test der Migration c4e6a8b0d2f5 (R-2549)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_migrations_smoke.py) @69b96a343 2026-12-23T13:39:54+01:00
Review: approve (.ah-out/review/klein-nachlese-32/T3.verdict.json)
Änderung: Ein Test fährt `c4e6a8b0d2f5` hoch (mit einer Regel, einem Objekt-State mit `last_raw_status`), dann auf `b3d5f7a9c1e4` zurück und prüft: `monitor_alert_rules.overridden_fields`, `monitor_alert_rule_tombstones` und `monitor_states.last_raw_status` sind weg, die übrigen Zeilen unverändert; ein erneutes Hochfahren gelingt.
Beweis: reviewer kern-monitoring-67 #845 c9743bc60 (R-2549) · apps/monitoring/alembic/versions/c4e6a8b0d2f5_rule_overrides_raw_status.py · Dedup-Key: REF:monitoring:klein-nachlese-32:c4e6-downgrade
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_migrations_smoke.py
Doku: keine (Test)

### T4 — Web: Users-Test prüft beim Abbrechen keinen DELETE (R-2513)  [x]
Komponente: web · Dateien: apps/web/src/pages/Users.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- Users) @194542ef5 2026-12-23T13:45:21+01:00
Review: approve (.ah-out/review/klein-nachlese-32/T4.verdict.json)
Änderung: Der Fetch-Stub merkt sich DELETE-Aufrufe; der Test „names the user in the delete question and deletes nothing when declined“ prüft, dass kein DELETE auf `/api/users/2` rausging; ein zweiter Fall bestätigt, dass er nach Zustimmung rausgeht (Gegenprobe, dass der Stub den Aufruf sieht).
Beweis: reviewer kern-web-7 T5 (R-2513) · feature/kern-web-7@ec3c21305 apps/web/src/pages/Users.test.ts:89 · Dedup-Key: REF:web:klein-nachlese-32:users-no-delete
Verify: bash scripts/dev/verify.sh web --strict -- Users
Doku: keine (Test)

### T5 — Desktop-UI: Test für die Rebaseline-Rückfrage bei smart_health (R-2549)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitorCheckModal.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/MonitorCheckModal.test.ts) @c909d563d 2026-12-23T13:56:20+01:00
Review: approve (.ah-out/review/klein-nachlese-32/T5.verdict.json)
Änderung: Ein Komponententest öffnet das Modal für einen `smart_health`-Check, löst „neu lernen“ aus und prüft, dass die Rückfrage den Text `monitoring.checkEdit.rebaselineConfirmSmart` trägt (für einen anderen Check-Typ `rebaselineConfirm`) und nach Abbruch nichts rausgeht; Gegenprobe: der Zweig in `onRebaseline` auf den allgemeinen Text gedreht, Test rot.
Beweis: reviewer kern-monitoring-67 #845 (R-2549) · apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte:102 · Dedup-Key: REF:desktop-ui:klein-nachlese-32:smart-rebaseline
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitorCheckModal.test.ts
Doku: keine (Test)

### T6 — Doku: null-422 bei PUT /templates/{id} (R-2510)  [x]
Komponente: scripts · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/klein-nachlese-32.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @1bbb4d3dd 2026-12-23T14:00:29+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Die Entwickler-Doku (DE+EN, Zeile 114 EN) nennt für den 422 bei `null` in `PUT /templates/{id}` `name`, `alert_definitions` und `check_definitions` (wie `schemas.py` sie abweist); das Changelog-Fragment nennt dasselbe und die Test-Nachlese in einem Satz (ASCII, ohne Umlaute).
Beweis: reviewer kern-monitoring-66 branch-review (R-2510) · docs/en/developer/monitoring.html:114 · Dedup-Key: REF:docs:klein-nachlese-32:template-null-422
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/klein-nachlese-32.md
Task-Review: am Ende

### T7 — Doku: Changelog-Satz zur Migration berichtigen (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: changelog.d/klein-nachlese-32.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @03f4a221f 2026-12-23T14:09:04+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Fragment-Satz „ohne Datenverlust hin und zurück“ ist falsch: der Downgrade verwirft `overridden_fields`, die Tombstones und `last_raw_status`. Der Satz sagt, dass die Migration hin und zurück läuft und dabei nur die neuen Spalten und die neue Tabelle verliert.
Beweis: reviewer branch klein-nachlese-32 (wichtig) · changelog.d/klein-nachlese-32.md:3
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/klein-nachlese-32.md
Task-Review: am Ende

## Entscheidungen
- R-2549, Teil 1 („`last_raw_status` als reserviert (R-2013) kennzeichnen“, `models.py:205`): nicht gebaut. Seit
  kern-monitoring-68 liest und schreibt die Engine die Spalte (`check_engine.py:303`, `:349`); der Kommentar beschreibt
  sie richtig. Die Zeile schließt mit T3 und T5.
- Aus dem Zug genommen (Zeilen wandern in `tasks/klein-nachlese-33.md`): R-2437 (Nit-Texte der Prüfer nicht mehr
  verfügbar), R-2509 (überlappt `feature/kern-server-22`, `dictionaries.ts`), R-2550 (Paketskript, Kern),
  R-2555 (Datenformat und Keyring-Verhalten, Kevins Bereich), R-2559 und R-2560 (Code nur auf offenen Branches),
  R-2074 (Display), R-2190 (IPC-Vertrag).
