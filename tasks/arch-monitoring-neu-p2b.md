<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-monitoring-neu-p2b — Task-Ledger
Status: erledigt · Branch: feature/arch-monitoring-neu-p2b · Review: pro Task
Spec: docs/features/arch-monitoring-neu-p2b.md (Roadmap R-1885, R-1826, R-1892)
Heavy: linux-full — Monitoring-Migration (`monitor_exceptions`, `monitor_server_tags`), erweiterte Monitoring-API hinter dem Server-Proxy, geänderter Push-Bewertungspfad und eine neue Desktop-Journey; dazu vor dem Merge die Live-Specs auf der warmen Desktop-VM mit Screenshots hell und dunkel für Kevin (T10, T11); kein Gateway-, PKI-, Agent-, FRP- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Stand `origin/main@105362c7d`, Alembic-Kopf `d0f2a4c6e8b0`. P2b der Monitoring-Neuordnung (ADR 0004 §6.4, §6.5,
§7, §10, §14 Frage 10; Zuschnitt Kevin 2026-11-30 in `docs/features/arch-monitoring-neu-p2.md`). Gebaut werden:
Ausnahme-Dialog aus der Schublade, Ansicht „Ausgeblendet“, Geltung Regel (R-1826) und Tag, wertgebundene und
bedingte Ausnahmen, weitere Dauern für „nicht bewerten“, dazu der Fix der Serverliste (R-1892).

Invariante über alle Tasks: Jede bestehende Ausnahme wirkt Bit für Bit wie heute. Das gilt für Geltung, Rang,
Dauer und Effekt sowie für die Listen-Rundreise alter Desktops (`composed_config`/`split_list`). Status, Grund,
Dämpfung und Benachrichtigung ändern sich nur dort, wo eine neue Ausnahme greift.

Regeln für den Bau:
- Neue Quelldateien bekommen den SPDX-Header (`reuse annotate --copyright "Kevin Stenzel" --license
  GPL-3.0-or-later <datei>`).
- Produktcode importiert nichts aus `src/mockups/` (`isolation.test.ts`). Bausteine werden portiert, das Mockup
  bleibt unverändert.
- Postgres-Tests (`tests/test_migrations_smoke.py`) laufen ohne Postgres in `DATABASE_URL` als test-skip. T1 fährt
  sie zusätzlich gegen die Test-DB des Worktrees und nennt die Summary-Zeile im Commit-Body.
- Risikopfade (`alembic/versions/*`, `app/schemas.py`, `apps/desktop/ui/src/lib/api/types.ts`): `security` je Task
  dazu.
- Alembic-Kopf: vor jedem Push `origin/main` hereinmergen und `scripts/dev/overlap.sh` fahren. Wer als Zweiter auf
  `d0f2a4c6e8b0` aufsetzt, hängt seine Revision um.
- Belegte Fehler außerhalb des Auftrags werden Roadmap-Zeilen (`roadmap.py add`).

### T1 — Migration: Felder für Regel, Tag, Bindung, Bedingung, Prüfung; Tabelle der Server-Tags (R-1885, R-1826)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/models.py, apps/monitoring/alembic/versions/a2c4e6f8b0d2_exception_scopes.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @04f7c6a94 2026-11-30T18:51:59+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T1.verdict.json)
Änderung:
- `MonitorException` (`models.py:604`) bekommt die Spalten `rule_key`, `tag`, `bound_metric`, `bound_value`,
  `cond_object_key`, `cond_field`, `cond_value`, `reviewed_at`, `reviewed_by` und `reviewed_by_id`, alle NULL
  erlaubt. `scope_value` liefert für `rule` den Check und für `tag` das Tag.
- Neues Modell `MonitorServerTag(server_id, tag)` mit Index auf `tag`.
- Revision `a2c4e6f8b0d2` (SPDX) nach `d0f2a4c6e8b0`: legt nur an und nimmt zurück. Bestandszeilen bleiben
  unverändert.
- Tests: Upgrade und Downgrade in `test_migrations_smoke.py`, Bestandszeile mit allen neuen Feldern NULL.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_models_timestamps.py tests/test_exception_scope.py
Doku: → T12

### T2 — Server-Tags beim Tag-Sync ablegen (R-1885)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/tag_sync.py, apps/monitoring/tests/test_tag_sync.py, apps/monitoring/app/server_cleanup.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @782352c7f 2026-11-30T18:55:34+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T2.verdict.json)
Änderung:
- `sync_tag_assignments` (`tag_sync.py:68`) ersetzt bei jedem gelesenen Inventar die Zeilen von
  `monitor_server_tags` je Server: neue Tags anlegen, fehlende löschen.
- Ein nicht lesbares Inventar ändert nichts (wie heute). Server, die `_cleanup_orphans` entfernt, verlieren ihre
  Tags.
- Tests: Anlegen, Wechsel, Entfernen, Inventar nicht lesbar, Server weg.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_tag_sync.py
Doku: → T12
Abhängt von: T1

### T3 — Geltung Regel und Tag, Zustand mit Fenster, Bedingung und Bindung; Melden und Objekt-Marken (R-1885, R-1826)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/alerter.py, apps/monitoring/app/alert_bundle.py, apps/monitoring/app/routers/objects.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/exception_migration.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_alerter.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/app/models.py, apps/monitoring/alembic/versions/a2c4e6f8b0d2_exception_scopes.py, apps/monitoring/tests/test_migrations_smoke.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @6ef70f2d8 2026-11-30T19:17:01+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T3.verdict.json)
Änderung:
- `SCOPE_RANK` (`exception_scope.py:29`) wird `object, rule, check, check_type, server, tag, all`. `covers`
  (`:104`) bekommt die Tags des Servers (ein Lesezugriff je Aufrufer, nicht je Ausnahme) und kennt `rule`,
  `tag` sowie `check_type` mit `tag`.
- Neu `exception_state(exc, now, ctx) -> (state, reason)`: `active | resting | ended`. Gründe:
  - `resting`: `outside_window`, `not_started`, `condition_unmet`, `condition_no_data`;
  - `ended`: `expired`, `ended`, `bound_changed`, `bound_missing`.
  Die Bedingung liest `monitor_object_state.status` bzw. `MonitorState.object_values` des Objekts
  `cond_object_key`. Fehlt das Objekt, ist es weg oder fehlt das Feld, ruht die Ausnahme.
- `load_no_notify` (`:172`) liefert nur Ausnahmen, deren Zustand `active` ist. Alerter (`alerter.py:388/462`),
  Bündel (`alert_bundle.py:207`) und `routers/objects.py` (`_mark` mit `scopeKind` rule/tag, `state`) gehen darüber.
- Zwei Leser für „nicht bewerten“: `load_no_rating`/`load_list_exceptions` (`:212/:227`) liefern nur noch
  schlichte Ausnahmen (dauerhaft, ohne Bindung, ohne Bedingung) für `routers/checks.py` und
  `exception_migration.py`. Neu ist `load_rating_exceptions(db, check_id, now)` für die Engine (T4): alle geltenden
  Objekt- und Regel-Ausnahmen.
- Tests:
  - Rang über alle sieben Geltungen; Tag- und Check-Typ+Tag-Abdeckung.
  - Zustand je Grund; Bedingung ohne Daten ruht.
  - Alerter: eine ruhende Ausnahme unterdrückt nicht, und nach dem Ende wird nachgemeldet.
  - Listen-Rundreise: Ein alter Desktop speichert die Liste, eine zeitliche Ausnahme bleibt bestehen
    (`test_checks_crud.py`).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_alerter.py tests/test_alert_bundle.py tests/test_objects_api.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_migrations_smoke.py tests/test_exceptions_api.py tests/test_maintenance_router.py tests/test_status_history.py tests/test_bell_catch_up.py tests/test_status_page_api.py
Doku: → T12
Abhängt von: T2

### T4 — Engine: „nicht bewerten“ mit Dauer, Bedingung und Bindung; Regel ausnehmen im Probe-Pfad (R-1885, R-1826)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/agent.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/checkers/probe.py, apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_probe_checker.py, apps/monitoring/tests/test_check_engine_context.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @df07652b4 2026-11-30T19:30:17+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T4.verdict.json)
Änderung:
- `routers/agent.py:489` und `check_engine.py:455` setzen `config[NO_RATING]` aus `load_rating_exceptions`. Damit
  wirken Dauer, Fenster und Bedingung.
- Bindung: Nach `evaluate` vergleicht der Push-Pfad bei jeder geltenden gebundenen Ausnahme den Wert
  `bound_metric` des ausgeschlossenen Objekts mit `bound_value`. Weicht er ab oder fehlt er, endet die Ausnahme
  (`ended_at`, `ended_by = "system"`, Grund im Zustand), und derselbe Lauf bewertet ohne sie neu.
- Regel-Geltung: Ein Probe-Check bekommt `config[EXCEPTED_RULES] = {rule_key: exception_id}`. `_rating`
  (`probe.py:219`) wertet diese Regeln nicht aus und führt sie in den Details als `excepted`. Die übrigen Regeln
  bewerten weiter.
- Tests:
  - Fenster innen und außen, Bedingung erfüllt und nicht erfüllt.
  - Bindung gleich, geändert (Ende und Neubewertung im selben Lauf) und fehlend.
  - Regel ausgenommen, während eine andere feuert; einzige feuernde Regel ausgenommen → ok.
  - Ohne neue Ausnahmen bleiben die bestehenden Tests unverändert grün.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py tests/test_probe_checker.py tests/test_probe_when.py tests/test_check_engine_context.py tests/test_agent_resources_checker.py tests/test_exception_scope.py
Doku: → T12
Abhängt von: T3

### T5 — Wirkungs-Matrix vervollständigen (R-1885)  [~] (Kevin 2026-11-30: eigene Zeile R-1903 direkt hinter P2b)
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/scheduler.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/alerter.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_exceptions_api.py
Änderung:
- „nicht prüfen“ mit Dauer und auf Objekt, Check-Typ (+Tag), Server und Tag: Scheduler und Push-Pfad lassen die
  Ausführung zeitabhängig aus.
- „nicht bewerten“ auf Check, Check-Typ (+Tag), Server und Tag: Der ganze Check steht grau.
- „nicht melden“ auf Objekt und Regel.
- Der Dialog (T8) bekommt die Kombinationen additiv.
- Kevin 2026-11-30: nicht in P2b, sondern eigene Zeile R-1903 (Spec, offene Frage 1).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_exceptions_api.py tests/test_agent_report.py
Doku: → T12
Abhängt von: T6

### T6 — API: neue Felder, Matrix-Prüfung, Bindung beim Anlegen, Zustand, Betroffene, Prüfung (R-1885, R-1826)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/schemas.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/tests/test_response_shapes.py, apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/objects.py, apps/monitoring/app/models.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_objects_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @a65057598 2026-11-30T20:10:27+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T6.verdict.json)
Änderung:
- `EXCEPTION_SCOPES` (`schemas.py:380`) + `rule`, `tag`.
- `ExceptionInput` (`:388`) + `ruleKey`, `tag`, `boundMetric`, `boundValue`, `condition {objectKey, field, value}`.
  Die Längen entsprechen den Spalten aus T1.
- `_scope_and_duration` (`:456`) prüft die Matrix der Spec: `no_rating` an object/rule mit jeder Dauer, Bindung
  nur an object ohne Platzhalter, Bedingung nicht an `all`, `skip` wie heute. Alles andere wird mit 422 abgelehnt.
- `routers/exceptions.py`:
  - `rule_key` muss unter den wirksamen Regeln eines Probe-Checks stehen.
  - Bei Bindung liest der Server den aktuellen Wert aus `object_values`; fehlt er → 422, weicht ein mitgeschicktes
    `boundValue` ab → 409.
  - Das Bedingungsobjekt muss auf demselben Server liegen (ADR §15).
  - Neu `POST /exceptions/{id}/review` (`reviewed_*`).
- `ExceptionOut` (`:767`) + die neuen Felder, `state`, `stateReason`, `affected`, `reviewReason`
  (`migrated | permanent_old | no_object`) und `reviewedAt/By`.
- OpenAPI-Snapshot nachziehen.
- Tests: jede Matrix-Zelle angenommen bzw. abgelehnt, Regel unbekannt, Bindung (fehlend, abweichend), Bedingung auf
  fremdem Server, Prüfung, Zustand und Betroffene in der Liste.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_objects_api.py tests/test_openapi_snapshot.py tests/test_response_shapes.py tests/test_openapi_integer_bounds.py
Doku: → T12
Abhängt von: T4

### T7 — Desktop: Typen und Aufrufe der Ausnahme-API (R-1885, R-1826)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/api/monitoring.ts, apps/desktop/ui/src/lib/api/monitoring.test.ts, apps/desktop/ui/src/lib/api/types.contract.test.ts, apps/desktop/ui/src/components/monitoring/objects/KindGroups.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectRow.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @ff1303b7c 2026-11-30T20:31:42+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T7.verdict.json)
Änderung:
- Typen `MonitorException`, `MonitorExceptionInput`, `MonitorExceptionState`; `MonitorObjectException.scopeKind` +
  `rule`/`tag` und `state`.
- `monitoringApi`: `fetchExceptions`, `createException`, `updateException`, `endException`, `reviewException`
  unter `/api/monitoring/exceptions`.
- Contract-Test gegen den OpenAPI-Snapshot aus T6. `sync-from-web.sh --check` einmal fahren und das Ergebnis im
  Commit-Body nennen (Web nutzt die Ausnahme-API nicht).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/api/monitoring.test.ts src/lib/api/types.contract.test.ts
Doku: keine (interne Client-Typen; die API dokumentiert T12)
Abhängt von: T6

### T8 — Desktop: Ausnahme-Dialog aus der Schublade (R-1885, R-1826)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/api/monitoring.ts, apps/desktop/ui/src/lib/api/monitoring.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a4298d4ba 2026-11-30T21:22:12+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T8.verdict.json)
Änderung:
- Den Dialog aus `mockups/monitoring-neu/views/ExceptionDialog.svelte` portieren:
  - Geltungen rund um das Objekt: Objekt, Regel nur bei Regeln, Check, Check-Typ mit Tag-Wahl, Server, Tag des
    Servers aus dem Hub-Inventar.
  - Wirkungen nach der Matrix der Spec; „Nur für mich“ nur mit Server und „bis“, gespeichert als Hub-Server-Mute.
  - Dauern: dauerhaft, bis, Fenster mit Tagen, von–bis und Zeitzone (→ `start_time` + `duration_minutes`).
  - Bindung nur an Objekt; Bedingung über ein anderes Objekt desselben Servers.
  - Vorschau „betrifft N Objekte“, zweiter Schritt in Worten, Ändern und Beenden.
- Matrix und Texte stehen in `lib/models/monitorExceptions.ts`.
- `ObjectDrawer.svelte` (`:372`): Der Knopf „Ausnahme anlegen …“ bzw. „ändern …“ erscheint nur für Admins.
- Tests: Matrix im Dialog, Bindung nur an Objekt, Fenster über Mitternacht, Bestätigungsschritt, Fehler 409/422
  sichtbar, kein Knopf für Nicht-Admins.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/ExceptionDialog.test.ts src/lib/models/monitorExceptions.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/api/monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts src/mockups/monitoring-neu/isolation.test.ts
Doku: → T12
Abhängt von: T7

### T9 — Desktop: Ansicht „Ausgeblendet“ mit Prüfung und den eigenen Hub-Mutes (R-1885)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringHidden.svelte, apps/desktop/ui/src/components/monitoring/MonitoringHidden.test.ts, apps/desktop/ui/src/pages/Monitoring.svelte, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/pages/Monitoring.test.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @2d4d8d2a4 2026-11-30T21:53:02+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T9.verdict.json)
Änderung:
- Neuer Reiter `'hidden'` (`stores/monitoring.ts:39`, `pages/Monitoring.svelte:53`) mit der Liste nach dem
  Mockup `HiddenView.svelte`:
  - Gruppen „zur Prüfung“, „gilt“, „ruht“, „beendet“ (beendet nur auf Wunsch);
  - je Zeile Geltung, Wirkung, Dauer, Zustand mit Grund, Spur und Betroffene;
  - Aktionen: Ändern (Dialog aus T8), Beenden, Geprüft.
- Die eigenen Hub-Mutes stehen in derselben Liste als „nur für mich“ und lassen sich aufheben: Server-Mutes aus
  `GET /api/notifications/server-mutes`, Vorfall-Mutes aus dem Feed (`muted_until`).
- Tests: Gruppen, Prüfgrund, Aktionen rufen die API, Hub-Mutes erscheinen und lassen sich aufheben, Leerzustand.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/models/monitorExceptions.test.ts src/lib/models/monitorObjects.test.ts src/pages/Monitoring.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T12
Abhängt von: T8

### T10 — Serverliste bleibt beim Scrollen stehen (R-1892)  [x]
Komponente: desktop-ui desktop-e2e · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringOverview.svelte, apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/ui/src/styles/app.css
Evidenz: run.sh[quick] desktop-ui desktop-e2e: 2 passed, 0 failed, 16 skipped @a5af7e935 2026-11-30T23:07:03+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T10.verdict.json)
Beweis: arch-monitoring-neu-p2 T13 2026-11-30, Box-Screenshots `server-page-12-fixture-zfs` und `objects-03-groups` (leere Listenspalte nach dem Scrollen); `.mon-split-sidebar` `position: sticky; top: 12px` (`MonitoringOverview.svelte:347`), Grid mit `align-items: start` (`:345`)
Dedup-Key: bug:desktop-ui:MonitoringOverview.svelte:mon-split-sidebar
HEAD: 105362c7d
Änderung:
- Zuerst die Live-Assertion in `monitoring-server-page.live.js`: Die Seite wird gescrollt, danach liegt die
  Oberkante der Seitenleiste im Viewport (`getBoundingClientRect().top >= 0`). Auf HEAD dreimal rot auf der warmen
  Desktop-VM.
- Dann die Ursache zur Laufzeit bestimmen: der scrollende Vorfahr und der erste Vorfahr mit `overflow` ungleich
  `visible` zwischen ihm und der Seitenleiste.
- Fix an der Ursache (CSS, `MonitoringOverview.svelte:341–369`, ggf. `styles/app.css`, dann per `set-files`
  nachtragen). Danach ist die Assertion grün.
- Commit-Body: drei rote Läufe auf HEAD, ein grüner mit Fix, Ursache in einem Satz.
Verify: bash scripts/dev/verify.sh desktop-ui desktop-e2e --strict
Doku: keine (Fehlerbehebung ohne dokumentiertes Verhalten; CHANGELOG über T12)

### T13 — Desktop: Marke „ausgenommen“ an der Regel in der Schublade (R-1826)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/MonitoringHidden.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @e6f3b9b5e 2026-11-30T23:20:03+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T13.verdict.json)
Änderung:
- Die Schublade eines Katalog-Probe-Objekts lädt mit den Regeln die Ausnahmen; eine Regel, die eine geltende
  Regel-Ausnahme dieses Checks ausnimmt, trägt die Marke „ausgenommen“ (`data-excepted`). Eine ruhende, beendete
  oder fremde Ausnahme markiert keine.
- Schließt der Dialog, lädt die Schublade die Ausnahmen neu; ein Fehler steht als Hinweis neben den Regeln, eine
  abgelaufene Sitzung nicht.
- Tests: Marke nur für die geltende Ausnahme des Checks, Neuladen nach dem Dialog, Fehlerhinweis, englischer Text.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T12
Abhängt von: T8

### T11 — Desktop-E2E: Live-Spec der Ausnahmen mit Screenshots (R-1885, R-1826)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-exceptions.live.js, scripts/tests/desktop_e2e_monitoring.sh, apps/desktop/e2e/test/lib/monitoring-live.js, apps/desktop/e2e/test/specs/monitoring-objects.live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped @85f5b1e93 2026-11-30T23:42:17+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T11.verdict.json)
Änderung:
- Neue Spec: Schublade → Dialog → Objekt „nicht bewerten“ bis morgen → Bestätigen → das Objekt steht grau mit
  Marke → „Ausgeblendet“ zeigt die Ausnahme als „gilt“ → Beenden → das Objekt wird wieder bewertet.
- Zusätzlich eine Regel-Ausnahme an einem Modul-Check der Fixture und ein Tag-„nicht melden“, das im Tag ruht.
- Screenshots hell und dunkel (Dialog, Bestätigung, „Ausgeblendet“) für Kevin.
- Der Treiber nimmt die Spec auf.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: → T12
Abhängt von: T9, T13

### T12 — Doku DE+EN und CHANGELOG-Fragment (R-1885, R-1826, R-1892)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/arch-monitoring-neu-p2b.md, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @38b14d463 2026-12-01T00:07:54+01:00
Review: am Ende (nur Doku, Branch-Review)
Task-Review: am Ende
Änderung:
- Admin-Doku: Dialog, Geltungen samt Rang, Wirkungen, Dauern, Bindung, Bedingung, „nur für mich“, Ansicht
  „Ausgeblendet“ mit Prüfung; Cluster über ein Tag.
- Entwickler-Doku: Zustand und Gründe, die zwei Leser für „nicht bewerten“, Server-Tags im Monitoring.
- API-Referenz: neue Felder, `review`, Matrix.
- `changelog.d/arch-monitoring-neu-p2b.md`, umlautfrei.
- `doc-smoke` lokal fahren.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/arch-monitoring-neu-p2b.md
Abhängt von: T11

### T14 — Bedingung: veraltete Werte gelten als ohne Daten (R-1885)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_alerter.py, docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_exceptions_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @04daaf47e 2026-12-01T00:38:23+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T14.verdict.json)
Änderung:
- Aus der Abschlussprüfung. Eine Bedingung liest ihr Objekt nur, solange das letzte Ergebnis seines Checks frisch
  ist: nicht älter als zwei Läufe plus ein Agent-Lauf, wie die Frische einer Regel-Bedingung (`checkers/probe.py`).
  Ein Push-Check läuft mit jedem Bericht seines Agenten: frisch, solange der Agent binnen drei Agent-Läufen berichtet
  hat (`MonitorAgentLiveness`) und das Ergebnis nicht älter ist als zwei Läufe eines höchstens gedrosselten Sammlers
  plus einer. Älter oder nie gelaufen heißt ohne Daten: Die Ausnahme ruht (`condition_no_data`), gemeldet wird.
- Test zuerst rot: Bedingung wahr, Ergebnis veraltet → ruht, die Meldung geht raus.
- Doku DE+EN: Bedingung und Ruhegrund in Admin- und Entwickler-Doku.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_alerter.py tests/test_exceptions_api.py tests/test_objects_api.py tests/test_agent_report.py tests/test_checks_crud.py tests/test_response_shapes.py tests/test_migrations_smoke.py tests/test_rule_model_prototype.py tests/test_alert_bundle.py
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html

### T15 — Regel-Schlüssel öffentlich: kein privater Name über die Modulgrenze (R-1826)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/probe.py, apps/monitoring/app/routers/exceptions.py, docs/features/arch-monitoring-neu-p2b.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @d49afba77 2026-12-01T01:01:48+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b/T15.verdict.json)
Änderung:
- Aus der PR-CI (#742): `tests/test_module_boundaries.py::test_no_private_name_crosses_a_module_boundary` ist rot,
  weil `routers/exceptions.py` das private `_rule_key` aus `checkers/probe.py` importiert (seit T6). Wie in ae1aca701
  (`find_unstorable`) wird der Helfer öffentlich: `probe.rule_key`, alle Aufrufer ziehen mit; kein Verhalten ändert sich.
- Der Grenz-Test ist der rote Test; die Probe- und Ausnahme-Tests decken den Regel-Schlüssel weiter ab.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_module_boundaries.py tests/test_probe_checker.py tests/test_exceptions_api.py tests/test_exception_scope.py
Doku: keine (interner Name, kein dokumentiertes Verhalten)

## Entscheidungen
- Kevin 2026-11-30: P2-Zuschnitt in sechs Schritte, P2b = Ausnahmen bedienen, R-1826 fährt mit (R-1885 diktiert).
- Kevin 2026-11-30: R-1892 angenommen.
- ADR 0004 §14 Frage 10 (Kevin: ja): Cluster über ein Tag; kein eigenes Cluster-Modell.
- ADR 0004 §10: „nur für mich“ bleibt im Hub gespeichert; die Liste „Ausgeblendet“ führt beides zusammen. Daraus:
  kein Hub-Backend in P2b, nur Server-Mutes mit Endzeit.
- ADR 0004 §7: Geltung Regel nur mit „nicht bewerten“.
- Kevin 2026-11-30 (Gate): Wirkungs-Matrix vervollständigen als eigene Zeile R-1903 direkt hinter P2b; T5 `[~]`.
  Bis dahin lehnt der Server die übrigen Kombinationen mit 422 ab, der Dialog bietet sie nicht an.
- T1: Bedingung mit `cond_check_id` neben `cond_object_key` (Abweichung von der Spec). Ein Objekt ist erst über
  Check und Schlüssel eindeutig (`monitor_object_state` PK `check_id, object_key`).
- T1: Der Downgrade löscht, was der Code davor falsch läse: Geltungen rule/tag, Check-Typ mit Tag, gebundene und
  bedingte Ausnahmen, zeitliche „nicht bewerten“. Gleiches Vorgehen wie der P1c-Downgrade (R-1637).
- T3: Neue Spalte `ended_reason` (in Modell und Migration a2c4e6f8b0d2): Den Grund eines Endes durch das System
  (`bound_changed`, `bound_missing`) kann `exception_state` sonst nicht ableiten; ein Ende durch einen Nutzer lässt sie
  leer und heißt `ended`.
- T3: Zusätzlicher Ruhegrund `disabled` für eine ausgeschaltete Ausnahme; eine einmalige nach ihrem Ende ist `expired`,
  auch ausgeschaltet.
- T3: `load_no_notify` bleibt unverändert für `history.py` (Fenster über die Zeit). Neue Leser sind `load_muting(db,
  now)` (aktive „nicht melden“ samt Tags, für Alerter, Bündel und Objekte) und `load_rating_exceptions` (Engine, T4);
  Abweichung vom Task-Text, der `load_no_notify` selbst filtern ließ.
- T3: ADR §15 zur Lesezeit: Hat die Ausnahme einen Server und liegt das Bedingungsobjekt auf einem anderen, gilt die
  Bedingung als ohne Daten (ruht). Die Prüfung beim Anlegen folgt in T6; offen dort, ob Check-Typ/Tag (ohne eigenen
  Server) eine Bedingung tragen dürfen.
- T3: Die Objekt-Marke (`_mark`) bekommt kein Feld `state`: Sie entsteht nur aus aktiven Ausnahmen oder aus der
  Ausschluss-Marke des letzten Laufs; den Zustand liefert `ExceptionOut` (T6).
- T3: Ein bedingtes Fenster ist nicht `is_maintenance_shaped`: Fassade /maintenance und History-Bänder kennen keine
  Bedingung und zeigten es als ganzes Fenster stumm.
- T3: Bündel und Objektliste lesen die Bedingung zum heutigen Stand, auch für einen früheren Zeitpunkt (Werte von
  damals sind nicht gespeichert).
- T4: `bound_value` ist JSON (Kommentar im Modell); verglichen wird nach `json.loads` mit `==` gegen den Wert, wie
  `read_objects` ihn normalisiert (`object_values`): 90 gleich 90.0, Text nur exakt, Zahl nie gleich Text. Ein
  unlesbarer oder nicht skalarer `bound_value` gilt als geändert (endet, das Objekt wird wieder bewertet).
- T4: Die Bindung urteilt nur über ein Objekt, das diese Ausnahme im Lauf ausschloss (`excluded == id`). Fehlt das
  Objekt im Bericht oder schloss es eine Einstellung oder eine Ausnahme mit kleinerer id zuerst aus, bleibt sie
  stehen: Das sagt nichts über den Wert, und bewertet wird das Objekt so oder so nicht.
- T4: Ende durch das System: `ended_by = "system"`, `ended_by_id` leer, `ended_reason` `bound_changed|bound_missing`;
  der Lauf bewertet danach ein zweites Mal ohne die beendeten (eine weitere Ausnahme kann das Objekt übernehmen).
- T4: `load_rating_exceptions` auch für jeden Probe-Check (eine Abfrage mehr je Probe und Bericht); Regel-Ausnahmen
  an den Check gehen als `EXCEPTED_RULES` hinein, Objekt-Ausnahmen als `NO_RATING`.
- T4: `details.excepted` steht nur, wenn eine Regel ausgenommen ist: Die Details eines Checks ohne Ausnahme bleiben
  unverändert (bestehende Tests). Eine ausgenommene Regel verliert ihre Hysterese (`firing`) und steht nicht in
  `resting`.
- T4: `objects.py` braucht keine neue Funktion (Entwurf `metric_values` verworfen): `read_objects` liefert die Werte
  schon so normalisiert, wie `object_values` sie speichert.
- T6: Die Eingabe bleibt snake_case wie die übrigen Felder von `ExceptionInput` (`rule_key`, `tag`, `bound_metric`,
  `bound_value`, `condition {check_id, object_key, field, value}`); die Ausgabe ist camelCase. Die Spec nennt camelCase
  für die Eingabe, T12 zieht sie nach.
- T6: Bedingungs-Matrix nach ADR §15: eine Bedingung nur an den Geltungen check, object, rule und server, und nur, wenn
  die Ausnahme dadurch einen Server hat (zentraler Check ohne Server: 422). Das Bedingungsobjekt muss bestehen, darf nicht
  gone sein und muss an einem Check desselben Servers hängen (sonst 422). Check-Typ, Tag und all tragen keine Bedingung
  (Auflage der Sicherheitsprüfung aus T3).
- T6: Härtung zur Lesezeit: `condition_met` liefert ohne `server_id` der Ausnahme `None` (ruht, `condition_no_data`),
  nicht mehr „gilt“. Den Server aus `check_id` neu abzuleiten ist unnötig: `_apply` setzt `server_id` aus dem Check, und
  `update_check` zieht `server_id` der Ausnahmen eines Checks beim Serverwechsel nach (`routers/checks.py`).
- T6: Geltung tag trägt ihr Tag in `scope_value` wie die übrigen Geltungen, gespeichert in der Spalte `tag`; das Feld
  `tag` engt allein `check_type` auf Server mit dem Tag ein (sonst 422).
- T6: `STANDING_EFFECTS` aufgeteilt in `EFFECT_SCOPES` (Wirkung → erlaubte Geltungen) und `CHECK_BOUND_EFFECTS`
  (Wirkungen, deren Ausnahme an einem Check hängt); `PUT` nutzt dieselben Mengen wie `POST`.
- T6: Gebunden werden nur Objekte, die ausgenommen weiter Kennzahlen melden und deren Name sie über Läufe eindeutig
  trifft: `BINDABLE_KINDS` = mount, disk (temp, realloc, pending, wear, hours auch ausgenommen, `smart.py`
  `_disk_metrics_shown`), container, guest-backup; ein ausgenommener Dienst meldet keine (422). Muster ohne Platzhalter, `match_name` je Art: disk über das Attribut `device`, guest-backup über `vmid`,
  sonst `name`. Treffen mehrere Objekte das Muster mit verschiedenen Werten: 422.
- T6: `PUT` behält den gespeicherten Wert, solange Check, Art, Muster und Kennzahl gleich bleiben; ein mitgeschickter
  abweichender Wert ist 409. Ändert sich eines davon, liest der Server neu, ohne Bindung wird sie gelöscht.
- T6: `affected` zählt die vorhandenen Objekte (nicht gone) je Geltung, unabhängig davon, ob die Ausnahme gerade gilt;
  ein Check ohne eigene Objekte zählt als ein Objekt (`app.objects`).
- T6: `reviewReason` in der Reihenfolge `no_object`, `migrated`, `permanent_old` (90 Tage seit Anlage oder letzter
  Prüfung); keine für eine beendete Ausnahme und 90 Tage nach einer Prüfung.
- T6: Die Prüfung ist eine eigene Spur (`reviewed_*`, `POST /exceptions/{id}/review`), sie setzt `updated_*` nicht: Sie
  ändert nichts an der Ausnahme.
- T6: Die Objektliste liefert je Objekt `pattern` (`object_pattern`: `match_name` maskiert, `None` ohne Namen nach der
  Art); der Dialog aus T8 übernimmt es als Muster.
- T7: `MonitorObjectException` bekommt kein `state`: `ObjectExceptionOut` trägt es nicht (T3), die Objektliste nennt
  nur die gerade geltende Ausnahme. Nur `scopeKind` nimmt `rule` und `tag` auf (Union `MonitorExceptionScope`).
- T7: `MonitorExceptionInput` hat jedes Feld ohne `?`, wie `MaintenanceInput`: `PUT` ersetzt die ganze Ausnahme, ein
  vergessenes Feld fiele sonst still auf den Server-Default. `fetchExceptions` filtert nur nach `include_ended`; die
  Filter `server_id`/`check_id` braucht die Oberfläche aus T8/T9 nicht.
- T8: Die Vorschau „betrifft N Objekte“ zählt im Client: Geltungen über den eigenen Server hinaus (Check-Typ, Tag, alle)
  über `fetchObjects` ohne Server (dazu bekommt `fetchObjects` den Server optional), nur vorhandene Objekte wie `affected`
  des Dienstes; solange die Liste lädt „… Objekte“, nach einem Fehler „? Objekte“. Maßgeblich bleibt `affected` des
  Dienstes nach dem Speichern.
- T8: Die Geltung Objekt nimmt das Muster des Objekts wie `fnmatchcase` des Dienstes: `fnmatchcase` ist im Modell
  portiert, die Testfälle tragen die Antworten von Python 3.13.
- T8: „Nur für mich still“ gibt es nur beim Anlegen und nur an der Geltung Server; es ist ein Hub-Server-Mute
  (`muteServer`), keine Ausnahme des Dienstes. Lehnt der Hub ab, bleibt der Dialog offen.
- T8: Beim Ändern bleibt die Wirkung fest, wie `PUT` es verlangt (422, `routers/exceptions.py`); angeboten werden nur
  Geltungen, die diese Wirkung tragen, „alle“ nur, wenn die Ausnahme sie hat.
- T8: Zeitzone zur Wahl: die der Ausnahme, die des Rechners und UTC. „Bis einschließlich“ ist ein `datetime-local` in
  Ortszeit, gesendet als UTC; `starts_at` einer bestehenden Ausnahme bleibt.
- T8: Eine Bindung behält `existing.boundValue`, solange die Kennzahl gleich bleibt (der Dienst antwortet sonst 409);
  eine neue liest den Wert von jetzt.
- T8: Die Check-Typ-Geltung trägt „alle Server“ im Select als `\u0000` (kein gültiges Tag), gesendet als `tag: null`.
- T8: Die Schublade lädt die geltende Ausnahme per `fetchExceptions` und sucht sie nach `id`; fehlt sie (inzwischen
  beendet), sagt sie das und lädt die Objekte neu. Escape schließt nur den Dialog (`Modal` hält das Ereignis an).
- T8: Die Vorschau folgt der Reihenfolge von `exception_state` (abgelaufen vor abgeschaltet, dann Beginn, Fenster,
  Bedingung); eine Bedingung bietet nur vorhandene Objekte desselben Servers, nicht das Objekt selbst.
- T8: Der Modelltest liest Matrix, Bedingungs-Geltungen und `BINDABLE_KINDS` aus dem Quelltext des Dienstes
  (`schemas.py`, `exception_scope.py`): driftet eine Seite, wird er rot.
- T8: Verify nimmt `src/lib/api/monitoring.test.ts` auf (`fetchObjects` ohne Server).
- T9: Gruppe = Prüfgrund vor Zustand (`hiddenGroup`): eine Ausnahme mit `review_reason` steht unter „Zur Prüfung“,
  gleich ob sie gilt oder ruht. Vom Dienst erloschene (abgelaufen, Bindung weg) kommen immer, von Hand aufgehobene
  nur mit „Aufgehobene zeigen“; Aktionen nur bei `endedAt === null`.
- T9: Ändern ankert am ersten vorhandenen Objekt, das die Ausnahme erfasst (`covers`, ohne `goneAt`); Regeln nur für
  Katalog-Probes wie in der Schublade. Ohne Anker sagt die Zeile das und lädt neu. `ruleText`/`ruleKey` wandern dafür
  aus der Schublade ins Modell `monitorObjects.ts`.
- T9: Der Dialog nimmt Bedingungs-Objekte aus allen Objekten, sobald sie da sind (die Seite zeigt aus der Liste heraus
  keinen Server); eine erst danach eingeschaltete Bedingung beginnt beim ersten davon.
- T9: Hub-Mutes: Server-Mutes aus `fetchServerMutes`, Vorfall-Mutes aus einer Feed-Seite (`CENTER_PAGE`), nur
  `muteSource === 'incident'`; Aufheben über die Store-Funktionen der Glocke, danach lädt nur die Mute-Liste neu.
- T9: Ein abgelehnter Aufruf (404/409: die Liste ist veraltet) geht an `reportError` und lädt die Liste neu. Kein
  eigenes Admin-Gate: die Monitoring-Seite ist admin-only (`AppShell`). Reiter nach „Templates“, vor „Log“ (Mockup).
- T9: Gruppen- und Zustandsschlüssel stehen ausgeschrieben im Code, damit `i18n.test.ts` sie als benutzt findet.
- T13: Spec Punkt 3 verspricht die Marke „ausgenommen“ in der Schublade, keine Task trug sie; nachgetragen vor
  T11, damit die Live-Spec sie prüft.
- T10: Ursache R-1892: `.mon-tab-content` (`styles/app.css`) trug noch `overflow-y: auto` aus dem alten Client
  (5e0dc4fe4, dort mit `flex: 1; min-height: 0` ein eigener Scroller). Ohne Höhengrenze scrollt es nie, war aber der
  nächste Scroll-Container der klebenden Serverliste; gescrollt wird `main.content-main`. Die drei Scroll-Eigenschaften
  fallen, die Flex-Spalte bleibt; sonst klebt in der Monitoring-Seite nichts. Fix in `app.css` statt in
  `MonitoringOverview.svelte` (dort unverändert, bleibt in `Dateien:`).
- T13: Der Kopfkommentar von `MonitoringHidden.svelte` (T9) versprach vom System beendete gebundene Ausnahmen ohne
  „Aufgehobene zeigen“; der Dienst setzt dort `ended_at`, die Liste holt sie nur auf Wunsch. Das Verhalten bleibt
  (beendet ist Geschichte, das Bewerten meldet den Zustand nach), der Kommentar ist korrigiert.
- T11: Die Regel-Ausnahme der Live-Spec nimmt die Port-Probe des e2e-Servers (Katalog-Probe, die der zweite Spec
  übernimmt): Der Fixture-Server hat keinen Modul-Check. „Ruht im Tag“ heißt ein wöchentliches Fenster, das gerade
  nicht gilt (ein Wochentag in drei Tagen); geprüft werden Zustand `resting` ohne Prüfgrund und die Gruppe „ruht“.
- T11: Die warme Box behält, was ein abgebrochener Lauf anlegt: Die Spec beendet ihre Ausnahmen (Grund mit Präfix
  `e2e T11`) und nimmt das Tag vom Fixture-Server vor und nach den Tests. `fixtureReport` wandert dafür mit
  `pushFixtureReport` in `monitoring-live.js` (eine Objekt-Ausnahme gilt erst ab dem nächsten Lauf des Checks).
- T14: Frische einer Bedingung (ADR 0004 §6.4, „zu alt → Richtung Melden“): zwei Läufe des Bedingungs-Checks plus
  ein Agent-Lauf (`AGENT_RUN_S`), dieselbe Grenze wie bei einer Regel-Bedingung (`_stale_after`). Ein geplanter
  Check zählt seinen `interval` als Lauf. Ein Push-Check prüft zwei Dinge: die Lebendmeldung seines Agenten (binnen
  900 s, gleich dem Heartbeat-Standard von 15 min) und sein `last_check` mit dem Lauf eines höchstens gedrosselten
  Sammlers (`MAX_PROBE_FACTOR` 8, also 85 min). Ein Agent-Lauf allein als Lauf wäre zu eng: ein gedrosselter Sammler
  behält seinen Zustand bis 45 min ohne neuen `last_check` (`_THROTTLE_SPARES_AT_MOST`), die Ausnahme ruhte dann
  ohne Grund. Die Lebendmeldung fängt den schweigenden Agenten nach 15 min.
