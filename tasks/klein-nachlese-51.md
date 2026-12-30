# klein-nachlese-51 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-51 · Review: am Ende
Spec: docs/features/klein-nachlese-51.md (Roadmap R-2649)
Heavy: none — nur Server-Tests
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Nits an den Server-Tests (R-2649)  [x]
Komponente: server · Dateien: apps/server/tests/test_monitoring_proxy_audit.py, apps/server/tests/test_frps_policy_live.py, apps/server/tests/test_openapi_string_bounds.py, apps/server/tests/test_scheduler_reconcile.py, apps/server/tests/test_update_null_matrix.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_monitoring_proxy_audit.py tests/test_frps_policy_live.py tests/test_openapi_string_bounds.py tests/test_scheduler_reconcile.py tests/test_update_null_matrix.py) @e7553b2ec 2026-12-30T12:44:58+01:00
Review: am Ende (Branch-Review)
Änderung: Genauer Statuscode im Audit-Test, Gegenprobe zur Visitor-Konfiguration mit Grund der Ablehnung, Formate-Kommentar berichtigen (und die unbegrenzten Formate aus der Ausnahme nehmen, wenn kein Feld daran hängt), Scheduler-Shutdown begründen, in der Null-Matrix optionale Felder beim Anlegen füllen und die Incident-Stummschaltung ergänzen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_monitoring_proxy_audit.py tests/test_frps_policy_live.py tests/test_openapi_string_bounds.py tests/test_scheduler_reconcile.py tests/test_update_null_matrix.py
Doku: keine (nur Tests)

### T2 — Funde der Abschlussprüfung (R-2649)  [x]
Komponente: server · Dateien: apps/server/tests/test_openapi_string_bounds.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_openapi_string_bounds.py) @672e164c7 2026-12-30T12:49:58+01:00
Review: am Ende (Branch-Review)
Änderung: Auch `date` ist nicht längenbegrenzt und zählt nicht mehr als begrenzt; Modul-Docstring nennt die zwei später dazugekommenen Einträge; die Einträge stehen sortiert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_openapi_string_bounds.py
Doku: keine (nur Tests)

## Entscheidungen
- 2026-12-30: `date-time`, `time` und `date` zählen nicht als längenbegrenzt, obwohl zwei Request-Felder (`mute.until`) an `date-time` hängen; sie stehen in `_KNOWN_UNBOUNDED` (strenger als die Ausnahme zu behalten), Produktlücke als R-2671.
