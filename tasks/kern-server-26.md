<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-26 — Task-Ledger
Status: erledigt · Branch: feature/kern-server-26 · Review: pro Task
Spec: docs/features/kern-server-26.md (Roadmap R-0902, R-2661)
Heavy: linux-full — Server-API der Anmeldung
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29 R-0902: angenommen, Antworten je Benutzername verzögern statt Konto sperren; jetzt bauen.
- Kevin 2026-12-30 T2: ja, ab dem elften Versuch je Minute aus unbekannten Adressen 429.
- Kevin 2026-12-30 R-2661: angenommen, in diesem Zug (T3).

## Tasks

### T1 — R-0902: Limit je Name und Adresse, Verzögerung je Name  [x]
Komponente: server · Dateien: apps/server/app/modules/users/auth_router.py, apps/server/tests/test_login_name_limit.py, docs/developer/server.html, docs/en/developer/server.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-server-26.md, docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_login_name_limit.py tests/test_login_brute_force.py tests/test_rate_limit.py tests/test_users.py tests/test_cert_user_binding.py tests/test_password_change.py tests/test_auth.py tests/test_auth_query_count.py tests/test_validation_response.py tests/test_openapi_snapshot.py) @4fe51b17b 2026-12-29T17:06:48+01:00
Review: approve (.ah-out/review/kern-server-26/T1.verdict.json)
Änderung: Zwei Zähler je Benutzername nach der Spec; das Warten in einer asynchronen Dependency. Neue Tests ohne echte Wartezeit.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py tests/test_login_brute_force.py tests/test_rate_limit.py tests/test_users.py tests/test_cert_user_binding.py tests/test_password_change.py tests/test_auth.py tests/test_auth_query_count.py tests/test_validation_response.py tests/test_openapi_snapshot.py
Doku: docs/developer/server.html, docs/developer/api-reference.html, docs/admin/benutzer.html (EN users.html), docs/admin/troubleshooting.html, je DE+EN; changelog.d/kern-server-26.md

### T2 — R-0902: 429 je Name über der Obergrenze  [x]
Komponente: server · Dateien: apps/server/app/modules/users/auth_router.py, apps/server/tests/test_login_name_limit.py, docs/developer/server.html, docs/en/developer/server.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/features/kern-server-26.md, changelog.d/kern-server-26.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_login_name_limit.py tests/test_login_brute_force.py) @3082cfcbe 2026-12-30T09:46:33+01:00
Review: approve (.ah-out/review/kern-server-26/T2.verdict.json)
Änderung: Ab dem elften Versuch je 60 s aus unbekannten Adressen 429 statt 7,5 s Wartezeit; bekannte Adressen unverändert.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py tests/test_login_brute_force.py
Doku: docs/developer/server.html, docs/developer/api-reference.html, docs/admin/benutzer.html, docs/admin/troubleshooting.html, je DE+EN; changelog.d/kern-server-26.md
Abhängt von: T1

### T3 — R-2661: Eine Anmeldung zieht vom IP-Zähler nur ihre eigenen Versuche ab  [x]
Komponente: server · Dateien: apps/server/app/core/rate_limit.py, apps/server/app/modules/users/auth_router.py, apps/server/tests/test_login_name_limit.py, apps/server/tests/test_rate_limit.py, docs/admin/benutzer.html, docs/en/admin/users.html, changelog.d/kern-server-26.md, docs/features/kern-server-26.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_login_name_limit.py tests/test_login_brute_force.py tests/test_rate_limit.py tests/test_users.py tests/test_password_change.py) @80aecc1b8 2026-12-30T10:04:59+01:00
Review: approve (.ah-out/review/kern-server-26/T3.verdict.json)
Änderung: `refund()` im Backend zieht atomar den Zähler aus Name und Adresse vom IP-Zähler ab; `/login` und `/password` nutzen es statt des Zurücksetzens. `/bootstrap` bleibt, es gelingt nur einmal.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py tests/test_login_brute_force.py tests/test_rate_limit.py tests/test_users.py tests/test_password_change.py
Beweis: apps/server/app/modules/users/auth_router.py:337 `_reset_rate_limit` nach jeder Anmeldung (Code-Lesung und Probe, R-2661)
Doku: docs/admin/benutzer.html DE+EN; changelog.d/kern-server-26.md
Abhängt von: T2

### T4 — R-0902: Test für das Limit je Name und Adresse  [x]
Komponente: server · Dateien: apps/server/tests/test_login_name_limit.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_login_name_limit.py) @531fec7a4 2026-12-30T10:29:27+01:00
Review: approve (.ah-out/review/kern-server-26/T4.verdict.json)
Änderung: Ein Test, in dem das Fenster der Adresse vor dem des Namens endet; seit T3 greift in den übrigen Tests immer zuerst das IP-Limit.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_login_name_limit.py
Beweis: Abschlussprüfung 2026-12-30: ohne das `raise` in apps/server/app/modules/users/auth_router.py:128 blieben alle 40 Tests des Branches grün
Doku: keine
Abhängt von: T3
