# FRP-Server: Eingaben, Bulk-ZIP, Policy-Kosten, Abgleich, Aktivierung, frps-Image — Task-Ledger
Status: bereit · Branch: feature/kern-frp-16 · Review: pro Task
Spec: docs/features/kern-frp-16.md (Roadmap R-1954, R-1997, R-1998, R-2002, R-2126, R-2127, R-2128, R-2129, R-2130, R-2131, R-2132, R-2133, R-2134)
Heavy: linux-full — Server-API (FRP, Provisioning) und das frps-Image aus docker-compose; Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — HTTPS-Tunnel nur mit Hostname, Generator lässt Altzeilen aus (R-1954)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/schemas.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/frp/config_generator.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/test_frp_toml_roundtrip.py, apps/server/app/modules/frp/generate_router.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @96ff0cdf3 2026-12-10T18:13:18+01:00
Review: approve (.ah-out/review/kern-frp-16/T1.verdict.json)
Änderung: Für den Endzustand eines Tunnels mit `tunnel_type = "https"` (create und update, auch beim Typwechsel und beim Leeren von `custom_domains`) muss mindestens ein nicht leerer Hostname in `custom_domains` stehen oder `extra_config.subdomain` gesetzt sein, sonst 422. Neuer Filter `without_hostless_https` in `active_tunnels`, nach dem Muster der übrigen `without_*` (einmal gewarnt). Damit wirkt er auch auf Policy und Bulk-ZIP. Das Verhalten von frpc wird vorher an der frp-Quelle nachgelesen und unter `## Entscheidungen` festgehalten.
Beweis: Audit 2026-12-09 FRP-03, main@970875b74 apps/server/app/modules/frp/config_generator.py:496 (Proxy ohne customDomains geschrieben)
Dedup-Key: bug:server:tunnel_router.py:audit-2026-12-09-frp-03
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_frp_toml_roundtrip.py
Doku: → T12

### T2 — Ausdrückliches null und freies protocol an den Tunnel-Routen (R-1997)  [?] (oasdiff-Ausnahmen für null→422 (tunnel_type, protocol, local_ip, name, server_addr) und protocol-Enum ssh|rdp|web in scripts/dev/oasdiff-err-ignore.txt annehmen?)
Komponente: server · Dateien: apps/server/app/modules/frp/schemas.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/frp/config_router.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/test_openapi_snapshot.py, apps/server/tests/openapi.snapshot.json
Änderung: In `FrpTunnelUpdate` und `FrpServerConfigUpdate` gibt ein ausdrückliches `null` für nicht-nullbare Felder (`tunnel_type`, `protocol`, `local_ip`, `name`, `server_addr`) 422, wie es `bind_port` schon tut. `protocol` wird `Literal["ssh", "rdp", "web"]`. `except IntegrityError` meldet nur eine Verletzung von `uq_frp_tunnel_visitor_port` als Port-Konflikt, andere Verletzungen bekommen 409 mit eigenem Text. Test: je Feld ist `null` → 422 und die Zeile bleibt unverändert, dazu eine fremde IntegrityError.
Beweis: Audit 2026-12-09 FRP-04, main@970875b74 apps/server/app/modules/frp/tunnel_router.py:322-334,385-387
Dedup-Key: bug:server:tunnel_router.py:audit-2026-12-09-frp-04
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_openapi_snapshot.py
Doku: → T12
Abhängt von: T1

### T3 — dashboard_user ohne Doppelpunkt, dashboard_port nicht gleich vhost_https_port (R-2131)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/schemas.py, apps/frps/frps-supervisor.sh, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/test_frps_supervisor.py, apps/server/app/modules/frp/config_router.py, apps/server/app/modules/frp/startup_checks.py, apps/server/tests/test_frp_config.py, apps/server/tests/test_frp_extra_config.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @195666f38 2026-12-10T18:40:20+01:00
Review: approve (.ah-out/review/kern-frp-16/T3.verdict.json)
Änderung: `:` in `dashboard_user` → 422 (Create und Update). `dashboard_port_refused` nimmt `vhost_https_port` mit auf (Create, Update gegen den gespeicherten Wert). `check_config` des Supervisors weist denselben Port-Fall und einen Benutzer mit `:` mit eigenem Grund-Code ab, damit Altzeilen gemeldet werden.
Beweis: Audit 2026-12-09 FRP-16, main@970875b74 apps/frps/frps-supervisor.sh:857-859; apps/server/app/modules/frp/schemas.py:242-258
Dedup-Key: bug:server:frps-supervisor.sh:audit-2026-12-09-frp-16
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_frps_supervisor.py tests/test_frp_config.py tests/test_frp_extra_config.py
Doku: → T12

### T4 — Bulk-ZIP: eine Visitor-Datei je berechtigtem Benutzer (R-1998)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/generate_router.py, apps/server/tests/test_frp_permissions.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @bba5edf6b 2026-12-10T18:56:02+01:00
Review: approve (.ah-out/review/kern-frp-16/T4.verdict.json)
Änderung: `gen_bulk_zip` schreibt für jeden Admin und jeden zugeordneten Benutzer `visitors/<name>.toml` mit dem STCP-Satz, den dieser Benutzer sehen darf. Der namenlose Rückfall `visitor.toml` (Benutzer `ops-admin`) entfällt. Die zwei Tests, die `visitor.toml` pinnen, ziehen mit. Neuer Test: Für jede `visitors/*.toml` steht ihr `user` in `allowUsers` jedes Tunnels, den sie trägt.
Beweis: Audit 2026-12-09 FRP-05, main@970875b74 apps/server/app/modules/frp/generate_router.py:240-257
Dedup-Key: bug:server:generate_router.py:audit-2026-12-09-frp-05
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_permissions.py tests/test_frp_input_hardening.py tests/test_openapi_snapshot.py
Doku: → T12

### T5 — FrpServerConfig.tunnels nicht mehr eager (R-2002)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/models.py, apps/server/app/modules/frp/config_router.py, apps/server/tests/test_frp_query_count.py, apps/server/tests/test_frp_config.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @5b717b2f8 2026-12-10T19:01:33+01:00
Review: approve (.ah-out/review/kern-frp-16/T5.verdict.json)
Änderung: Die Beziehung verliert `lazy="selectin"`, `passive_deletes="all"` bleibt. Wer `config.tunnels` liest, lädt die Tunnel ausdrücklich. Test: Query-Count um `config-hash` zeigt kein ungefiltertes `SELECT … FROM frp_tunnels`. Löschen der Config mit Tunneln setzt `frp_config_id` nicht auf NULL.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_query_count.py tests/test_frp_config.py
Doku: keine (interne Ladestrategie)

### T6 — Policy: Konfliktsuche indexiert, Vorab-Bau wiederverwendet (R-2129)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/policy.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/tests/test_frp_policy.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @0b14b4c0b 2026-12-14T08:08:48+01:00
Review: approve (.ah-out/review/kern-frp-16/T6.verdict.json)
Änderung: `_conflicts` indexiert exakte Hostnamen in einem Dict und hält Wildcards in einer eigenen Liste. Damit ist es nicht mehr quadratisch. Die Konfliktprüfung vor dem Schreiben und `sync_policy` danach bauen die Proxies nur einmal je Anfrage. Test: Äquivalenz der neuen gegen die alte `_conflicts` auf den bestehenden Fällen und auf zufälligen Hostnamen-Mengen (fester Seed); ein Größentest mit 2 000 Hostnamen und Zeitgrenze.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_policy.py
Doku: keine (gleiche Ergebnisse, nur schneller)
Abhängt von: T1

### T7 — FRP-Schreibpfade unter einem Advisory-Lock, Visitor-Port mit Wiederholung (R-2132)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/_helpers.py, apps/server/app/modules/frp/config_router.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/tests/test_frp_tunnels.py, apps/server/tests/test_frp_config.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @9e17a456e 2026-12-14T08:24:20+01:00
Review: approve (.ah-out/review/kern-frp-16/T7.verdict.json)
Änderung: Create der Config und Create/Update eines Tunnels nehmen zuerst `pg_advisory_xact_lock` mit einem festen Schlüssel. Ein automatisch vergebener Visitor-Port, der an `uq_frp_tunnel_visitor_port` scheitert, wird einmal neu vergeben. Test: Zwei Sessions gegeneinander (Muster der Race-Tests des Provision-Tokens). Ergebnis: genau eine Config, genau ein Tunnel je Hostname, beide automatisch vergebenen Ports belegt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_tunnels.py tests/test_frp_config.py
Doku: keine (Nebenläufigkeit, kein sichtbares Verhalten außer dem behobenen)
Abhängt von: T6

### T8 — frps.toml im Minutenlauf abgleichen, Minutenlauf auf einen Worker (R-2127, R-2129)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/policy.py, apps/server/app/modules/frp/docker_manager.py, apps/server/tests/test_frp_policy.py, apps/server/tests/test_frp_docker_manager.py, apps/server/app/modules/frp/config_router.py, apps/server/tests/test_frp_config.py, apps/server/app/main.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @20d78128b 2026-12-14T08:40:36+01:00
Review: approve (.ah-out/review/kern-frp-16/T8.verdict.json)
Änderung: `keep_policy_current` gleicht je Runde auch `frps.toml` ab: Es vergleicht den Inhalt und schreibt nur bei einer Abweichung, atomar. Das Schreiben startet frps neu, deshalb gilt `warn_restart` wie bisher. Die Runde nimmt `pg_try_advisory_lock`, Worker ohne Lock überspringen sie. Test: Ein gescheitertes Schreiben wird in der nächsten Runde nachgeholt. Eine unveränderte Datei behält ihre mtime. Ein zweiter Worker ohne Lock baut nichts.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_policy.py tests/test_frp_docker_manager.py tests/test_frp_config.py
Doku: → T12
Abhängt von: T7

### T9 — Aktivierung: Monitor-Key erst nach den DB-Schritten ersetzen (R-2126)  [x]
Komponente: server · Dateien: apps/server/app/modules/provisioning/router.py, apps/server/app/modules/provisioning/helpers.py, apps/server/app/modules/enrollment/service.py, apps/server/tests/test_provisioning.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e5d50cc91 2026-12-14T08:44:08+01:00
Review: approve (.ah-out/review/kern-frp-16/T9.verdict.json)
Änderung: `activate_provision` führt alle DB-Schritte mit `flush` aus: `frp_key_generation`, `build_frp_bundle` und `mint_enrollment_token` mit einem neuen Schalter `commit=False` (Standard bleibt `True`). Erst danach kommt `fetch_or_skip_monitor_key`, dann der Commit. Die Zeilensperre hält bis zum Commit. `fetch_or_skip_monitor_key` fängt `ValueError` aus `resp.json()` wie einen Transportfehler. Test (zuerst rot): Wirft `build_frp_bundle`, dann sieht der Monitoring-Stub keinen POST. Scheitert der Monitoring-Aufruf, rollt die Aktivierung zurück wie bisher.
Beweis: Audit 2026-12-09 FRP-11, main@970875b74 apps/server/app/modules/provisioning/router.py:227-244
Dedup-Key: bug:server:router.py:audit-2026-12-09-frp-11
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provisioning.py
Doku: keine (Reihenfolge intern)

### T10 — Fremde JSON-Antworten prüfen, Progress gibt die Session vor dem HTTP-Aufruf frei (R-2130, R-2128)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/status_router.py, apps/server/app/modules/provisioning/progress.py, apps/server/app/modules/provisioning/router.py, apps/server/tests/test_frp_status.py, apps/server/tests/test_provisioning_progress.py, apps/server/app/modules/provisioning/helpers.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @640d76297 2026-12-14T08:50:52+01:00
Review: approve (.ah-out/review/kern-frp-16/T10.verdict.json)
Änderung: `_from_dashboard` behandelt eine Nicht-JSON-Antwort oder eine falsche Form (Liste statt Objekt) wie einen Transportfehler und gibt einen Fehlertext statt 500. `_monitor_state` lässt bei `hostFacts` nur `str` durch. `provision_progress` liest den DB-Teil, gibt die Session frei (Muster `require_scope_brief`, R-1695) und fragt erst dann den Monitoring-Dienst. Test (zuerst rot): ein Stub mit HTML, einer mit JSON-Liste und einer mit Zahl in `hostFacts.os` ergeben 200 mit Fehlertext bzw. `null`. Während `_monitor_state` ist keine Verbindung ausgecheckt.
Beweis: Audit 2026-12-09 FRP-15, main@970875b74 apps/server/app/modules/frp/status_router.py:71,79; FRP-13 provisioning/router.py:86-97
Dedup-Key: bug:server:status_router.py:audit-2026-12-09-frp-15
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_status.py tests/test_provisioning_progress.py tests/test_provisioning.py
Doku: keine (Fehlerbehandlung)
Abhängt von: T9

### T11 — frps-Image: Werkzeuge selbst installieren, Healthcheck mit Heartbeat-Alter und Zertifikatsablauf (R-2133, R-2134)  [x]
Komponente: server · Dateien: apps/frps/Dockerfile, apps/frps/frps-supervisor.sh, apps/server/tests/test_frps_supervisor.py, apps/server/tests/test_frps_policy_image.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @4dcd71574 2026-12-14T09:16:23+01:00
Review: approve (.ah-out/review/kern-frp-16/T11.verdict.json)
Änderung: Das Dockerfile installiert `su-exec`, `openssl`, `curl` und `gawk`/`awk` ausdrücklich (`apk add --no-cache`). `health` gibt Exit 1, wenn der Heartbeat in `status.json` älter als drei Poll-Intervalle ist. `poll` prüft das Zertifikat der laufenden Kopie mit `openssl x509 -checkend 0` und wechselt bei Ablauf auf den Grund `cert_expired`. Test: Bei alter Statusdatei Exit 1, bei frischer Exit 0. Das abgelaufene Zertifikat der laufenden Kopie wechselt Zustand und Grund. Ein Image-Test findet jedes vom Supervisor gerufene Programm im Image (Docker auf der Dev-Box vorhanden; ein SKIP ist rot).
Beweis: Audit 2026-12-09 FRP-19, main@970875b74 apps/frps/frps-supervisor.sh:969-976,390-393; FRP-18 apps/frps/Dockerfile:31-35
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor.py tests/test_frps_policy_image.py
Doku: → T12
Abhängt von: T3

### T12 — Doku: Hostname-Pflicht, Bulk-ZIP, frps.toml-Abgleich, Healthcheck  [x]
Komponente: scripts · Dateien: docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, docs/developer/server.html, docs/en/developer/server.html, changelog.d/kern-frp-16.md, docs/admin/betrieb.html, docker-compose.yml, docs/en/admin/operations.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @96583e869 2026-12-14T09:26:35+01:00
Review: approve (.ah-out/review/kern-frp-16/T12.verdict.json)
Änderung: Die Admin-Doku nennt die Hostname-Pflicht für HTTPS-Tunnel und die `visitors/<name>.toml` im Bulk-ZIP. Die Entwickler-Doku beschreibt den `frps.toml`-Abgleich im Minutenlauf (ein Worker) und den Healthcheck mit Heartbeat-Alter. Das Changelog-Fragment ist umlautfrei und trägt die Einträge unter `### Fixed`/`### Changed`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/frp-tunnel.html DE+EN · docs/admin/betrieb.html + docs/en/admin/operations.html · docs/developer/server.html DE+EN · docker-compose.yml (Kommentar) · changelog.d/kern-frp-16.md
Task-Review: am Ende
Abhängt von: T11

## Entscheidungen
- T1: frp-Quelle `pkg/config/v1/validation/proxy.go` (`validateDomainConfigForClient`): frpc lehnt einen http(s)-Proxy ab, wenn `subDomain` leer und `customDomains` leer ist. Die API verlangt darüber hinaus einen nicht leeren Eintrag (leere Einträge nach dem Komma-Split zählen nicht), `subdomain` in `extra_config` zählt in jeder Schreibweise (frp mappt Felder ohne Rücksicht auf Groß-/Kleinschreibung).
- T1: Beim Update wird die Regel nur geprüft, wenn `tunnel_type`, `custom_domains` oder `extra_config` gesendet werden. Eine alte Zeile ohne Hostnamen bleibt für andere Änderungen editierbar; der Generator lässt sie aus, bis sie einen Hostnamen bekommt.
- T3: Kein neuer Grund-Code im Supervisor: ein neuer Code änderte den Statusvertrag (`REASONS` in `supervisor_status.py`, Web-Zuordnung, Betriebsdoku). `check_config` meldet beide Fälle als `verify_failed` wie die übrigen Port-Regeln; die Altzeile nennt `_report_rejected_fields` beim Start mit Feld und Regel (`dashboard_user`: „ohne Doppelpunkt“, `dashboard_port` mit dem Vhost HTTPS Port).
- T3: `Abhängt von: T2` entfällt: T2 wartet auf Kevins Antwort zur oasdiff-Ausnahme, T3 berührt in `schemas.py` andere Stellen. Das Update prüft den Dashboard-Port jetzt auch, wenn nur `vhost_https_port` gesendet wird; der 422 nennt das erste gesendete Feld in der Reihenfolge dashboard_port, bind_port, vhost_https_port.
- T6: Die Tunnel-Routen geben die Policy-Eingaben ihrer Konfliktprüfung (vor dem Commit gelesen) an `sync_policy` nach dem Commit weiter. Zwischen Prüfung und Commit ändern `_attach_auto_connection` und `follow_tunnel` nur `connection_id` bzw. die Verbindung, die der Generator nicht liest. Committet eine andere Anfrage dazwischen und schreibt zuerst, überschreibt der ältere Stand ihre Policy, bis der Minutenlauf (60 s) ihn ersetzt; dasselbe Fenster gab es schon zwischen Lesen und Schreiben einer Synchronisation, es wird um den Commit länger. Die Sperre aus T7 endet mit dem Commit und schließt es nicht; eine Sperre über alle Schreiber der Policy ist eine eigene Roadmap-Zeile.
- T7: Der Lock (`pg_advisory_xact_lock(hashtext('adminhelper.frp.write'))`) steht vor dem ersten Lesen der Route und hält bis zum Commit. Die einmalige Neuvergabe des Visitor-Ports gibt es nur beim Create (SAVEPOINT um den ersten Flush): unter dem Lock kollidiert kein FRP-Schreiber mehr; das Update vergibt ebenfalls unter dem Lock und behält bei einer Kollision den 409. Die Race-Tests warten gezielt auf einen Advisory-Lock (`wait_event = 'advisory'`), nicht auf den Unique-Index.
- T8: Die Runden-Sperre (`pg_try_advisory_lock(hashtext('adminhelper.frp.sync'))`) hält ein Worker auf einer eigenen Verbindung, solange sie lebt; jede Runde prüft sie mit `SELECT 1` und versucht es neu, wenn sie weg ist. Beim Freigeben wird die Verbindung verworfen (`invalidate`), nicht an den Pool zurückgegeben, wo ihre Sitzung die Sperre weiter hielte. Der Minutenlauf schreibt `frps.toml` nur, wenn eine DB-Config da ist und die Datei abweicht (Inhalt oder Modus 0600); eine Datei ohne Config entfernt weiter nur der Start (`ensure_frps_config`). Die Tests nehmen die Sperre über `pg_engine`, weil die App-Engine in Tests gesperrt ist (`_no_app_engine`). Die Runde liest die Config und schreibt `frps.toml` unter der Schreibsperre aus T7, die bis zum Ende ihrer Sitzung reicht; Update und Delete der Config nehmen sie auch (Reviewer-Fund): sonst schriebe eine Runde, die vor einem Delete gelesen hat, die gelöschte Config nach dessen `remove_frps_config` zurück, und nur der Start räumte sie weg.
- T9: `fetch_or_skip_monitor_key` nimmt nur einen String unter `apiKey` aus einem JSON-Objekt; HTML, eine Liste oder ein Nicht-String geben `None` mit Warnung (vorher 500 bzw. eine Antwort, die die Response-Validierung verwirft). Der Rollback-Test zählt Commits statt Zeilen, weil die Route im Test die geteilte `db_session` nutzt und ein Rollback dort die Testdaten des Savepoints mitnähme.
- T10: `build_progress` schließt die Request-Session nach seinen Lesezugriffen selbst und fragt erst dann den Monitoring-Dienst; `require_scope_brief` allein reichte nicht, weil `get_current_admin` über `get_db` liest und die Session damit ihre Verbindung hielte. `provisioning/router.py` bleibt daher unverändert, dafür übersetzt die Task die neue Logzeile aus T9 in `provisioning/helpers.py` ins Englische (Reviewer-Nit T9). Eine Dashboard-Antwort, die keine Proxy-Liste ist, gilt beim ersten Typ als Fehler, bei den übrigen wird der Typ ausgelassen, wie bei einem Transportfehler.
- T11: Das Dockerfile installiert `su-exec`, `openssl` und `curl` ausdrücklich; `awk` und die übrigen Werkzeuge bleiben bei busybox, denn ein `gawk` würde das awk der Tests ersetzen, ohne etwas zu beheben. Den Bestand prüft ein Image-Test gegen die Liste aller Programme, die der Supervisor aufruft. Läuft das Zertifikat der laufenden Kopie ab, meldet `report` `degraded`/`cert_expired`, und frps läuft weiter: Ein Stopp brächte nichts zurück, und ein erneuertes Zertifikat in der Eingabe ersetzt die Kopie beim nächsten Poll. Der Test-Helfer `_status_doc` schreibt jetzt einen frischen Heartbeat, weil sein fester Zeitstempel nach der neuen Regel veraltet wäre.
- T12: Der Healthcheck mit Heartbeat-Alter und `cert_expired` steht in der Betriebsdoku (`betrieb.html#frps-supervisor`, EN `operations.html`), wo der Healthcheck schon beschrieben war, nicht in der Entwickler-Doku; die Entwickler-Doku beschreibt den `frps.toml`-Abgleich und die Visitor-Dateien des Bulk-ZIP. Der Kommentar am frps-Healthcheck in `docker-compose.yml` nennt jetzt das Heartbeat-Alter (Reviewer-Nit T11); deshalb braucht T12 ein Task-Urteil. Die Dashboard-Regeln aus T3 stehen unter „Dashboard-Port“ in `frp-tunnel.html`.
