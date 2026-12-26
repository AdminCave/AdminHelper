# klein-nachlese-37 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-37 · Review: am Ende
Spec: docs/features/klein-nachlese-37.md (Roadmap R-2598)
Heavy: none — Beispiele, Doku und Tests, kein Produktcode
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Hook-Beispiele, keyPath-Regel, Docstring, serverName-Test (R-2598)  [x]
Komponente: server · Dateien: docs/examples/webhook_add_connection.py, docs/examples/webhook_http_import.py, docs/developer/hooks.html, docs/en/developer/hooks.html, docs/en/developer/server.html, apps/server/tests/test_schema_limits.py, apps/server/tests/test_audit_after_sync.py, changelog.d/kern-frp-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_audit_after_sync.py tests/test_schema_limits.py tests/test_hook_examples.py) @1ffc2d5c7 2026-12-26T00:49:06+01:00
Review: am Ende (Branch-Review)
Änderung: Kopf der zwei Beispiele sagt, was der Webhook-Aufrufer bei `raise` bekommt; Hook-Anleitung nennt die keyPath-Regel (DE+EN); Docstring nennt beide Altwert-Fälle; Test für `serverName` der Aktivierung bei gleichzeitig gelöschtem Server; Satz und Changelog-Titel richten.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit_after_sync.py tests/test_schema_limits.py tests/test_hook_examples.py
Doku: docs/developer/hooks.html DE+EN · docs/en/developer/server.html

### T2 — Fristen in zwei Discovery-Tests (R-2598)  [x]
Komponente: agent · Dateien: apps/agent/internal/discovery/discovery_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/discovery/) @1ecc34445 2026-12-26T00:50:12+01:00
Review: am Ende (Branch-Review)
Änderung: Die 300-ms-Frist wird 2 s, mit Kommentar, dass die Frist selbst geprüft wird; das `sleep` von 1 s bekommt den Kommentar, warum es keine Bedingung zum Abfragen gibt.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/discovery/
Doku: keine (nur Test)
