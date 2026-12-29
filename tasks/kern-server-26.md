<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-26 — Task-Ledger
Status: geplant · Branch: feature/kern-server-26 · Review: pro Task
Spec: docs/features/kern-server-26.md (Roadmap R-0902)
Heavy: linux-full — Server-API der Anmeldung
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-0902: angenommen, Antworten je Benutzername verzögern statt Konto sperren; jetzt bauen.

## Tasks

### T1 — R-0902: Limit je Name und Adresse, Verzögerung je Name  [ ]
Komponente: server · Dateien: apps/server/app/modules/users/auth_router.py, apps/server/tests/test_login_name_limit.py, docs/developer/server.html, docs/en/developer/server.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-server-26.md
Änderung: Zwei Zähler je Benutzername nach der Spec; das Warten in einer asynchronen Dependency. Neue Tests ohne echte Wartezeit.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py tests/test_login_brute_force.py tests/test_rate_limit.py tests/test_users.py tests/test_cert_user_binding.py tests/test_password_change.py tests/test_auth.py tests/test_auth_query_count.py tests/test_openapi_snapshot.py
Doku: docs/developer/server.html und docs/developer/api-reference.html DE+EN, changelog.d/kern-server-26.md

### T2 — R-0902: 429 je Name über der Obergrenze  [?] (Soll ein Name ab dem elften Versuch je Minute aus unbekannten Adressen mit 429 antworten? Empfehlung: ja)
Komponente: server · Dateien: apps/server/app/modules/users/auth_router.py, apps/server/tests/test_login_name_limit.py, docs/developer/server.html, docs/en/developer/server.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Änderung: Ab dem elften Versuch je 60 s aus unbekannten Adressen 429 statt 7,5 s Wartezeit; bekannte Adressen unverändert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py tests/test_login_brute_force.py
Doku: docs/developer/server.html und docs/developer/api-reference.html DE+EN
Abhängt von: T1
