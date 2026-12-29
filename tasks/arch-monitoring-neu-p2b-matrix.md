<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-monitoring-neu-p2b-matrix — Task-Ledger
Status: erledigt · Branch: feature/arch-monitoring-neu-p2b-matrix · Review: pro Task
Spec: docs/features/arch-monitoring-neu-p2b-matrix.md (Roadmap R-1903)
Heavy: linux-full — Monitoring-Migration (`monitor_checks`, `monitor_states`), geänderter Push-, Scheduler- und Alarm-Pfad und eine erweiterte Desktop-Journey; dazu vor dem Merge die Live-Spec der Ausnahmen auf der warmen Desktop-VM mit Screenshots (T8); kein Gateway-, PKI-, Agent-, FRP- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Stand `origin/main@91e4c38b3`, Alembic-Kopf `e7a9c1d3f5b8`. Vervollständigt die Wirkungs-Matrix der Ausnahmen
(ADR 0004 §7; Kevin 2026-11-30: eigene Zeile hinter P2b).

Invarianten über alle Tasks:
- Jede bestehende Ausnahme wirkt wie heute (Geltung, Rang, Dauer, Schalter, Listen-Rundreise alter Desktops), bis auf
  die zwei Korrekturen der Spec (stiller Beginn, Text der Glocke). Ohne eine neue Kombination bleiben beide neuen Spalten
  leer.
- Im Zweifel wird gemeldet: Fehlt eine Angabe (Tag, Bedingung, Bericht), gilt die Ausnahme nicht.
- Der Beginn einer Ausnahme meldet nie „wieder OK“; ihr Ende meldet den aktuellen Stand nach.

Regeln für den Bau:
- Neue Quelldateien bekommen den SPDX-Header (`reuse annotate --copyright "Kevin Stenzel" --license
  GPL-3.0-or-later <datei>`).
- Risikopfade (`alembic/versions/*`, `app/schemas.py`, `app/routers/agent.py`, `app/alerter.py`, `app/check_engine.py`):
  `security` je Task dazu, nach `review.sh risk`.
- `tests/test_migrations_smoke.py` läuft ohne Postgres als test-skip: T1 fährt es zusätzlich gegen die Test-DB des
  Worktrees und nennt die Summary-Zeile im Commit-Body.
- Jedes `Verify:` im Monitoring nimmt `tests/test_module_boundaries.py` und bei API-Änderungen den OpenAPI-Snapshot mit.
- Alembic-Kopf: vor jedem Push `origin/main` hereinmergen; wer als Zweiter auf `e7a9c1d3f5b8` aufsetzt, hängt um.
- Belegte Fehler außerhalb des Auftrags werden Roadmap-Zeilen (`roadmap.py add`).

### T1 — Migration und Marke `skipped_by`: `runs` kennt zeitliche und breite Skips (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/alembic/versions/a9c1e3d5f7b0_exception_matrix.py, apps/monitoring/app/models.py, apps/monitoring/app/exception_scope.py, apps/monitoring/app/discovery.py, apps/monitoring/app/module_sync.py, apps/monitoring/tests/test_migrations_smoke.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_discovery_match.py, apps/monitoring/tests/test_module_sync.py, apps/monitoring/tests/_helpers.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 24 test-skips (-- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_exception_scope.py tests/test_discovery_match.py tests/test_scheduler.py tests/test_module_sync.py tests/test_template_sync.py tests/test_objects_api.py tests/test_module_boundaries.py) @109a087dc 2026-12-29T10:20:59+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T1.verdict.json)
Änderung:
- Migration mit `monitor_checks.skipped_by` und `monitor_states.reporting`, beide `nullable`. Der Downgrade löscht erst
  die Ausnahmen, die die Fassung davor nicht kennt, dann die Spalten.
- `runs`, `skipped` und `check_runs` nehmen die Marke neben dem dauerhaften Skip am Check. Noch setzt sie niemand:
  Verhalten unverändert.
- `load_skips` zerfällt in „hält gerade an“ und „eigener dauerhafter Skip“; Modul-Erkennung und `sync_catalog` nehmen
  den zweiten.
- Tests: Upgrade leer, Downgrade löscht genau die neuen Formen; ein Check mit Marke läuft in keinem SQL-Leser; ein
  Modul-Check mit Marke bleibt beobachtet, ein Katalog-Update im Fenster wird ein Fund.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_migrations_smoke.py tests/test_alembic_builtin.py tests/test_exception_scope.py tests/test_discovery_match.py tests/test_scheduler.py tests/test_module_sync.py tests/test_template_sync.py tests/test_objects_api.py tests/test_module_boundaries.py
Doku: → T9

### T2 — Kein Ergebnis und keine Meldung eines Checks, der nicht mehr läuft (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/alerter.py, apps/monitoring/app/alert_bundle.py, apps/monitoring/tests/_helpers.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_check_engine_context.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_alerter_sent_state.py, apps/monitoring/tests/test_alert_bundle.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 10 test-skips (-- tests/test_exception_scope.py tests/test_check_engine_context.py tests/test_check_engine_concurrency.py tests/test_agent_report.py tests/test_alerter.py tests/test_alerter_sent_state.py tests/test_alerter_dispatch.py tests/test_alerter_hub.py tests/test_alerter_cooldown.py tests/test_alert_bundle.py tests/test_bell_catch_up.py tests/test_checks_crud.py tests/test_module_boundaries.py) @5bac234fa 2026-12-29T10:31:58+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T2.verdict.json)
Änderung:
- Zuerst rot: Ein Lauf ist unterwegs, der Check wird ausgeschaltet, das Ergebnis `critical` kommt danach. Heute wird es
  geschrieben und die Glocke zeigt den Alarm.
- `running_now` wertet dazu die aktiven zeitlichen und breiten Skips live aus.
- `_load_run`, `_apply_locked` (unter der Sperre), `_push_checks` (einmal je Bericht), `_claim_transition` und die
  Auswahl der Sammelmeldung fragen `running_now` und verwerfen sonst.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_scope.py tests/test_check_engine_context.py tests/test_check_engine_concurrency.py tests/test_agent_report.py tests/test_alerter.py tests/test_alerter_sent_state.py tests/test_alerter_dispatch.py tests/test_alerter_hub.py tests/test_alerter_cooldown.py tests/test_alert_bundle.py tests/test_bell_catch_up.py tests/test_checks_crud.py tests/test_module_boundaries.py
Doku: → T9
Abhängt von: T1

### T3 — „Nicht prüfen“ mit Dauer und auf Check-Typ, Server, Tag: `settle` und System-Job (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_sync.py, apps/monitoring/app/scheduler.py, apps/monitoring/app/main.py, apps/monitoring/app/schemas.py, apps/monitoring/app/models.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/bell_catch_up.py, apps/monitoring/tests/test_exception_sync.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_scheduler.py, apps/monitoring/tests/test_template_overrides.py, apps/monitoring/tests/test_bell_catch_up.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 2 test-skips (-- tests/test_exception_sync.py tests/test_exceptions_api.py tests/test_checks_crud.py tests/test_scheduler.py tests/test_tag_sync.py tests/test_template_overrides.py tests/test_bell_catch_up.py tests/test_bell_removed_checks.py tests/test_health.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py) @eb4fe2240 2026-12-29T10:53:54+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T3.verdict.json)
Änderung:
- `exception_sync.settle` nach der Spec: Beginn (Marke, quittiert, Job raus), Ende (Marke leer, `unknown`, Zähler
  bleiben, Job mit letztem Lauf rein, `agent_ping` nach voller Periode), je Check eine Transaktion. Aufruf: Job
  `system:exceptions` alle 60 s, beim Start vor `load_all_checks`, nach `POST`/`PUT`/`DELETE /exceptions`.
- Matrix: `skip` auf `check` mit jeder Dauer, auf `check_type` (mit Tag), `server` und `tag`; mit Bedingung, auf
  `rule`, `cluster` und `all` weiter 422.
- Schalter unter einer fremden Ausnahme: 409 mit ihrem Namen; ein zurückgeschicktes `enabled: false` ändert nichts.
- Glocke: eigener Text, wenn eine Ausnahme den Alarm schließt.
- Tests, die ersten zwei zuerst rot: 24-h-Check mit drei Fehlversuchen und nächtlichem Fenster über mehrere Tage läuft
  und meldet; Neustart mitten im Fenster; verpasster Lauf; Tag kommt und geht; neuer Check auf einem ausgenommenen
  Server; Entwarnung genau einmal; eigener Skip und Fenster zugleich; ein Check wirft, die übrigen folgen; Push gegen
  `settle` in zwei Threads auf der Test-DB.
- Mehr als acht Dateien, weil Matrix, Schalter und Scheduler dieselbe Marke im selben Stand brauchen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_sync.py tests/test_exceptions_api.py tests/test_checks_crud.py tests/test_scheduler.py tests/test_tag_sync.py tests/test_template_overrides.py tests/test_bell_catch_up.py tests/test_bell_removed_checks.py tests/test_health.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py
Doku: → T9
Abhängt von: T2

### T4 — „Nicht prüfen“ auf einem Objekt und stiller Beginn (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/bell_catch_up.py, apps/monitoring/app/routers/objects.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_check_engine_context.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 1 test-skips (-- tests/test_agent_report.py tests/test_objects_api.py tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_checks_crud.py tests/test_smart_checker.py tests/test_checker_forecast.py tests/test_check_engine_context.py tests/test_damping_per_stage.py tests/test_bell_catch_up.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py) @42e4a21c7 2026-12-29T11:10:17+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T4.verdict.json)
Beweis: origin/main@91e4c38b3, `_evaluate_push_check` mit `/data` auf 97 % und einer Ausnahme „nicht bewerten“, deren `starts_at` drei Minuten später liegt: vierter und fünfter Bericht „OK (recovery 1/2)“, dann `RECOVERY` an die Glocke
Änderung:
- Zuerst rot: der Beweis oben als Test. Nimmt ein Bericht ein Objekt oder eine Regel neu aus, gilt eine Besserung als
  quittiert (keine Haltezeit, keine Entwarnung); die Glocke schließt mit dem Text aus T3.
- Der Push-Pfad nimmt Objekte mit aktivem Skip aus wie „nicht bewerten“, vor diesen in der Reihenfolge; die
  Platten-Prognose liest denselben Leser.
- `GET /objects` zeigt sie als `not_collected` mit „Not checked by exception“, ohne Kennzahlen und Attribute. Die Listen
  der alten Desktops nehmen sie nicht auf (`_PLAIN_NO_RATING` bleibt).
- Tests: Platte und Mount mit Skip, der Check bewertet die übrigen; Ende bewertet neu; Listen-Rundreise; Regel-Ausnahme
  mit Fenster.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py tests/test_objects_api.py tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_checks_crud.py tests/test_smart_checker.py tests/test_checker_forecast.py tests/test_check_engine_context.py tests/test_damping_per_stage.py tests/test_bell_catch_up.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py
Doku: → T9
Abhängt von: T3

### T5 — „Nicht bewerten“ auf Check, Check-Typ, Server, Tag: Anzeige und Meldung (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/exception_sync.py, apps/monitoring/app/alerter.py, apps/monitoring/app/bell_catch_up.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/routers/objects.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_exception_sync.py, apps/monitoring/tests/test_exception_scope.py, apps/monitoring/tests/test_status_page_api.py, apps/monitoring/tests/test_alert_bundle.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 2 test-skips (-- tests/test_exception_sync.py tests/test_alerter.py tests/test_alerter_sent_state.py tests/test_alert_bundle.py tests/test_bell_catch_up.py tests/test_objects_api.py tests/test_checks_crud.py tests/test_status_info.py tests/test_status_page_api.py tests/test_response_shapes.py tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py) @c0a85dbb6 2026-12-29T12:15:31+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T5.verdict.json)
Änderung:
- Der Zustand bleibt echt. `GET /checks`, `/checks/{id}`, `/status/summary` und `/objects` (samt Sortierung über Seiten)
  zeigen `ok` bzw. `not_collected` mit Marke und Werten.
- Alerter und Sammelmeldung behandeln die Ausnahme wie „nicht melden“; `settle` quittiert beim Beginn ein gemeldetes
  Problem, die Glocke schließt den Alarm auch dann, wenn der Check stumm ist.
- Tests: Beginn ohne Lauf, Ende meldet mit echten Zählern beim nächsten Lauf, Bedingung auf `status` bei Geltung Server
  schwingt nicht, Heartbeat in der Sammelmeldung, Host-down bleibt, Zählung und Seitenfolge.
- Mehr als acht Dateien, weil Anzeige und Meldung denselben Leser im selben Stand brauchen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exception_sync.py tests/test_alerter.py tests/test_alerter_sent_state.py tests/test_alert_bundle.py tests/test_bell_catch_up.py tests/test_objects_api.py tests/test_checks_crud.py tests/test_status_info.py tests/test_status_page_api.py tests/test_response_shapes.py tests/test_exceptions_api.py tests/test_exception_scope.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py
Doku: → T9
Abhängt von: T4

### T6 — „Nicht melden“ auf Objekt und Regel: eigener Meldestand (R-1903)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/exception_scope.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/alerter.py, apps/monitoring/app/bell_catch_up.py, apps/monitoring/app/exception_sync.py, apps/monitoring/app/check_switch.py, apps/monitoring/app/routers/objects.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/app/schemas.py, apps/monitoring/tests/test_reporting_state.py, apps/monitoring/tests/test_exception_sync.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/openapi.snapshot.json, apps/monitoring/app/models.py, apps/monitoring/tests/test_alerter.py, apps/monitoring/tests/test_alerter_hub.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/app/objects.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 2 test-skips (-- tests/test_reporting_state.py tests/test_alerter_sent_state.py tests/test_alerter.py tests/test_alerter_hub.py tests/test_alert_bundle.py tests/test_exception_scope.py tests/test_bell_catch_up.py tests/test_exception_sync.py tests/test_exceptions_api.py tests/test_objects_api.py tests/test_agent_report.py tests/test_check_engine_context.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py) @6b18b6a39 2026-12-29T14:49:24+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T6.verdict.json)
Änderung:
- Der Push-Pfad bewertet bei aktiver Ausnahme ein zweites Mal ohne die stummen Objekte und Regeln, nach
  `_end_broken_bindings`, und dämpft das Ergebnis mit eigenen Zählern in `reporting` (Start: die des Checks). Auch ein
  nicht gemessener Lauf schreibt `reporting` fort; Schalter und Skip leeren es.
- `apply_result`, `_claim_transition`, `build_message` und `lag_target` lesen den Meldestand; Farbe, Verlauf und
  Objektzustand bleiben die des Checks.
- `GET /objects` nennt die Ausnahme am Objekt, die Details einer Probe nennen stumme Regeln in `muted`.
- Tests: stumme Platte kritisch und zweite Platte fällt aus → Meldung; zweite Platte war beim Beginn schon kritisch →
  weder Entwarnung noch neue Meldung; Beginn über einem gemeldeten Alarm → keine Entwarnung, die Glocke schließt; Ende →
  Nachmeldung; Wechsel der Menge; Regel einer Probe; Bedingung ruht.
- Mehr als acht Dateien, weil Schreiber und alle Leser des Meldestands zusammen wechseln müssen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_reporting_state.py tests/test_alerter_sent_state.py tests/test_alerter.py tests/test_alerter_hub.py tests/test_alert_bundle.py tests/test_exception_scope.py tests/test_bell_catch_up.py tests/test_exception_sync.py tests/test_exceptions_api.py tests/test_objects_api.py tests/test_agent_report.py tests/test_check_engine_context.py tests/test_openapi_snapshot.py tests/test_module_boundaries.py
Doku: → T9
Abhängt von: T5

### T7 — Desktop: Dialog, Marken und Schalter für die volle Matrix (R-1903)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorExceptions.ts, apps/desktop/ui/src/lib/models/monitorExceptions.test.ts, apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/components/monitoring/objects/CheckActions.svelte, apps/desktop/ui/src/components/monitoring/objects/CheckActions.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/detail/RulesDetail.svelte, apps/desktop/ui/src/components/monitoring/objects/detail/detail.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/monitorExceptions.test.ts src/lib/models/monitorObjects.test.ts src/lib/models/monitorCross.test.ts src/lib/models/monitorBackups.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/components/monitoring/objects/CheckActions.test.ts src/components/monitoring/objects/detail/detail.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts) @20c8476cb 2026-12-29T15:31:47+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T7.verdict.json)
Änderung:
- `SCOPE_EFFECTS` trägt die neue Matrix, die mildere Wirkung zuerst; „nicht prüfen“ bekommt alle Dauern und keine
  Bedingung; die Vorauswahl je Geltung bleibt die heutige.
- `isSkipped` meint weiter den angehaltenen Check, nicht ein einzelnes Objekt mit Skip.
- Die Schublade markiert stumme Regeln („wird nicht gemeldet“) neben ausgenommenen. „Aktivieren“ entfällt, wenn eine
  zeitliche oder breite Ausnahme den Check anhält; stattdessen steht dort, welche.
- Tests je Kombination der Matrix, dazu die Schublade und der Schalter.
- Mehr als acht Dateien, die Hälfte davon Tests.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorExceptions.test.ts src/lib/models/monitorObjects.test.ts src/lib/models/monitorCross.test.ts src/lib/models/monitorBackups.test.ts src/components/monitoring/ExceptionDialog.test.ts src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts src/components/monitoring/objects/CheckActions.test.ts src/components/monitoring/objects/detail/detail.test.ts src/components/monitoring/objects/ServerObjectsPage.test.ts src/lib/i18n/i18n.test.ts src/styles/tokens.test.ts
Doku: → T9
Abhängt von: T6

### T10 — Desktop: Nach einer Ausnahme auch die Checks neu laden (R-1903)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/ui/src/components/monitoring/MonitoringHidden.svelte, apps/desktop/ui/src/components/monitoring/MonitoringHidden.test.ts, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.svelte, apps/desktop/ui/src/components/monitoring/objects/ExceptionButton.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring) @383e5ee72 2026-12-29T15:55:13+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T10.verdict.json)
Änderung:
- Fund auf den Bildern des Live-Laufs: Nach dem Anlegen, Ändern oder Aufheben laden nur die Objekte neu, die Checks erst
  mit der Abfrage alle 30 Sekunden. So lange steht der Schalter falsch herum, und weil er umkehrt, hält ein Klick auf
  „Aktivieren“ den laufenden Check dauerhaft an.
- Dialog, Knopf in den Listen und Tab „Ausgeblendet“ laden die Checks gleich mit.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring
Doku: keine (die Anzeige folgt nur schneller)
Abhängt von: T7

### T8 — Desktop-E2E: Live-Spec der neuen Kombinationen mit Screenshots (R-1903)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-exceptions.live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @df6099dd6 2026-12-29T15:56:33+01:00
Review: approve (.ah-out/review/arch-monitoring-neu-p2b-matrix/T8.verdict.json)
Änderung:
- Drei Wege aus der Schublade: Server „nicht prüfen“ bis morgen (alle Objekte nicht erhoben, danach aufgehoben), Check
  „nicht bewerten“ (Objekte grau, Werte sichtbar), Objekt „nicht melden“ (Farbe bleibt, Marke steht).
- Lauf auf der warmen Desktop-VM vor dem Merge, Screenshots hell und dunkel.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: → T9
Abhängt von: T10

### T9 — Doku DE+EN, ADR-Nachtrag und CHANGELOG-Fragment (R-1903)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/adr/0004-monitoring-neuordnung.md, changelog.d/arch-monitoring-neu-p2b-matrix.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @7f00e27ca 2026-12-29T16:19:59+01:00
Review: am Ende (nur Doku, Branch-Review)
Task-Review: am Ende
Änderung:
- Admin-Doku: Matrix, Wirkungen auf den neuen Geltungen, Vorrang, Schalter unter einer fremden Ausnahme.
- Entwickler-Doku: Marke und `settle`, Anzeige „nicht bewerten“, Meldestand, Migration und Downgrade.
- API-Referenz: Matrix und 409; ADR §7: Nachtrag R-1903 zum Vorrang; Fragment umlautfrei; `doc-smoke` lokal fahren.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/adr/0004-monitoring-neuordnung.md, changelog.d/arch-monitoring-neu-p2b-matrix.md
Abhängt von: T8

## Entscheidungen
- 2026-12-29 (Plan): Entwurf vom `advisor` geprüft und umgebaut. Check-weites „nicht bewerten“ ist Anzeige statt
  umgeschriebener Zustand; zeitliche und breite Skips behalten Fehlerzähler und letzten Lauf; Lauf, Ergebnis und Meldung
  prüfen live, ob der Check noch läuft.
- 2026-12-29 (T1): `check_runs` folgt der Marke wie `runs`, die Live-Prüfung ist eine eigene Funktion (`running_now`, T2).
  Entschiede `check_runs` live, bekäme ein im Fenster angelegter Check keinen Job, und endete das Fenster vor dem ersten
  Abgleich, liefe er bis zum Neustart nicht.
- 2026-12-29 (T2): Der Push-Pfad prüft einmal je Bericht statt je Check unter der Sperre (zwei Abfragen statt rund
  vierzig). Die Lücke danach ist Millisekunden groß, und was sie durchlässt, hält `_claim_transition` auf.
- 2026-12-29 (T3): Der Nachhol-Job schließt den Alarm eines angehaltenen Checks auch dann, wenn er zugleich stumm ist,
  wie es der Schalter tut; sonst bliebe er in der Glocke, solange die Stummschaltung gilt. Ein `PUT` hält für „nicht
  prüfen“ fest, worauf es wirkt (Check, Check-Typ, Server, Tag), wie bisher für Check und Cluster.
- 2026-12-29 (T4): Still beginnt eine Ausnahme nur, wenn das Objekt oder die Regel im Lauf davor ein Problem war; sonst
  verschluckte sie eine echte Erholung im selben Lauf. Den Glockentext wählt der Nachhol-Job am Zeitpunkt: Wechselte ein
  ausgenommenes Objekt im selben Lauf wie der Check, hat die Ausnahme den Alarm geschlossen. Eine Probe führt für ihre
  Regeln keinen Zeitpunkt; mit einer ausgenommenen Regel nennt ihre Entwarnung immer die Ausnahme.
- 2026-12-29 (T4, Nit des Prüfers): Die Quittung gilt für genau den Lauf, der das Objekt neu ausnimmt. Ist der Check in
  diesem Lauf aus einem anderen Grund nicht ok, kommt später eine Entwarnung. Selten, und die Glocke stimmt; T9
  beschreibt die Grenze.
- 2026-12-29 (T5): „Nicht bewerten“ auf ganzen Checks ändert nur, was gezeigt und gemeldet wird. Ein ausgeschalteter
  oder angehaltener Check zeigt weiter den Stand, mit dem er anhielt. Host-down und Bedingungen lesen den echten Stand.
- 2026-12-29 (T5, Fund beider Prüfer): `Muting.unrated()` ist nie NULL. Ein Check ohne Server fiel sonst aus Zählung und
  Reihenfolge, sobald irgendein Server „nicht bewertet“ war. Die Quittung prüft unter der Sperre noch einmal, ob die
  Ausnahme gilt.
- 2026-12-29 (T6): Der Meldestand zählt mit eigenen Zählern weiter, wenn etwas stumm wird; ist ein Problem nicht mehr
  stumm, startet er neu mit denen des Checks: Es ist womöglich so lange kritisch wie der Check. Er steht für sich, bis
  die Ausnahmen enden, auch wenn alles Stumme wieder gut ist: Der Check hält dann womöglich noch dessen Status.
- 2026-12-29 (T6, Fund beider Prüfer): `reporting` merkt sich die stummen Objekte und Regeln (`muted`), nicht die Ids der
  Ausnahmen. Ein `PUT` ändert, was eine Ausnahme trifft, und behält ihre Id; der stille Beginn ging so verloren. Worüber
  ein Ergebnis nichts sagt, das bleibt stumm, solange der Check eine Objektzeile dafür hat (so wächst `muted` nicht über
  `MAX_ROWS`); nennt es die übrigen ok (`others_ok`), sind sie es nicht mehr. Eine Regel, die in einem Lauf ohne
  Bewertung dazukommt, wartet auf den nächsten.
  Verlässt eine Ausnahme per `PUT` ihren Check, wird auch der alte sofort neu bewertet.
- 2026-12-29 (T6, Nit): Fiel der Hub bei einer echten Entwarnung aus und ist daneben ein stummes Objekt noch kritisch,
  sagt die nachgeholte Meldung „closed by an exception“. Selten, und die Glocke stimmt; T9 nennt die Grenze.
- Kevin 2026-12-29: T6 bekommt eine dritte Prüfrunde. Runde 2 fand einen Fehler in der Korrektur aus Runde 1; er ist
  behoben, Verify und ganze Suite sind grün.
- 2026-12-29 (T6): Die Alerter-Tests nutzen `MonitorState` statt eines Stellvertreters, weil der Alerter jetzt
  `to_report()` fragt; ihre Erwartungen sind dieselben. Die 422-Fälle „Regel/Objekt nicht melden“ sind mit der Matrix
  erlaubt; an ihrer Stelle stehen die Regel ohne Schlüssel und die Bindung.
- 2026-12-29 (T7): Beim Ändern bietet der Dialog nur an, was `PUT` annimmt: „Nicht prüfen“ und „nicht bewerten“ bleiben
  in ihrem Check (Objekt, Regel, Check) oder auf ihrem Check-Typ, Server, Tag oder Cluster. Beim Anlegen nimmt eine
  gewählte Wirkung den Wechsel der Geltung mit; ohne Wahl beginnt jede Geltung mit ihrer eigenen.
- 2026-12-29 (T7, Prüfrunde 1): Auch die Serverseite hatte einen Knopf „Einschalten“, den der Dienst unter einer Ausnahme
  für Server, Art, Tag oder mit Zeitraum mit 409 ablehnt. Wer den Check anhält, entscheidet jetzt eine Funktion für
  Schublade und Serverseite (`holderOf`). Die Serverseite liest dafür `GET /exceptions`, einmal je Satz angehaltener
  Checks. Ein solcher Check steht nur dann unter „Ausgeschaltet“, wenn er keine Objekte hat, und nennt dort die Ausnahme.
- 2026-12-29 (T3, Fund beider Prüfer): Ein Template-Sync, der den Check noch als angehalten las, nimmt den Job nach dem
  Fensterende wieder weg. Der Job `system:exceptions` gibt deshalb jedem laufenden Check ohne Job einen zurück.
