# kern-monitoring-61 — Monitoring-Nachlese: Sperre, Dämpfung, Ersatz-Objekt, Prüfer-Nits — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-61 · Review: pro Task
Spec: docs/features/kern-monitoring-61.md (Roadmap R-1929, R-1931, R-1932, R-1896, R-1894, R-1930)
Heavy: linux-full — Monitoring-Routen und Agent (`apps/agent`, report.go); kein Install-, PKI- oder FRP-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — check-all sperrt erst nach erfolgreicher Arbeit (R-1929)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/findings.py, apps/monitoring/tests/test_findings_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @02f57d382 2026-12-07T13:29:24+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T1.verdict.json)
Änderung: `_check_all_at[server_id]` erst setzen, wenn Scan-Anfrage und Commit gelungen sind; ein scheiternder Commit lässt den nächsten Druck wieder wirken. Test zuerst rot: Commit scheitert, zweiter Druck läuft.
Beweis: main@f15d9dea0 apps/monitoring/app/routers/findings.py:160-163 · Dedup-Key: BUG:monitoring:findings.py:_check_all_at
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_findings_api.py
Doku: keine (internes Verhalten im Fehlerfall); changelog.d/kern-monitoring-61.md → T7

### T2 — Probe-Dämpfung zählt Messungen, nicht Bewertungen (R-1931)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/check_engine.py, apps/monitoring/app/checkers/probe.py, apps/monitoring/tests/test_probe_checker.py, apps/monitoring/tests/test_check_engine.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @9f39b7495 2026-12-07T13:31:49+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T2.verdict.json)
Änderung: Eine Neubewertung eines Probe-Checks mit unverändertem `measured_ts` erhöht `fail_count` nicht und hält den vorigen effektiven Status; erst ein neuer Messwert zählt. Test zuerst rot: drei Bewertungen derselben Messung bleiben gedämpft, drei neue Messungen schlagen durch.
Beweis: main@f15d9dea0 apps/monitoring/app/check_engine.py:91-105 (next_fail_count), apps/monitoring/app/checkers/probe.py:128-140 (measured_ts) · Dedup-Key: BUG:monitoring:check_engine.py:damp-same-measurement
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_probe_checker.py tests/test_check_engine.py
Doku: → T7

### T3 — Ersatz-Objekt: Probe-Werte, eigener Verlauf, Parametergrenzen (R-1932, R-1896, R-1894 Teil 1)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/objects.py, apps/monitoring/app/routers/objects.py, apps/monitoring/tests/test_object_state.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/openapi.snapshot.json
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @6ade1cfcd 2026-12-07T13:37:33+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T3.verdict.json)
Änderung: Das Ersatz-Objekt (kind `check`) trägt die Kennzahlen aus den Probe-Werten seines Ergebnisses; `object_history` liest für das Ersatz-Objekt nur Zeilen aus Zeiten ohne eigene Objekte; `check_id` und `key` bekommen `max_length` wie die übrigen Objekt-Routen. Tests zuerst rot für beide Fehler.
Beweis: main@f15d9dea0 apps/monitoring/app/objects.py:439 (_apply_fallback ohne metrics), apps/monitoring/app/routers/objects.py:258-280 · Dedup-Key: BUG:monitoring:objects.py:fallback-no-metrics, bug:monitoring:routers/objects.py:object_history-fallback
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_object_state.py tests/test_objects_api.py tests/test_openapi_snapshot.py
Doku: → T7

### T4 — Monitoring-Nits aus kern-monitoring-59 (R-1930 Teil 1)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/objects.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/check_engine.py, apps/monitoring/tests/test_object_state.py, apps/monitoring/tests/test_agent_report.py, apps/monitoring/app/catalog/modules/dnsmasq.py, apps/monitoring/tests/test_agent_load_shed.py, apps/monitoring/tests/test_exceptions_api.py, apps/monitoring/tests/test_catalog_dns.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @40b5200aa 2026-12-07T13:55:20+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T4.verdict.json)
Änderung: Fallback-Objekt und Wiederherstellungs-Mail bei `unsupported`, Docstring `dnsmasq.py`, Testname `test_catalog_dns`, Dämpfungszähler, Cache gelöschter Server, `docker_health`-Warnung, quiet-Quittung, Neubewertung eines wegen Lastabwurf nicht gemessenen Checks (`rerate_push_check`, agent.py). Jeder Punkt erst am Code belegt; Verhaltensfix mit Test, ein Punkt ohne Fehler wird eine Zeile unter `## Entscheidungen`. Mehr als acht Dateien möglich: Sammel-Nits einer Komponente.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_object_state.py tests/test_agent_report.py tests/test_agent_load_shed.py tests/test_exceptions_api.py tests/test_catalog_dns.py tests/test_check_engine.py tests/test_probe_checker.py
Doku: → T7
Abhängt von: T2, T3

### T5 — Agent-Nits: plan.go-Kommentar, report.go-Drossel, Rerun-Kette (R-1930 Teil 2)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/plan.go, apps/agent/internal/monitor/report.go, apps/agent/internal/monitor/report_test.go, apps/agent/internal/monitor/plan_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @eb0b34397 2026-12-07T13:42:27+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T5.verdict.json)
Änderung: Verstümmelten Kommentar in plan.go:138 neu fassen; Drossel-Nit in report.go belegen und beheben; Ende-zu-Ende-Test für plan.Rerun → probeWork.rerun → runDueProbes mit mindestens einer Probe.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/...
Doku: keine (interner Agent-Ablauf)

### T6 — Desktop-UI-Nits: Objekt-Seite und Drawer (R-1930 Teil 3, R-1894 Teil 2)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts, apps/desktop/ui/src/components/monitoring/objects/KindGroups.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts, apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @6393d0a11 2026-12-07T14:07:46+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T6.verdict.json)
Änderung: Ein Reload-Fehler schließt die geöffneten Gruppen nicht; Seitentests für `adoptAll`/`adoptNote`; Löschfehler-Test und `isAdmin`-Reset in `ObjectDrawer.test`; `MonitorCheckRule` führt `if_absent`/`unless`/`when` aus `catalog.model.Rule` oder begründet per Kommentar, warum nicht.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects src/lib/api src/lib/stores/monitorObjects.test.ts
Doku: keine (Tests und Typ; Verhalten in T7)

### T7 — Doku und Changelog (alle Zeilen)  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-monitoring-61.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @c7b6e60f0 2026-12-07T14:12:35+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Dämpfung bei Probe-Checks zählt Messungen; Ersatz-Objekt zeigt Probe-Werte und eigenen Verlauf; Satz „ebenfalls auf unknown“ (monitoring.html, Windows-Abschnitt) DE+EN korrigiert; Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html DE+EN · changelog.d/kern-monitoring-61.md
Task-Review: am Ende

### T8 — Entwickler-Doku nachziehen (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @904c97ca4 2026-12-07T14:25:43+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: Abschnitt `GET /objects/history` (Verlauf des Rückfall-Objekts ab dem letzten eigenen Objekt, Grenzen `check_id` 255 und `key` 200 mit 422) und Punkt „Rückfall“ im Objektergebnis (Probe-Werte als `metrics`, Problem in der Haltezeit statt `not_collected`) DE+EN.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/monitoring.html DE+EN
Task-Review: am Ende

### T9 — oasdiff: Grenzen an GET /objects/history als angenommene Einschränkung (R-1894)  [x]
Komponente: scripts · Dateien: scripts/dev/oasdiff-err-ignore.txt, scripts/tests/openapi_breaking_test.sh, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @7678ee079 2026-12-08T11:03:47+01:00
Review: approve (.ah-out/review/kern-monitoring-61/T9.verdict.json)
Änderung: die zwei oasdiff-Befunde der neuen Grenzen an GET /objects/history (`check_id` maxLength 255, `key` maxLength 200, aus T3) je als eigene Zeile in oasdiff-err-ignore.txt; die geschlossene Liste im Test und der Satz in cicd.html DE+EN ziehen nach (Kevin 2026-12-08; PR-CI #759 rot im Check oasdiff).
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

## Entscheidungen
- T2: Der Probe-Checker markiert eine Neubewertung desselben Laufs (`ts` gleich, nicht veraltet) mit `_same_run` in den Details; `apply_result` nimmt die Markierung vor dem Speichern heraus (keine neue Spalte, die Details reichen). Ein veralteter Lauf zählt weiter je Bericht, sonst würde er nie unknown. Der Zähler der Erholung (`ok_count`, consecutive_oks) zählt aus demselben Grund je Messung.
- T3: Das Ersatz-Objekt eines Probe-Checks führt alle Werte seines letzten Laufs als Kennzahlen (Zahl und Text wie in der Karte, ein Flag als `true`/`false`), ohne Grenzen; ein nicht bewertetes Ergebnis trägt keine. Sein Verlauf beginnt beim letzten Zeitpunkt, an dem der Check eigene Objekte trug: das späteste `gone_at` seiner Objekte oder, nach deren Löschung, die letzte Objekt-Zeile im Log. Frühere Zeiten ohne Objekte fallen dabei weg (keine Anlagezeit je Objekt, keine Migration). `max_length` nur am Verlauf (`check_id` 255 wie `ServerId`, `key` `KEY_MAX`); die Liste `/objects` hat keine Grenzen, die der Fund nannte.
- T4: Eine Neubewertung nach einer Ausnahme (`quiet`) zählt in der Dämpfung als derselbe Lauf und bewertet gegen die Details, gegen die der Bericht bewertet wurde (`_last_reports` hält sie je Check): die `docker_health`-Neustartwarnung bleibt bis zum nächsten Bericht, ein wegen Lastabwurf nicht gemessener Check bleibt „Not measured“. Den Bericht eines gelöschten Servers räumt jeder Bericht ab, sobald er älter als `_RERATE_FRESH` ist (kein Import der Router in `server_cleanup`, die Neubewertung nutzt ältere ohnehin nicht). Das Ersatz-Objekt eines nicht bewerteten Checks steht während der Haltezeit beim gemeldeten Problem.
- T4: Die stille Quittung bei `quiet` bleibt: der Bericht ist derselbe, ein Wechsel auf ok kommt also aus der Ausnahme (R-1917, `test_a_no_rating_ends_the_problem_at_once_and_quietly`); eine schon laufende Erholung endet dabei ohne Mail wie bei einem Skip. Die Erholungsmail, wenn eine Probe `unsupported` liefert, ist gewollt (der Check steht ok) und kommt in die Doku (T7). Der Ledger-Pfad `app/checkers/dnsmasq.py` war falsch: der Docstring steht in `app/catalog/modules/dnsmasq.py`, der Test in `tests/test_catalog_dns.py`.
- T6: Die geöffneten Gruppen gingen bei einem Reload-Fehler verloren, weil die Seite die Liste durch den Fehler ersetzte und der Store die Objekte leerte. Jetzt behält der Store bei einem Fehler desselben Servers die zuletzt geladenen Objekte (ein anderer Server startet ohnehin leer), und die Seite zeigt den Fehler über der Liste, wie die Funde („Liste nicht aktuell“). Den Fix trägt der Store, `KindGroups.svelte` bleibt unverändert. Der `isAdmin`-Reset in `ObjectDrawer.test` stand schon im `beforeEach`. `MonitorCheckRule` führt `if_absent`/`unless`/`when` wie `catalog.model.Rule`; die Web-App kennt den Typ nicht (kein `sync-from-web`).
- Probe-Dämpfung: `denied` und `no_credential` kehren vor der Lauf-Marke zurück und zählen je Bericht; beide sind Zustände der Anmeldung, keine Messung, und wiederholen sich mit jedem Bericht (Nit der Abschlussprüfung).
- Kevin 2026-12-08: die zwei oasdiff-Befunde der Grenzen an GET /objects/history werden einzeln in scripts/dev/oasdiff-err-ignore.txt angenommen (Harness-Pfad, wie R-1792/R-1908).
