<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-18 — PKI/Gateway: Eingaben, Zertifikats-Reload, Timeouts, Härtung — Task-Ledger
Status: erledigt · Branch: feature/kern-ca-18 · Review: pro Task
Spec: docs/features/kern-ca-18.md (Roadmap R-2015, R-2017, R-2020, R-2146, R-2147, R-2148, R-2238)
Heavy: linux-full — apps/ca-issuer, apps/gateway und docker-compose.yml (Stack im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — CSR- und Namensprüfung im Issuer  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/app/issuer.py, apps/ca-issuer/app/storage.py, apps/ca-issuer/tests/test_enroll_renew.py, apps/ca-issuer/tests/test_gateway_cert.py, tasks/kern-ca-18.md, apps/ca-issuer/requirements.in, docs/features/kern-ca-18.md
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @410495582 2026-12-10T07:32:19+01:00
Review: approve (.ah-out/review/kern-ca-18/T1.verdict.json)
Änderung: R-2015: `_load_csr` bildet auch die Fehler von `is_signature_valid` und `check_csr_key` (unbekannter
Schlüsseltyp) auf `IssuanceError` ab, also 403. R-2017: `_classify_sans` prüft jeden Namen (IDNA zu A-Label, nur
Hostname-Zeichen, kein Schema, kein Pfad, kein CIDR); ein ungültiger `EXTRA_SANS`-Eintrag wird mit Warnung
übersprungen, ein ungültiger `DOMAIN` beendet den Start mit einer Meldung, die Wert und Grund nennt.
Beweis: R-2015 und R-2017, Audit 2026-12-09 (PKI-03, PKI-05) an main@970875b74; die neuen Tests sind vor dem Fix rot.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_enroll_renew.py tests/test_gateway_cert.py tests/test_storage.py
Doku: → T6

### T2 — Issuer ohne uvicorn-Extras  [x]
Komponente: ca-issuer · Dateien: apps/ca-issuer/requirements.in, apps/ca-issuer/requirements.txt, tasks/kern-ca-18.md, THIRD_PARTY_LICENSES.md
Evidenz: run.sh[quick] ca-issuer: 3 passed, 0 failed, 15 skipped @4025fd524 2026-12-10T07:53:16+01:00
Review: approve (.ah-out/review/kern-ca-18/T2.verdict.json)
Änderung: R-2148: `uvicorn` ohne `[standard]`, Lockfile mit `pip-compile --generate-hashes` neu; `test_entrypoint.py`
belegt das Verhalten zu Forwarded-Headern weiter.
Verify: bash scripts/dev/verify.sh ca-issuer --strict -- tests/test_entrypoint.py tests/test_enroll_renew.py
Doku: THIRD_PARTY_LICENSES.md (Spalte C ohne die Extras)

### T3 — Gateway startet nach dem Material und lädt neues nach  [x]
Komponente: server · Dateien: apps/gateway/docker-entrypoint.sh, docker-compose.yml, apps/server/tests/test_gateway_container.py, apps/server/tests/test_compose_startup_order.py, tasks/kern-ca-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @77efc9e75 2026-12-10T08:15:59+01:00
Review: approve (.ah-out/review/kern-ca-18/T3.verdict.json)
Änderung: R-2238: Gateway `depends_on: ca-issuer: service_healthy`; der Entrypoint startet nginx und prüft danach
regelmäßig die Prüfsumme der vier Dateien, bei Änderung `nginx -t` und `nginx -s reload` (ein halb geschriebenes Paar
lädt erst der nächste Durchlauf).
Beweis: R-2238, Audit 2026-12-09 (PKI-01) an main@970875b74; Test im Gateway-Container: Material tauschen, das
servierte Zertifikat wechselt ohne Neustart.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py tests/test_compose_startup_order.py
Doku: → T6

### T4 — Timeouts der Datenebene, Hook-Token im Access-Log  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, tasks/kern-ca-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @51bbada86 2026-12-10T08:33:13+01:00
Review: approve (.ah-out/review/kern-ca-18/T4.verdict.json)
Änderung: R-2020: :443 mit `ssl_handshake_timeout`, `client_header_timeout` und `keepalive_timeout` wie die
certlosen Ebenen; `ssl_handshake_timeout` auch auf :8444/:8445. R-2146: eigenes Log-Format, das den Pfad nach
`/api/hooks/trigger/` maskiert.
Beweis: R-2020, R-2146, Audit 2026-12-09 (PKI-08, PKI-09) an main@970875b74.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: → T6

### T5 — Compose-Härtung angleichen  [x]
Komponente: server · Dateien: docker-compose.yml, apps/server/tests/test_compose_hardening.py, tasks/kern-ca-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @c981cf434 2026-12-10T08:50:37+01:00
Review: approve (.ah-out/review/kern-ca-18/T5.verdict.json)
Änderung: R-2147: `cap_drop: [ALL]` für jeden Dienst, mit `cap_add` nur, wo ein Entrypoint den Benutzer wechselt oder
Dateien übernimmt; das Gateway in ein eigenes Netz mit `server` statt `default`; `pg-backup` mit
`logging: *default-logging`. `read_only` bleibt draußen (Spec, Nicht-Ziele).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_compose_hardening.py tests/test_gateway_container.py tests/test_compose_startup_order.py
Doku: → T6

### T6 — Doku  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/developer/index.html, docs/en/developer/index.html, changelog.d/kern-ca-18.md, tasks/kern-ca-18.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @ec339df0f 2026-12-10T09:04:47+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Prüfung von `DOMAIN`/`EXTRA_SANS` und Reload des Gateways (Troubleshooting), Timeouts, Log-Maskierung und
Netze des Gateways (Architektur), Changelog-Fragment.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: die Dateien dieser Task
Task-Review: am Ende

### T7 — Stack-Test: Gateway im Netz front  [x]
Komponente: scripts · Dateien: scripts/tests/integration_stack_test.sh, tasks/kern-ca-18.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @92a516568 2026-12-10T10:08:15+01:00
Review: approve (.ah-out/review/kern-ca-18/T7.verdict.json)
Änderung: Folge von T5 (R-2147), rot in der PR-CI von #784 (`From-outside stack`, 146 passed, 2 failed): 7b und 15
suchen die Adresse des Gateways im Netz `default`, das es seit T5 nicht mehr hat. Die Adress-Hilfen nehmen das Netz als
Argument; das Gateway wird in `front` gesucht, der Platzhalter für seine alte Adresse ist ein Einmal-Container von
`server` (der einzige andere Dienst in `front`), der Scheduler bleibt in `default`.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (Testskript)

### T8 — Reload liest gleich datiertes Material neu  [x]
Komponente: server · Dateien: apps/gateway/nginx.conf, apps/server/tests/test_gateway_container.py, tasks/kern-ca-18.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e58a5030d 2026-12-10T11:35:31+01:00
Review: approve (.ah-out/review/kern-ca-18/T8.verdict.json)
Änderung: Folge von T3, rot in der Merge Queue von #784 (2 von 3 Läufen, `assert serves(sets[1])`): nginx erbt beim
Reload Zertifikat, Schlüssel und CA-Datei aus dem Objekt-Cache, solange Inode und mtime (Sekunden) gleich sind
(`ssl_object_cache_inheritable`, Voreinstellung on); der ca-issuer schreibt in place. `ssl_object_cache_inheritable
off;` im Main-Kontext; der Test füllt das Material mit gleichem Inode und gleicher mtime (schlechtester Fall), damit er
ohne Fix immer rot ist.
Beweis: R-2454; merge_group-Lauf 48516520434 (Server shard 2/4, 1 failed); Repro am Image mit `touch -r` rot, mit der
Direktive grün (Gegenprobe ohne wieder rot). Doku: https://nginx.org/en/docs/ngx_core_module.html#ssl_object_cache_inheritable
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py
Doku: keine (Verhalten wie in T6 dokumentiert: neues Material wird ohne Neustart geladen)

## Entscheidungen
- Kein Verbindungsdeckel je Adresse auf :443: Agenten hinter einem NAT teilen sich eine Adresse; die kurzen Timeouts
  begrenzen stehende Verbindungen.
- R-2017: Unterstriche bleiben in Namen erlaubt (interne Namen tragen sie, Clients akzeptieren sie), ebenso ein
  Wildcard-Label vorn; ein ungültiger `DOMAIN` wirft wie die frps-Prüfung (R-1112) im Start, ohne eigenen Exit-Pfad.
- R-2014 fährt nicht mit (überlappt `feature/ops-21`), Zug `tasks/kern-ca-19.md`.
- T1: Hostnamen nach UTS 46 nontransitional (Paket `idna`, jetzt direkt in `requirements.in`; `requirements.txt` zieht T2 mit `pip-compile` nach, die Version ist schon gepinnt), nicht der stdlib-Codec (IDNA 2003, ß→ss). Ein abschließender Punkt fällt weg.
- T4: `ssl_handshake_timeout` gibt es im http-Modul nicht (nur stream/mail, `nginx -t` 1.30.6: „not allowed here“); dort begrenzt `client_header_timeout` den Handshake, belegt durch den Container-Test auf :443. Das Error-Log zitiert Anfragezeile und Upstream-URI ungefiltert und hat kein Format: die Location mit dem Token im Pfad loggt dort nur `crit`, ein Upstream-Fehler bleibt als 502 im maskierten Access-Log sichtbar.
- T3: `CERT_CHECK_INTERVAL` (Prüfintervall des Gateways, Standard 60 s) dokumentiert T6.
- T7: Den Stack-Test selbst fährt kein Verify; Beleg ist ein lokaler Lauf von `scripts/tests/integration_stack_test.sh` (Summary im Commit-Body) und der Job `From-outside stack` der PR-CI.
