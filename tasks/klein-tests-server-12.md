<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-12 — Testcode-Audit Server, Teil A — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-12 · Review: pro Task
Spec: docs/features/klein-tests-server-12.md (Roadmap R-2282, R-2283, R-2284, R-2386, R-2387, R-2388, R-2389, R-2390)
Heavy: none — nur pytest-Testcode unter apps/server/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2283 — Keine Assertion auf gemessene Wanduhr-Zeit  [x]
Komponente: server · Dateien: apps/server/tests/test_identity_source.py, apps/server/tests/test_ssrf.py, apps/server/tests/test_tag_sync_notify.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @4f0ea7cc9 2026-12-14T12:19:17+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-14 · test_identity_source.py:285, test_ssrf.py:56,88,122, test_tag_sync_notify.py:150 · Dedup-Key: ref:server:test_identity_source.py:testaudit-2026-12-09-tsa-14
Änderung: Die fünf Dauer-Assertions werden strukturell geprüft (Zahl der Lookups bzw. Wartevorgänge, wie `dns.asked` es erlaubt; ein Ereignis statt der Uhr); bleibt eine Zeitgrenze, steht sie großzügig und mit Begründung. Gegenprobe je Eigenschaft: den Produktcode so mutieren, dass die Eigenschaft fällt (z. B. Lookup je Aufruf statt einmal), Test rot, zurück.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_identity_source.py tests/test_ssrf.py tests/test_tag_sync_notify.py
Doku: keine (nur Tests)

### T2 — R-2282 (a) — Wartefristen ≥ 30 s: Identität, SSRF, IP-Filter  [x]
Komponente: server · Dateien: apps/server/tests/waiting.py, apps/server/tests/test_identity_source.py, apps/server/tests/test_ssrf.py, apps/server/tests/test_ip_filter.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @2e3c294b5 2026-12-14T12:21:16+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-13 · test_identity_source.py:63,225,234,252,260,261, test_ssrf.py:84,92,117,130,135, test_ip_filter.py:314,327,333,386,415 (Zeilen neu greppen) · Dedup-Key: ref:server:test_identity_source.py:testaudit-2026-12-09-tsa-13
Änderung: Neues `tests/waiting.py` (SPDX-Header) mit `WAIT = 30`; die genannten Fristen (`join`, `acquire`, `wait`, Polling-Deadline) nutzen es. Ein Test, der die Frist selbst prüft, behält sie und sagt das im Kommentar.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_identity_source.py tests/test_ssrf.py tests/test_ip_filter.py
Doku: keine (nur Tests)
Abhängt von: T1

### T3 — R-2282 (b) — Wartefristen ≥ 30 s: Redis, Sperren, Entrypoint  [x]
Komponente: server · Dateien: apps/server/tests/test_stream_redis.py, apps/server/tests/test_identity_revocation.py, apps/server/tests/test_users_promotion_event.py, apps/server/tests/test_secret_key_file.py, apps/server/tests/test_ssrf_pin.py, apps/server/tests/test_server_entrypoint.py, apps/server/tests/test_events_after_commit.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @74b67e763 2026-12-14T12:25:47+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-13 · test_stream_redis.py:47,67, test_identity_revocation.py:243,299,380, test_users_promotion_event.py:158, test_secret_key_file.py:228,248, test_ssrf_pin.py:688, test_server_entrypoint.py:98, test_events_after_commit.py:246 · Dedup-Key: ref:server:test_stream_redis.py:testaudit-2026-12-09-tsa-13
Änderung: Dieselbe Umstellung auf `waiting.WAIT`; `test_events_after_commit.py:277` bleibt (Frist ist der Prüfgegenstand, Kommentar steht schon). Nebenbei der Docstring `test_stream_redis.py:8` („Skipped … e.g. PR CI“ stimmt nicht mehr, die PR-CI hat Redis und verbietet Skips). Sieben Dateien, eine Umstellung ohne Logik.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_stream_redis.py tests/test_identity_revocation.py tests/test_users_promotion_event.py tests/test_secret_key_file.py tests/test_ssrf_pin.py tests/test_server_entrypoint.py tests/test_events_after_commit.py
Doku: keine (nur Tests)
Abhängt von: T2

### T4 — R-2386 — Zeit in `parametrize` entsteht im Test  [x]
Komponente: server · Dateien: apps/server/tests/test_identity_source.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @83940bf71 2026-12-14T12:27:12+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-16 · test_identity_source.py:114-121 · Dedup-Key: ref:server:test_identity_source.py:testaudit-2026-12-09-tsa-16
Änderung: `parametrize` trägt `timedelta`-Offsets (`-2 Tage`, `+1 Stunde`), `datetime.now()` wird im Test gebildet. Gegenprobe: den Produktcode, der die Gültigkeit prüft, so mutieren, dass beide Fälle zählen; beide Fälle rot, zurück.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_identity_source.py
Doku: keine (nur Tests)
Abhängt von: T2

### T5 — R-2284 — Bootstrap-Tests schreiben nicht in das geteilte `DATA_DIR`  [x]
Komponente: server · Dateien: apps/server/tests/test_bootstrap.py, apps/server/tests/test_users_service.py, apps/server/tests/conftest.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @b31f4dbc4 2026-12-14T12:30:17+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-15 · conftest.py:20, test_bootstrap.py:27-44,369,428, test_users_service.py:78-85,115-116 · Dedup-Key: ref:server:conftest.py:testaudit-2026-12-09-tsa-15
Änderung: `fresh_token`, `no_token_file` und die übrigen Stellen schreiben und löschen die Dateien in `tmp_path` per `monkeypatch` (Muster `bootstrap_files`, `test_bootstrap.py:155-164`), nicht in `BOOTSTRAP_*_FILE` unter `/tmp/adminhelper-test-data`. Dazu ein Selbsttest in `conftest`/`test_bootstrap`: nach dem Lauf der Datei liegt keine `.bootstrap_token` im `DATA_DIR`. Gegenprobe: eine Fixture wieder auf den festen Pfad stellen, Selbsttest rot, zurück. Die CI setzt `DATA_DIR` ausdrücklich (`ci.yml`); Tests des Nachbar-Zuschnitts, die auf den festen Pfad bauen, werden vorher gegrept.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_bootstrap.py tests/test_users_service.py
Doku: keine (nur Tests)

### T6 — R-2387 — Test-Adressen nach RFC 5737  [x]
Komponente: server · Dateien: apps/server/tests/test_ip_filter.py, apps/server/tests/test_audit.py, apps/server/tests/test_connections_isolation.py, apps/server/tests/test_auth_token_lifecycle.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @139011957 2026-12-14T12:32:55+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-17 · test_ip_filter.py:84-139 (39 Treffer), test_audit.py (4), test_connections_isolation.py:31,34, test_auth_token_lifecycle.py:176 · Dedup-Key: ref:server:test_ip_filter.py:testaudit-2026-12-09-tsa-17
Änderung: `1.2.3.4`, `5.6.7.8`, `9.9.9.9`, `1.1.1.1`, `10.0.0.x` werden zu 192.0.2.x/198.51.100.x/203.0.113.x; ein vertrauter Proxy-Bereich bleibt ein /24 aus diesen Netzen. Beziehungen zwischen Adressen (gleiches Netz, anderes Netz) bleiben erhalten. Die SSRF-Tests mit öffentlichen Adressen bleiben außen vor.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ip_filter.py tests/test_audit.py tests/test_connections_isolation.py tests/test_auth_token_lifecycle.py
Doku: keine (nur Tests)

### T7 — R-2388 — Ein Erfolgscode je Status-Assertion  [x]
Komponente: server · Dateien: apps/server/tests/test_servers_authz.py, apps/server/tests/test_tag_sync_notify.py, apps/server/tests/test_connection_derived_names.py, apps/server/tests/test_response_shapes.py, apps/server/tests/test_token_uid.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @4ab40a071 2026-12-14T12:37:31+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T7.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-18 · test_servers_authz.py:28, test_tag_sync_notify.py:52,114,147, test_connection_derived_names.py:128, test_response_shapes.py:796, test_token_uid.py:84 · Dedup-Key: ref:server:test_servers_authz.py:testaudit-2026-12-09-tsa-18
Änderung: Jede der sieben Stellen prüft den Code, den die Route deklariert (z. B. `DELETE /api/users/{id}` → 204, `users/router.py:161`), gegen den Routen-Code geprüft. Gegenprobe an einer Stelle: den Erfolgscode der Route ändern, Assertion rot, zurück. Gleiche Muster in weiteren Dateien (`test_hooks_*`, `test_monitoring_client.py`) gehören nicht zur Zeile und werden erwähnt, nicht angefasst.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_servers_authz.py tests/test_tag_sync_notify.py tests/test_connection_derived_names.py tests/test_response_shapes.py tests/test_token_uid.py
Doku: keine (nur Tests)
Abhängt von: T1

### T8 — R-2389 — Migrations-Fixture räumt auf, Datentest nur einmal  [x]
Komponente: server · Dateien: apps/server/tests/test_migrations_smoke.py, apps/server/tests/test_alembic_builtin.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @eda577cc9 2026-12-14T12:40:13+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T8.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-19 · test_migrations_smoke.py:44-69 (Zeile 61), test_alembic_builtin.py:95-166 gegen test_migrations_smoke.py:142-187 · Dedup-Key: ref:server:test_migrations_smoke.py:testaudit-2026-12-09-tsa-19
Änderung: `command.upgrade` und `create_engine` ziehen in den `try`-Block von `migrated_engine`; der doppelte Visitor-Port-Datentest bleibt in einer der beiden Dateien (vorher prüfen, dass der gestrichene nichts Eigenes abdeckt, und die Test-Löschung im Commit-Body nennen). Gegenprobe: eine Revision mit Fehler stellen, die Wegwerf-Datenbank `alembic_smoke_*` ist danach weg (vorher bleibt sie stehen).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_migrations_smoke.py tests/test_alembic_builtin.py
Doku: keine (nur Tests)
Test-Löschung: apps/server/tests/test_migrations_smoke.py::test_uniq_visitor_port_frees_younger_duplicate_instead_of_deleting — gleicher Fall wie test_alembic_builtin.py::test_duplicate_visitor_ports_are_defused_oldest_wins (vor dem Löschen Zeile für Zeile verglichen; welcher von beiden fällt, entscheidet der Vergleich)

### T9 — R-2390 — Gemeinsame Header-Fixtures  [x]
Komponente: server · Dateien: apps/server/tests/conftest.py, apps/server/tests/test_users_last_admin.py, apps/server/tests/test_frp_tunnel_access.py, apps/server/tests/test_frp_tunnels.py, apps/server/tests/test_pagination.py, apps/server/tests/test_connections_import.py, apps/server/tests/test_frp_auto_connection.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @5a32a77b8 2026-12-14T12:47:21+01:00
Review: approve (.ah-out/review/klein-tests-server-12/T9.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSA-20 · test_users_last_admin.py:11-14 (`def _login(` in 43 Dateien) · Dedup-Key: ref:server:test_users_last_admin.py:testaudit-2026-12-09-tsa-20
Änderung: Fixtures `admin_headers` und `normal_headers` in der conftest (Token direkt signiert, Muster `test_schemathesis.py:245-247`, kein bcrypt-Login); die Dateien mit identischem `_login`-Körper (größte Gruppe, sechs Kopien, beim Bauen per `ledger.sh set-files` eingetragen) nutzen sie. Der Rest bleibt „bei Gelegenheit“; Tests, die den Login-Weg selbst brauchen, werden nicht umgestellt. Gegenprobe: ein Test der Gruppe mit Fixture eines gesperrten Nutzers statt Admin muss 401/403 sehen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_users_last_admin.py tests/test_frp_tunnel_access.py tests/test_frp_tunnels.py tests/test_pagination.py tests/test_connections_import.py tests/test_frp_auto_connection.py
Doku: keine (nur Tests)

## Entscheidungen
- Teil (a)/(b) von R-2282 und `waiting.py` statt conftest-Konstante: Tests importieren aus `conftest` nicht (Session, 2026-12-14).
- T9: umgestellt sind test_users_last_admin.py und die fuenf Dateien mit identischem `_login`-Koerper (test_frp_tunnel_access, test_frp_tunnels, test_pagination, test_connections_import, test_frp_auto_connection); test_auth_query_count.py bleibt beim Login (es misst den Login-Weg eines Nutzers `user0`), der Race-Test in test_users_last_admin.py behaelt sein `_login` fuer den committeten Aufrufer (Session, 2026-12-14).
