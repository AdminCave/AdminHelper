# klein-nachlese-37 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-37 · Review: am Ende
Spec: docs/features/klein-nachlese-37.md (Roadmap R-2598)
Heavy: none — Beispiele, Doku und Tests, kein Produktcode
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Hook-Beispiele, keyPath-Regel, Docstring, serverName-Test (R-2598)  [ ]
Komponente: server · Dateien: docs/examples/webhook_add_connection.py, docs/examples/webhook_http_import.py, docs/developer/hooks.html, docs/en/developer/hooks.html, docs/en/developer/server.html, apps/server/tests/test_schema_limits.py, apps/server/tests/test_audit_after_sync.py, changelog.d/kern-frp-18.md
Änderung: Kopf der zwei Beispiele sagt, was der Webhook-Aufrufer bei `raise` bekommt; Hook-Anleitung nennt die keyPath-Regel (DE+EN); Docstring nennt beide Altwert-Fälle; Test für `serverName` der Aktivierung bei gleichzeitig gelöschtem Server; Satz und Changelog-Titel richten.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_audit_after_sync.py tests/test_schema_limits.py tests/test_hook_examples.py
Doku: docs/developer/hooks.html DE+EN · docs/en/developer/server.html

### T2 — Fristen in zwei Discovery-Tests (R-2598)  [ ]
Komponente: agent · Dateien: apps/agent/internal/discovery/discovery_test.go
Änderung: Die 300-ms-Frist wird 2 s, mit Kommentar, dass die Frist selbst geprüft wird; das `sleep` von 1 s bekommt den Kommentar, warum es keine Bedingung zum Abfragen gibt.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/discovery/
Doku: keine (nur Test)
