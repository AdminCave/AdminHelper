<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-12 — Testcode-Audit Server, Teil A (R-2282, R-2283, R-2284, R-2386, R-2387, R-2388, R-2389, R-2390)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `server-a` (`.ah-out/audit/tests/`, lokal), TSA-13 bis TSA-20. Nur
pytest-Testcode unter `apps/server/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2282 (TSA-13):** rund 27 Wartefristen von 1 bis 20 s (`join`, `acquire`, `result`, `wait_for`, Polling) in
  zehn Dateien; `.claude/rules/testing.md` verlangt mindestens 30 s. Ausnahme bleibt `test_events_after_commit.py:277`
  (prüft die Frist selbst und sagt es im Kommentar).
- **R-2283 (TSA-14):** fünf Assertions vergleichen eine mit `time.monotonic()` gemessene Dauer mit einer festen
  Obergrenze (`test_identity_source.py:285`, `test_ssrf.py:56,88,122`, `test_tag_sync_notify.py:150`).
- **R-2284 (TSA-15):** `conftest.py:20` setzt `DATA_DIR` fest auf `/tmp/adminhelper-test-data`, das alle Worktrees
  teilen; `fresh_token`/`no_token_file` und weitere Stellen schreiben und löschen dort die echte Token-Datei.
- **R-2386 (TSA-16):** `datetime.now()` in der `parametrize`-Liste (`test_identity_source.py:114-121`) entsteht beim
  Sammeln.
- **R-2387 (TSA-17):** IPv4-Literale außerhalb RFC 5737 (`1.2.3.4`, `9.9.9.9`, `1.1.1.1`, `10.0.0.x`) in vier Dateien.
- **R-2388 (TSA-18):** Status-Assertions `in (200, 201)` / `in (200, 204)` bei Routen mit genau einem Erfolgscode.
- **R-2389 (TSA-19):** `migrated_engine` ruft `upgrade` vor dem `try`: scheitert es, bleibt die Wegwerf-Datenbank
  stehen; der Visitor-Port-Datentest steht in zwei Dateien.
- **R-2390 (TSA-20):** `_login` ist in 43 Dateien einzeln definiert, die conftest hat keine Header-Fixture.

## Ziel & Nicht-Ziele
Ziel: jede Zeile als Testumbau, bei neuen Prüfungen mit Gegenprobe am Produktcode (Mutation, rot, zurück).
Nicht-Ziele: Produktcode ändern; den Altbestand von R-2390 vollständig umstellen (nur die Fixtures und eine
Gruppe identischer Kopien als Beleg, der Rest „bei Gelegenheit“); Tests, die den Login-Weg selbst brauchen
(Cookie, Audit, Rate-Limit), umstellen.

## Betroffene Komponenten & Dateien
Komponente `server`, alles unter `apps/server/tests/`: `test_identity_source.py`, `test_ssrf.py`,
`test_tag_sync_notify.py` (T1, T2, T4, T7); neues `waiting.py` und `test_ip_filter.py` (T2); `test_stream_redis.py`,
`test_identity_revocation.py`, `test_users_promotion_event.py`, `test_secret_key_file.py`, `test_ssrf_pin.py`,
`test_server_entrypoint.py`, `test_events_after_commit.py` (T3); `conftest.py`, `test_bootstrap.py`,
`test_users_service.py` (T5); `test_audit.py`, `test_connections_isolation.py`, `test_auth_token_lifecycle.py` (T6);
weitere Dateien mit `status_code in (…)` (T7); `test_migrations_smoke.py`, `test_alembic_builtin.py` (T8);
`conftest.py` und eine Gruppe Dateien mit identischem `_login` (T9).

## Trade-offs
- **Fristen (T2/T3):** eine Konstante `WAIT = 30` in einem kleinen Hilfsmodul `tests/waiting.py` statt in der
  conftest (Tests importieren aus `conftest` nicht). Ein wirklich hängender Test braucht länger bis zum Rot; sonst
  keine Folgen.
- **Wanduhr (T1):** die Eigenschaft „kehrt prompt zurück“ wird über Zähler (`dns.asked`, Zahl der Wartevorgänge)
  oder Ereignisse geprüft; bleibt eine Zeitgrenze, wird sie auf ein großzügiges Maß gehoben und begründet.
- **DATA_DIR (T5):** die beiden Fixtures und die Stellen in `test_users_service.py` auf `tmp_path` +
  `monkeypatch` (Muster `bootstrap_files`), nicht `DATA_DIR` je Prozess neu setzen: die CI setzt `DATA_DIR`
  ausdrücklich (`ci.yml`).
- **Adressen (T6):** die SSRF-Tests, die öffentliche Adressen brauchen (`test_ssrf_pin.py:36-37`), bleiben.

## Risiken & Rollback
Reine Teständerungen; jede Task ist ein Commit und einzeln zurücknehmbar. Risiko: eine Umstellung verliert eine
Eigenschaft, die der alte Test prüfte (daher die Gegenproben und der Task-Prüfer).

## Doku-Impact
Keine: internes Testwerkzeug, kein dokumentiertes Verhalten; kein `changelog.d`-Fragment.

## Offene Fragen
Keine.
