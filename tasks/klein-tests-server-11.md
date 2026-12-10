<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-11 — Testcode-Audit Server, Teil A — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-11 · Review: am Ende
Spec: docs/features/klein-tests-server-11.md (Roadmap R-2241, R-2242, R-2243, R-2245, R-2279, R-2280, R-2281)
Heavy: none — nur pytest-Testcode unter apps/server/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2241, R-2242, R-2243 — Auth-Gate, Admin-Matrix und IP-Filter in der App  [x]
Komponente: server · Dateien: apps/server/tests/test_route_auth_gate.py, apps/server/tests/test_ip_filter_app.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @1c9bb2586 2026-12-10T04:31:14+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TSA-01/02/03 · Dedup-Key: bug:server:test_route_auth_gate.py:testaudit-2026-12-09-tsa-01
Änderung: Das Gate verlangt neben `require_scope` einen User-, Key- oder Secret-Marker (Ausnahmen in `_CERT_ONLY_ROUTES` mit Grund, samt Stale-Test und Detektor-Test). Die Matrix `test_admin_routes_reject_non_admins.py` (seit 53aeff807 auf main) bekommt die neun Routen unter `/api/users` und `/api/api-keys` in `_MUST_BE_ADMIN` (T4). Neuer App-Test für `IPFilterMiddleware` (eingebaut, Ablehnung, Durchlass, leere Liste, `X-Forwarded-For` nur vom vertrauten Proxy). Gegenprobe: `GET /api/users` ohne Abhängigkeit macht das Gate rot; auf `get_current_user` herabgestuft macht den Pin-Test rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_route_auth_gate.py tests/test_admin_routes_reject_non_admins.py tests/test_ip_filter_app.py
Doku: keine (nur Tests)

### T2 — R-2245 — Schutz des letzten Admins: Selbstlösch-Guard und Demotions-Sperre  [x]
Komponente: server · Dateien: apps/server/tests/test_users_last_admin.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @463fbd7cb 2026-12-10T04:32:43+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TSA-05 · Dedup-Key: bug:server:test_users_last_admin.py:testaudit-2026-12-09-tsa-05
Änderung: Selbstlöschen wird mit 400 abgelehnt (ein und zwei Admins), einen anderen Admin zu löschen geht; ein Wettlauf-Test hält die andere Admin-Zeile in einer zweiten Sitzung: die Herabstufung wartet und antwortet danach 400. Gegenprobe: ohne `with_for_update` wartet sie nicht, der Test wird rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_users_last_admin.py
Doku: keine (nur Tests)

### T3 — R-2279, R-2280, R-2281 — Bootstrap-Barriere, 403 statt `!= 403`, Ablaufdatum  [x]
Komponente: server · Dateien: apps/server/tests/test_bootstrap.py, apps/server/tests/test_mtls_scope.py, apps/server/tests/test_auth.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @264446700 2026-12-10T04:34:11+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TSA-10/11/12 · Dedup-Key: ref:server:test_bootstrap.py:testaudit-2026-12-09-tsa-10
Änderung: Die Barriere hängt an `users.service.hash_password` und der Test belegt, dass sie lief; der Bootstrap-Test sendet einen gültigen Body und erwartet 403 mit der Zertifikatsmeldung; `test_custom_expiration` prüft `exp - iat == 60`. Gegenprobe: ohne die Bootstrap-Sperre wird der Wettlauf-Test rot; zeigt `hash_password` wieder auf einen Namen, den der Pfad nicht aufruft, schlägt die Zusicherung `hashed` an.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_bootstrap.py tests/test_mtls_scope.py tests/test_auth.py
Doku: keine (nur Tests)

### T4 — R-2242 — Abschlussprüfung: Pins statt Doppelmatrix, Fristen 30 s  [x]
Komponente: server · Dateien: apps/server/tests/test_admin_routes_reject_non_admins.py, apps/server/tests/test_users_last_admin.py, apps/server/tests/test_admin_routes_role.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @22a41b4cc 2026-12-10T04:45:48+01:00
Review: am Ende (Branch-Review)
Beweis: Abschlussprüfung 2026-12-10 (wichtig 1–3) · Dedup-Key: bug:server:test_users_last_admin.py:testaudit-2026-12-09-tsa-02
Änderung: Die in T1 angelegte `test_admin_routes_role.py` verdoppelte die bestehende Matrix und fällt weg; ihre Pins (alle neun Routen von `/api/users` und `/api/api-keys`) stehen in `_MUST_BE_ADMIN`. Die Wartestellen der Wettlauf-Probe haben 30 s Frist.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_admin_routes_reject_non_admins.py tests/test_users_last_admin.py
Doku: keine (nur Tests)
Test-Löschung: apps/server/tests/test_admin_routes_role.py::* — in T1 neu angelegt, verdoppelt test_admin_routes_reject_non_admins.py (auf main); nie auf main gewesen

## Entscheidungen
