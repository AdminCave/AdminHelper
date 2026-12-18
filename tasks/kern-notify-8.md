<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-notify-8 — Benachrichtigungen, Hooks und Indizes (Server) — Task-Ledger
Status: erledigt · Branch: feature/kern-notify-8 · Review: pro Task
Spec: docs/features/kern-notify-8.md (Roadmap R-1951, R-1993, R-1994, R-1996, R-2120, R-2121, R-2122, R-2123, R-2124, R-2125)
Heavy: linux-full — Server-API (Hooks-Webhook, Schemas), Outbox und eine Alembic-Migration; kein Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-1951: das SMTP-Relay als ein Ziel im Stall-Schutz der Outbox  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/outbox.py, apps/server/tests/test_outbox.py, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @4a339d47f 2026-12-14T19:02:06+01:00
Review: approve (.ah-out/review/kern-notify-8/T1.verdict.json)
Änderung: Ein E-Mail-Versuch, der mit Verbindungs- oder Zeitfehler endet oder `_SLOW_SEND` dauert, markiert das
Relay als hängend; die übrigen E-Mail-Einträge dieses Laufs warten ohne Versuch, ntfy, Telegram und Webhook laufen
weiter. Test: ein hängendes Relay hält im selben Lauf einen ntfy-Eintrag nicht auf und wird nur einmal versucht.
Beweis: Projekt-Audit 2026-12-09 NOT-03 · main@970875b74 outbox.py:104-120
Dedup-Key: bug:server:outbox.py:audit-2026-12-09-not-03
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_outbox.py tests/test_notification_channels.py
Doku: → T8

### T2 — R-1993: Eskalation nimmt den Text des Incidents  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/escalation.py, apps/server/tests/test_notification_escalation.py, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @299ee1f3b 2026-12-14T19:06:29+01:00
Review: approve (.ah-out/review/kern-notify-8/T2.verdict.json)
Änderung: Titel und Text der Eskalation kommen vom Incident (bei einem Bündel der Text, den `detail` dem Leser
zeigt, `_bundle_text`), nicht von der Glocken-Zeile. Test: nach Entwarnung und stillem Reopen nennt die
Eskalation das Problem, nicht „RECOVERY“.
Beweis: Projekt-Audit 2026-12-09 NOT-04 · main@970875b74 escalation.py:114-115
Dedup-Key: bug:server:escalation.py:audit-2026-12-09-not-04
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_escalation.py
Doku: → T8

### T3 — R-1994: Intervall-Hooks beginnen nach einem Neustart bei last_run + Intervall  [x]
Komponente: server · Dateien: apps/server/app/modules/hooks/scheduler.py, apps/server/tests/test_scheduler_reconcile.py, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @c702baa98 2026-12-14T19:08:34+01:00
Review: approve (.ah-out/review/kern-notify-8/T3.verdict.json)
Änderung: Der Reconcile gibt einem neu angelegten Intervall-Job `start_date = max(jetzt + kurzer Versatz,
last_run + Intervall)` mit; der Vergleich `str(job.trigger)` bleibt (er enthält nur das Intervall). Test: ein
Hook mit `last_run` vor 10 min und Intervall 1 h läuft nach dem Reconcile in 50 min, nicht in 60.
Beweis: Projekt-Audit 2026-12-09 NOT-05 · main@970875b74 scheduler.py:93-94,160-172
Dedup-Key: bug:server:scheduler.py:audit-2026-12-09-not-05
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_scheduler_reconcile.py tests/test_scheduler_cron.py
Doku: → T8

### T4 — R-1996: zugewiesene Server-IDs aus user_servers  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/incidents.py, apps/server/app/modules/notifications/escalation.py, apps/server/app/modules/notifications/service.py, apps/server/tests/test_notification_incidents.py, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @cd097cb74 2026-12-14T19:17:54+01:00
Review: approve (.ah-out/review/kern-notify-8/T4.verdict.json)
Änderung: `_assigned` und `resolve_recipients` lesen die Server-IDs direkt aus `user_servers` (für
`resolve_recipients` einmal für alle betroffenen Nutzer) statt über `user.servers` samt selectin-Kaskade. Test:
dieselben Empfänger und Sichten wie vorher, und kein `Server`-Objekt wird dafür geladen.
Dedup-Key: ref:server:incidents.py:audit-2026-12-09-not-07
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_incidents.py tests/test_notifications.py tests/test_notification_escalation.py
Doku: keine (interne Abfrage, kein Verhalten neu)

### T5 — R-2120, R-2121: Webhook-Trigger mit kurzer Session und ohne stderr an den Aufrufer  [x]
Komponente: server · Dateien: apps/server/app/modules/hooks/router.py, apps/server/app/modules/hooks/script_runner.py, apps/server/tests/test_hooks.py, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @204a2ee39 2026-12-14T19:32:18+01:00
Review: approve (.ah-out/review/kern-notify-8/T5.verdict.json)
Änderung: `_do_trigger` liest Hook und Status in einer eigenen kurzen Session und schließt sie vor dem Lauf.
Endet der Worker mit Exit ≠ 0, bekommt der Webhook-Aufrufer einen festen Text, der stderr geht gekürzt ins
Server-Log; der Admin-Lauf (`run_hook_manually`) zeigt ihn weiter. Tests für beides.
Dedup-Key: ref:server:router.py:audit-2026-12-09-not-08, ref:server:script_runner.py:audit-2026-12-09-not-09
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_hooks.py tests/test_hooks_webhook_dos.py tests/test_hooks_webhook_payload.py
Doku: → T8

### T6 — R-2122, R-2124, R-2123: Indizes für Fremdschlüssel, redundante weg, Konvention 4.130 als Test  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/models.py, apps/server/app/modules/connections/models.py, apps/server/app/modules/users/models.py, apps/server/app/modules/api_keys/models.py, apps/server/tests/test_alembic_concurrent_index.py (neu, SPDX), changelog.d/kern-notify-8.md, apps/server/alembic/versions/3e3ef2aa9214_fk_indexes_and_pk_dupes.py, apps/server/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @001a7f9ea 2026-12-14T20:04:03+01:00
Review: approve (.ah-out/review/kern-notify-8/T6.verdict.json)
Änderung: Eine Revision nach `c4e6a8b0d2f4` legt die fünf Indizes an (`notification_incident_event.actor_id`
`CONCURRENTLY` im Autocommit-Block) und löscht `ix_users_id` und `ix_api_keys_id`; die Modelle ziehen nach
(`index=True` an den FK-Spalten, weg an den Primärschlüsseln), sodass `alembic check` keine Drift sieht. Ein Test
lehnt in Revisionen ab dieser einen `create_index` auf `audit_log` oder `notification` ohne
`postgresql_concurrently=True` ab, mit Gegenprobe an einer erfundenen Revision.
Dedup-Key: ref:server:models.py:audit-2026-12-09-not-10, ref:server:models.py:audit-2026-12-09-not-12, ref:server:d3b5f7a9c1e4_notification_incidents.py:audit-2026-12-09-not-11
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_alembic_concurrent_index.py tests/test_migrations_smoke.py tests/test_model_registry.py
Doku: → T8

### T7 — R-2125: Längengrenzen für Chat-ID, Event-Text und Hooks  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/schemas.py, apps/server/app/modules/hooks/schemas.py, apps/server/tests/test_notification_prefs_limits.py, apps/server/tests/test_hooks.py, apps/server/tests/openapi.snapshot.json, changelog.d/kern-notify-8.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @03d7db6f1 2026-12-14T20:10:42+01:00
Review: approve (.ah-out/review/kern-notify-8/T7.verdict.json)
Änderung: `telegram_chat_id` wie der Kanaltest (`^-?[0-9]{1,20}$`), `IncomingEvent.body` 8 KiB, Hook-`name` 200,
`description` 2000, `script` 256 KiB; über der Grenze 422. Tests je Feld an der Grenze und eins darüber;
OpenAPI-Snapshot nachgezogen.
Dedup-Key: ref:server:schemas.py:audit-2026-12-09-not-13
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_prefs_limits.py tests/test_hooks.py tests/test_openapi_snapshot.py
Doku: → T8

### T8 — Doku DE und EN  [x]
Komponente: server · Dateien: docs/developer/hooks.html, docs/en/developer/hooks.html, docs/developer/server.html, docs/en/developer/server.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @1ba4a2934 2026-12-14T20:12:44+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Hooks: Intervall nach Neustart, Antwort bei Worker-Absturz, Längengrenzen. Server: Stall-Schutz der
Outbox für das Relay, Eskalationstext vom Incident, Konvention 4.130 mit Test.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_openapi_snapshot.py
Doku: docs/developer/hooks.html, docs/en/developer/hooks.html, docs/developer/server.html, docs/en/developer/server.html
Task-Review: am Ende

### T9 — R-2125: Ein zu langer Event-Text wird gekürzt statt abgelehnt  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/schemas.py, apps/server/tests/test_notification_prefs_limits.py, apps/server/tests/openapi.snapshot.json, changelog.d/kern-notify-8.md, apps/server/tests/test_notifications.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e0e6615f5 2026-12-14T20:28:18+01:00
Review: approve (.ah-out/review/kern-notify-8/T9.verdict.json)
Änderung: `IncomingEvent.body` über 8 KiB kürzt der Server auf 8 KiB (Ende `…`) statt 422: das eigene Monitoring schickt den Text mit dem unbegrenzten Check-Namen, ein langer Name ließe sonst jede Glocke dieses Checks fallen (Abschlussprüfung). Test: Text eins über der Grenze kommt gekürzt an, auch über `/api/internal/events`.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_prefs_limits.py tests/test_notifications.py tests/test_openapi_snapshot.py
Doku: changelog.d/kern-notify-8.md

## Entscheidungen
- Kevin 2026-12-18: alles mergen (deckt die oasdiff-Frage zu #812): die sechs neuen maxLength-Grenzen an /api/hooks (T7, R-2125) stehen in scripts/dev/oasdiff-err-ignore.txt und in der Kopie in scripts/tests/openapi_breaking_test.sh; openapi_breaking_test 44 passed, 0 failed; openapi-breaking.sh server gegen origin/main rc=0.
- R-1951: Stall-Schutz für das Relay statt Gesamtfrist im gemeinsamen `ah_common.smtp` (Spec, Trade-offs).
- R-2120: Der Trigger beendet die Transaktion der get_db-Session mit `rollback` vor dem Lauf, statt für den Lookup eine eigene Session zu öffnen: Tests überschreiben get_db, eine eigene Session sähe deren Daten nicht.
- R-2121: Eigener Parameter `public` in `run_hook_script`, weil der Admin-Lauf (`run_hook_manually`) ebenfalls `hook_type="webhook"` übergibt und den stderr weiter zeigen soll.
- T6: Der CONCURRENTLY-Block steht am Anfang von upgrade/downgrade und loescht vorher einen liegengebliebenen Index gleichen Namens (if_exists): autocommit_block committet die offene Transaktion des Laufs, sonst blieben die Schritte davor ohne Versionsstempel stehen und jeder Neustart scheiterte an DuplicateTable (reviewer T6). Rot-Probe ohne den Drop: DuplicateTable.
- T7: Die Chat-ID-Grenze (`^-?[0-9]{1,20}$`) steht schon auf main (50b486bb9) samt Test; T7 zieht nur Event-Text und Hook-Felder nach. Die Grenzen zaehlen Zeichen (pydantic max_length), nicht Bytes.
- T9: Kürzen im Server statt im Alerter: der Alerter liegt im offenen Zug kern-monitoring-64, und jeder Erzeuger bleibt so ohne 422; die Grenze schützt weiter Speicher und Mail.
