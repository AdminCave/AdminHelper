# FRP-Nachlese: Hostnamen-Liste, Policy-Abgleich, Healthcheck — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-18 · Review: pro Task
Spec: docs/features/kern-frp-18.md (Roadmap R-2471, R-2476, R-2478, R-2479, R-2482)
Heavy: linux-full — Server-API (FRP) und das frps-Image aus docker-compose; Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — customDomains ohne leere Einträge (R-2471)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/config_generator.py, apps/server/tests/test_frp_input_hardening.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frp_input_hardening.py tests/test_frp_policy.py) @0b05c06ae 2026-12-25T14:49:32+01:00
Review: approve (.ah-out/review/kern-frp-18/T1.verdict.json)
Änderung: R-2471: `generate_frpc_toml` schreibt nur die nicht leeren Einträge von `custom_domains`, auch bei gespeicherten Altzeilen; bleibt keiner, entfällt die Zeile. Test über die erzeugte Datei, je Form der Liste.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_frp_policy.py
Doku: → T5

### T2 — Policy-Abgleiche nacheinander, mit frischem Stand (R-2476)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/policy.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/tests/test_frp_policy.py, apps/server/tests/test_frps_policy_live.py, apps/server/app/modules/frp/models.py, docs/features/kern-frp-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frp_policy.py tests/test_frp_query_count.py tests/test_frp_config.py tests/test_frp_extra_config.py tests/test_users_service.py) @f51208bd4 2026-12-25T15:09:14+01:00
Review: approve (.ah-out/review/kern-frp-18/T2.verdict.json)
Änderung: R-2476: `sync_policy` verwirft den Stand der Session, nimmt eine eigene Advisory-Sperre, liest und schreibt darunter und gibt sie mit dem Rollback am Ende frei. Der Parameter `inputs` entfällt; die Tunnel-Routen prüfen vor dem Commit und lesen danach frisch (der Test zu R-2129 zählt dann zwei Lesungen je Schreibzugriff). Der Kommentar in `create_tunnel` nennt, wann die Constraint noch greift (R-2479). Test: zwei gleichzeitige Abgleiche hinterlassen den zuletzt festgeschriebenen Stand.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_policy.py tests/test_frp_query_count.py tests/test_frp_config.py tests/test_frp_extra_config.py tests/test_users_service.py
Doku: → T5

### T3 — Healthcheck-Grenze mit den Fristen einer Runde (R-2479, R-2482)  [x]
Komponente: server · Dateien: apps/frps/frps-supervisor.sh, apps/server/tests/test_frps_supervisor.py, docker-compose.yml
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor.py) @92c12cd99 2026-12-25T15:20:14+01:00
Review: approve (.ah-out/review/kern-frp-18/T3.verdict.json)
Änderung: R-2479, R-2482: `health` erlaubt dem Heartbeat drei Abfragen plus `FRPS_READ_SECONDS`, `FRPS_STOP_SECONDS` und `FRPS_KILL_SECONDS`; der Kopfkommentar von `check_config` nennt auch `vhostHTTPSPort` und `webServer.user`. R-2478, R-2482: der Ablauf-Test bekommt ein Zertifikatsfenster, das unter Last hält; die R-ID am Healthcheck-Test und am Ablauf-Test wird R-2134.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor.py
Doku: → T5

### T4 — Kommentare, Docstring, Log-Meldung (R-2478, R-2479, R-2482)  [x]
Komponente: server · Dateien: apps/server/app/core/events.py, apps/server/app/modules/frp/generate_router.py, apps/server/tests/test_frps_policy_image.py, docs/features/kern-frp-16.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_events_after_commit.py tests/test_frp_config.py) @7c7921d73 2026-12-25T15:32:24+01:00
Review: approve (.ah-out/review/kern-frp-18/T4.verdict.json)
Änderung: Docstring von `queue_event` ohne die überholte Begründung; Kommentar in `generate_router.py` umbrochen und auf drei Gründe gebracht; R-ID am Programm-Test R-2133; Spec kern-frp-16 verweist für R-1997 auf kern-frp-17.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_events_after_commit.py tests/test_frp_config.py
Doku: keine (Kommentare)

### T5 — Doku und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-frp-18.md, docs/developer/server.html, docs/en/developer/server.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @dd922e64e 2026-12-25T15:35:37+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Healthcheck-Grenze in der Betriebs-Doku DE+EN; CHANGELOG-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/kern-frp-18.md
Task-Review: am Ende

## Entscheidungen
- 2026-12-25: Leere Einträge filtert der Generator, nicht das Schema: die API nimmt weiter an, was sie annimmt, und Altzeilen sind mit behoben.
- 2026-12-25: `sync_policy` arbeitet in der Session des Aufrufers, mit einem Rollback davor und danach: alle Aufrufer
  haben vorher committet, der erste verwirft den Stand, den die Session hält, der zweite gibt die Sperre frei. Eine
  eigene Session hielte je wartendem Request eine zweite Verbindung aus dem Pool.
- 2026-12-25: Die Log-Meldung in `provisioning/helpers.py` (R-2479) ist auf `main` schon englisch; keine Änderung.
