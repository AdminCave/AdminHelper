<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Server: Grenzen und Logs nachgezogen — Task-Ledger
Status: erledigt · Branch: feature/kern-server-23 · Review: pro Task
Spec: docs/features/kern-server-23.md (Roadmap R-2443, R-2456, R-2467, R-2496, R-2450, R-2499, R-2512, R-2545)
Heavy: linux-full — Server-API (Enrollment-Routen, Hooks); der Stack-Test widerruft ein Gerät über die Route
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Enrollment: Ratelimit je Benutzer in der Selbstbedienung  [x]
Komponente: server · Dateien: apps/server/app/modules/enrollment/router.py, apps/server/tests/test_enrollment_mint.py, apps/server/tests/test_device_api.py, apps/server/tests/openapi.snapshot.json, docs/features/kern-server-23.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_enrollment_mint.py tests/test_device_api.py tests/test_openapi_snapshot.py) @e75625cdb 2026-12-25T13:15:53+01:00
Review: approve (.ah-out/review/kern-server-23/T1.verdict.json)
Änderung: R-2443. `POST /token` und `POST /self/revoke` zählen je Benutzer im Backend `rate_limit` und antworten über der Grenze mit 429; getrennte Zähler, gezählt nach den übrigen Ablehnungen. Tests: Grenze, zweiter Benutzer frei, `/token/for` und Admin-Widerruf frei.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_enrollment_mint.py tests/test_device_api.py tests/test_openapi_snapshot.py
Doku: → T8

### T2 — Server: keyPath einheitlich prüfen  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/schemas.py, apps/server/app/modules/connections/storage.py, apps/server/tests/test_connections_options_authz.py, apps/server/tests/test_connections_storage.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_connections_options_authz.py tests/test_connections_storage.py tests/test_openapi_snapshot.py) @690b1d8c5 2026-12-25T13:46:36+01:00
Review: approve (.ah-out/review/kern-server-23/T2.verdict.json)
Änderung: R-2456. `_key_path` lehnt auch C1-Zeichen und Zeichen zur Schreibrichtung ab; `save_connections` prüft einen neuen oder geänderten `keyPath` mit derselben Regel, sonst wird nichts geschrieben.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_options_authz.py tests/test_connections_storage.py tests/test_openapi_snapshot.py
Doku: → T8

### T3 — Desktop: dieselbe Regel für keyPath  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- validation) @d5ddd75b8 2026-12-25T13:50:50+01:00
Review: approve (.ah-out/review/kern-server-23/T3.verdict.json)
Änderung: R-2456. `validate_key_path` lehnt auch die Zeichen zur Schreibrichtung ab; Test mit derselben Zeichenliste wie am Server.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- validation
Doku: → T8

### T4 — Log-Zeilen der Zertifikatsbindung  [x]
Komponente: server · Dateien: apps/server/app/core/identity.py, apps/server/tests/test_log_request_path.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_log_request_path.py) @77a8e1be8 2026-12-25T13:57:22+01:00
Review: approve (.ah-out/review/kern-server-23/T4.verdict.json)
Änderung: R-2467. Werte aus der Anfrage stehen mit `%r` im Log; Test mit einem Zeilenumbruch.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_log_request_path.py
Doku: keine (Log-Format)

### T5 — Hooks: Fehlertexte und next_run  [x]
Komponente: server · Dateien: apps/server/app/modules/hooks/router.py, apps/server/app/modules/hooks/script_runner.py, apps/server/tests/test_hooks.py, apps/server/tests/test_hooks_webhook_payload.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_hooks.py tests/test_hooks_webhook_payload.py) @e6833f125 2026-12-25T14:00:50+01:00
Review: approve (.ah-out/review/kern-server-23/T5.verdict.json)
Änderung: R-2496, R-2499, R-2512. Der Webhook-Trigger antwortet bei einer Ausnahme mit festem Text und loggt sie; die Worker-Ausgabe steht mit `%r` im Log; `PUT` mit `enabled=false` leert `next_run` eines Zeitplan-Hooks sofort.
Beweis: je Zeile ein Test, der vor dem Fix rot ist.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_hooks.py tests/test_hooks_webhook_payload.py
Doku: → T8

### T6 — Benachrichtigungen: E-Mail-Muster  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/schemas.py, apps/server/tests/test_notification_prefs_limits.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_notification_prefs_limits.py) @93a0948be 2026-12-25T14:15:44+01:00
Review: approve (.ah-out/review/kern-server-23/T6.verdict.json)
Änderung: R-2450. Der Doppelpunkt ist in beiden Teilen der Adresse ausgeschlossen.
Beweis: Negativfälle im Test, vor dem Fix rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_prefs_limits.py
Doku: keine (Eingabeprüfung)

### T7 — Playbooks: Grenzen nur für geänderte Werte  [x]
Komponente: server · Dateien: apps/server/app/modules/ansible/schemas.py, apps/server/app/modules/ansible/router.py, apps/server/tests/test_ansible.py, apps/server/tests/test_schema_limits.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ansible.py tests/test_schema_limits.py tests/test_openapi_snapshot.py) @552ea0b3b 2026-12-25T14:42:06+01:00
Review: approve (.ah-out/review/kern-server-23/T7.verdict.json)
Änderung: R-2545. `PUT /api/ansible/playbooks/{id}` prüft `name`, `description` und `content` nur gegen die Grenzen, wenn sie vom gespeicherten Wert abweichen; 422 in derselben Form wie bisher.
Beweis: ein Playbook über den Grenzen in der DB, Umbenennen per PUT, vor dem Fix 422.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ansible.py tests/test_schema_limits.py tests/test_openapi_snapshot.py
Doku: → T8

### T8 — Doku und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/developer/server.html, docs/en/developer/server.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-server-23.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @e47317574 2026-12-25T14:45:53+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: 429 der Selbstbedienung, Regel für `keyPath` auch für Hooks, Grenzen der Playbooks beim Bearbeiten, `next_run` beim Abschalten.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/api-reference.html DE+EN · docs/developer/server.html DE+EN · docs/developer/desktop.html DE+EN · changelog.d/kern-server-23.md
Task-Review: am Ende
Abhängt von: T1, T2, T3, T5, T7

## Entscheidungen

- Kevin 2026-12-25: R-2443 als Ratelimit je Benutzer für beide Routen der Selbstbedienung, ohne Migration.
- T1: Je Benutzer 20 Token je Stunde und 5 Widerrufe je 24 h, je Route ein eigener Zähler. Darüber löscht der Desktop
  die Identität nur lokal, und ein Admin widerruft das Gerät. Gezählt wird beim Widerruf erst nach den Ablehnungen der
  Route.
- T2: Ein unverändert gespeicherter Altwert bleibt beim Schreiben aus einem Hook erlaubt: der Hook schreibt immer die
  ganze Liste, eine alte Zeile soll ihn nicht anhalten.
- T5: Der Webhook-Trigger nennt auch den Typ der Ausnahme nicht: der Aufrufer ist nicht angemeldet.
- T7: `filename` behält seine Prüfung im Schema; die Grenzen von `name`, `description` und `content` stehen nicht mehr
  im OpenAPI-Schema von `PlaybookUpdate`, wie bei `notes` der Server.
