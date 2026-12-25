# Access-Tokens an die Anmeldesitzung binden — Task-Ledger
Status: erledigt · Branch: feature/kern-web-9 · Review: pro Task
Spec: docs/features/kern-web-9.md (Roadmap R-2466)
Heavy: linux-full — die Anmeldung des Servers, über die Web und Desktop laufen
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Sitzungs-ID im Token, Abmeldung beendet die Sitzung  [x]
Komponente: server · Dateien: apps/server/app/core/auth.py, apps/server/app/modules/users/auth_router.py, apps/server/tests/test_auth_session_binding.py, tasks/kern-web-9.md, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_auth_session_binding.py tests/test_auth.py tests/test_auth_token_lifecycle.py tests/test_web_session_max.py tests/test_audit_wiring.py tests/test_cert_user_binding.py tests/test_blacklist_cleanup.py tests/test_naive_utc_writes.py tests/test_openapi_snapshot.py) @908ed25db 2026-12-25T15:00:24+01:00
Review: approve (.ah-out/review/kern-web-9/T1.verdict.json)
Änderung: R-2466: Login und Bootstrap vergeben eine `sid`, der Refresh behält sie; die Abmeldung beendet die Sitzung der vorgelegten Tokens, und die Token-Prüfung lehnt Tokens einer beendeten Sitzung ab. Andere Sitzungen des Kontos bleiben gültig. Neue Testdatei mit SPDX-Header.
Beweis: die neuen Tests sind vor der Änderung rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_auth_session_binding.py tests/test_auth.py tests/test_auth_token_lifecycle.py tests/test_web_session_max.py tests/test_audit_wiring.py tests/test_cert_user_binding.py tests/test_blacklist_cleanup.py tests/test_naive_utc_writes.py tests/test_openapi_snapshot.py
Doku: → T2

### T2 — Doku  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/developer/server.html, docs/en/developer/server.html, docs/admin/benutzer.html, docs/en/admin/users.html, changelog.d/kern-web-9.md, tasks/kern-web-9.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @7160674ba 2026-12-25T15:03:28+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Logout, Token-Inhalt und Sitzungsmodell beschreiben, DE und EN; Changelog-Fragment.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

### T3 — Abmeldung ohne Schlüsselkonflikt in der Sperrliste (R-2466)  [x]
Komponente: server · Dateien: apps/server/app/core/auth.py, apps/server/app/modules/users/auth_router.py, apps/server/app/modules/users/models.py, apps/server/tests/test_auth_session_binding.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_auth_session_binding.py tests/test_auth_token_lifecycle.py tests/test_auth_query_count.py) @0c9a7a57d 2026-12-25T15:31:22+01:00
Review: approve (.ah-out/review/kern-web-9/T3.verdict.json)
Änderung: Fund der Abschlussprüfung: Access- und Refresh-Token einer Anmeldung tragen dieselbe `sid`, der zweite Eintrag scheiterte bei jeder Abmeldung am Schlüssel. Der Eintrag nutzt `ON CONFLICT DO NOTHING`; Kommentare an Route und Modell nennen die Sitzung.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_auth_session_binding.py tests/test_auth_token_lifecycle.py tests/test_auth_query_count.py
Doku: → T4
Abhängt von: T1

### T4 — Web-Kommentare und Entwickler-Doku zur Abmeldung (R-2466)  [x]
Komponente: web · Dateien: apps/web/src/lib/api/client.ts, apps/web/src/lib/stores/auth.ts, docs/developer/webui.html, docs/en/developer/webui.html, docs/developer/server.html, docs/en/developer/server.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/stores/auth.test.ts) @46372018e 2026-12-25T15:39:33+01:00
Review: approve (.ah-out/review/kern-web-9/T4.verdict.json)
Änderung: Fund der Abschlussprüfung: Ein Refresh mit dem Token einer abgemeldeten Sitzung bekommt nur `401`; als Wiederverwendung gilt ein schon rotierter Token.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/auth.test.ts
Doku: diese Task
Abhängt von: T3

## Entscheidungen
- Kevin 2026-12-25: Das Token trägt die Sitzungs-ID, die Abmeldung sperrt alle Tokens dieser Sitzung; andere Browser und Geräte bleiben angemeldet.
- 2026-12-25 T1: Jede Anmeldung bekommt eine `sid`, auch die des Desktops; die Prüfung unterscheidet die Clients nicht.
- 2026-12-25 T1: Ein noch nicht rotiertes Refresh-Token einer beendeten Sitzung wird abgelehnt, ohne als Wiederverwendung zu gelten; sonst
  meldete die Abmeldung in einem Browser über den Reuse-Schutz auch die anderen ab.
- 2026-12-25 T1: Tokens von vor dem Update tragen keine `sid`; für sie sperrt die Abmeldung wie bisher nur die
  vorgelegten Tokens. Eine Migration ist nicht nötig, die Sperre nutzt die vorhandene Tabelle.
