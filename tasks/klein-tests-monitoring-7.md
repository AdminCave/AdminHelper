<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-7 — Testcode-Audit Monitoring, Teil G — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-7 · Review: pro Task
Spec: docs/features/klein-tests-monitoring-7.md (Roadmap R-2309, R-2310, R-2311, R-2312, R-2313, R-2398)
Heavy: none — nur pytest-Testcode unter apps/monitoring/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2309 — `fetch_inventory` hat Tests für jeden Fehlerweg  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_tag_sync.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @d196cae6b 2026-12-14T11:14:23+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-13 · test_tag_sync.py:291-307, app/tag_sync.py:53-74 · Dedup-Key: ref:monitoring:test_tag_sync.py:testaudit-2026-12-09-tmb-13
Änderung: Fünf Tests mit `httpx.MockTransport` (Muster `test_api_error_texts.py:286-300`): 200 mit Liste liefert sie, Status 500, 200 mit Objekt und Verbindungsfehler liefern `None`, ohne `SERVER_HUB_URL` oder Key kein Request; dazu Header `X-Internal-Key` und `follow_redirects=False` am gesendeten Request. Gegenprobe: `return data if isinstance(data, list) else None` zu `return data` und `return None` im Fehlerzweig zu `return []` lassen die Tests rot werden.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_tag_sync.py
Doku: keine (nur Tests)

### T2 — R-2310 — Unassign-Route hat ihren Erfolgsfall  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_templates_router.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @ffe972fb4 2026-12-14T11:16:00+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-14 · test_api_error_texts.py:250-257, app/routers/templates.py:471-489 · Dedup-Key: ref:monitoring:test_templates_router.py:testaudit-2026-12-09-tmb-14
Änderung: Router-Test: eine Vorlage mit Check an zwei Servern zuweisen, `DELETE …/assign/srv-1` gibt 204, `GET /checks?server_id=srv-1` ist leer, die Zuweisung ist weg, ein zweiter `DELETE` gibt 404, die Checks von srv-2 bleiben. Gegenprobe: `remove_template(db, template_id, server_id)` in der Route auskommentieren.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_templates_router.py
Doku: keine (nur Tests)

### T3 — R-2311 — Interne Routen lehnen einen gültigen Agent-Key ab  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_internal_key_routes.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @e2486f774 2026-12-14T11:18:10+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-15 · test_internal_key_routes.py:70-76 · Dedup-Key: ref:monitoring:test_internal_key_routes.py:testaudit-2026-12-09-tmb-15
Änderung: Derselbe Routen-Lauf ein zweites Mal mit einem in der Test-DB angelegten Agent-Key im Header `X-API-Key`: 401 überall außer der ausgeschriebenen Menge `_AGENT` (`GET /agent/{server_id}/plan`, `POST /agent/{server_id}/report`, `/agent/{server_id}/state`, soweit sie `require_agent` tragen; die Menge gegen die Routen prüfen). Gegenprobe: `require_internal` einer Admin-Route durch `require_agent` ersetzen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_internal_key_routes.py
Doku: keine (nur Tests)

### T4 — R-2312 — Prozess-Globale werden in jedem Test zurückgesetzt  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/conftest.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_pagination.py, apps/monitoring/tests/test_service_process_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @e09068bdc 2026-12-14T11:28:59+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-16 · conftest.py:200-205, test_agent_report.py:37-65,1164-1177 · Dedup-Key: ref:monitoring:test_agent_report.py:testaudit-2026-12-09-tmb-16
Änderung: Der Reset von `_last_reports`, `_series_names`, `_drops_logged` und `_check_all_at` wandert aus der `conftest`-Fixture `client_db` in eine autouse-Fixture; die drei lokalen `client_db`-Kopien behalten ihre Auth-Überschreibungen (`test_pagination.py` überschreibt `require_agent` bewusst nicht). `test_agent_report.py:1169` setzt `_last_reports` über `monkeypatch.setattr` statt direkt. Gegenprobe: umgekehrte Dateireihenfolge (`-p no:randomly` mit `test_agent_report.py` hinter `test_agent_load_shed.py`) und die autouse-Fixture entfernt zeigt den Unterschied.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py tests/test_pagination.py tests/test_service_process_checker.py tests/test_agent_load_shed.py
Doku: keine (nur Tests)

### T5 — R-2313 — `test_ssrf.py` mit großzügigen Fristen und ohne echten Resolver  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_ssrf.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @6bdce9e80 2026-12-14T11:31:19+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-17 · test_ssrf.py:57,118-122,151-156,169 · Dedup-Key: ref:monitoring:test_ssrf.py:testaudit-2026-12-09-tmb-17
Änderung: Die Wanduhrschranken `< 0.5` werden `< 4` (bei `_DNS_TIMEOUT_S = 5` beweist das dasselbe: ein blockierter Pool kostet 5 s), die `acquire(timeout=5)` werden `timeout=30`, `http://nonexistent.invalid.example` läuft über einen gepatchten `getaddrinfo` mit `socket.gaierror`. Gegenprobe: ein blockierter Pool (Semaphore ohne Freigabe) lässt den `< 4`-Test rot werden.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_ssrf.py
Doku: keine (nur Tests)

### T6 — R-2398 — Testname sagt, was der Test prüft  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_template_overrides.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @a295d537f 2026-12-14T11:32:13+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-7/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-19 · test_template_overrides.py:239-249 · Dedup-Key: ref:monitoring:test_template_overrides.py:testaudit-2026-12-09-tmb-19
Änderung: `test_toggle_marks_enabled_and_toggling_back_clears_it` heißt `test_toggle_is_a_skip_and_marks_no_override`. Reiner Rename, keine Gegenprobe nötig; der Lauf zeigt den Test unter dem neuen Namen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_template_overrides.py
Doku: keine (nur Tests)

## Entscheidungen
