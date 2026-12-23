# Server: interne Routen, Import-IDs, Feldgrenzen, Leerlauf — Task-Ledger
Status: erledigt · Branch: feature/kern-server-21 · Review: pro Task
Spec: docs/features/kern-server-21.md (Roadmap R-1949, R-1989, R-1991, R-2119)
Heavy: linux-full — Server-API (IP-Filter, Import, Request-Schemas); Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Interne Routen direkt vom Compose-Netz trotz ALLOWED_IPS (R-1949)  [x]
Komponente: server · Dateien: apps/server/app/core/middleware.py, apps/server/tests/test_ip_filter_app.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ip_filter_app.py tests/test_ip_filter.py) @a5dd02f56 2026-12-23T08:37:31+01:00
Review: approve (.ah-out/review/kern-server-21/T1.verdict.json)
Änderung: `IPFilterMiddleware.dispatch` lässt `/api/internal/*` durch, wenn der direkte Peer kein vertrauter Proxy ist und die Anfrage keinen `X-Forwarded-For`/`X-Real-IP` trägt; die Route verlangt weiter `X-Internal-Key`. Test: mit `ALLOWED_IPS` ohne Peer-Adresse geht `/api/internal/servers` mit Schlüssel durch, ohne Schlüssel 401/403 der Route; über einen vertrauten Proxy oder mit Weiterleitungs-Header bleibt 403; andere Pfade bleiben 403.
Beweis: Audit 2026-12-09 SRV-01, main@970875b74 core/middleware.py:268 (Filter ohne Ausnahme)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ip_filter_app.py tests/test_ip_filter.py
Doku: → T5

### T2 — replace-Import behält IDs (R-1989)  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/router.py, apps/server/tests/test_connections_import.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_connections_import.py) @3b32cbf50 2026-12-23T08:40:18+01:00
Review: approve (.ah-out/review/kern-server-21/T2.verdict.json)
Änderung: Bei `replace` behält jeder Eintrag eine gültige UUID aus `id`; vorhandene Zeilen mit dieser ID werden per `update_from_dict` aktualisiert, nur nicht mehr enthaltene gelöscht; doppelte IDs im Import ergeben 422 vor jeder Änderung; ohne gültige ID eine neue UUID. `merge` bleibt bei neuen IDs. Test: Export → Re-Import `replace` behält IDs, Sitzungsverlauf und Tunnel-Verknüpfung; doppelte ID 422 ohne Änderung; ungültige ID neue UUID; fehlende Verbindung gelöscht.
Beweis: Audit 2026-12-09 SRV-06, main@970875b74 connections/router.py:538 (neue UUID je Eintrag)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_import.py
Doku: → T5

### T3 — Grenzen und Formprüfung der Verbindungsfelder (R-1991)  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/schemas.py, apps/server/app/modules/connections/router.py, apps/server/tests/test_connections_limits.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_connections_limits.py tests/test_connections_import.py tests/test_connections_storage.py tests/test_openapi_snapshot.py) @fc5f021f2 2026-12-23T08:48:42+01:00
Review: approve (.ah-out/review/kern-server-21/T3.verdict.json)
Änderung: `ConnectionCreate` und `ImportRequest` bekommen die Grenzen aus der Spec (host/username/domain/url/notes/tags, Importliste); `ConnectionUpdate` prüft dieselben Grenzen im Router nur für Felder, deren Wert sich gegenüber der gespeicherten Zeile ändert. Neue Testdatei mit SPDX-Header: je Feld 422 über der Grenze bzw. bei falscher Form, Importliste zu lang, Altzeile über der Grenze bleibt per PUT unverändert speicherbar; Snapshot neu.
Beweis: Audit 2026-12-09 SRV-08, main@970875b74 connections/schemas.py:147 (Felder ohne Grenze)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_limits.py tests/test_connections_import.py tests/test_connections_storage.py tests/test_openapi_snapshot.py
Doku: → T5

### T4 — Grenzen für Server, API-Keys, Playbooks, Benutzer (R-1991)  [x]
Komponente: server · Dateien: apps/server/app/modules/servers/schemas.py, apps/server/app/modules/servers/router.py, apps/server/app/modules/api_keys/schemas.py, apps/server/app/modules/ansible/schemas.py, apps/server/app/modules/users/schemas.py, apps/server/tests/test_schema_limits.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_schema_limits.py tests/test_server_name_and_address.py tests/test_api_keys.py tests/test_ansible.py tests/test_users.py tests/test_openapi_snapshot.py) @9cfda99d4 2026-12-23T08:53:33+01:00
Review: approve (.ah-out/review/kern-server-21/T4.verdict.json)
Änderung: Grenzen aus der Spec für `ServerCreate/Update.notes`, `ApiKeyCreate.name`, `PlaybookCreate/Update`, `UserCreate/Update.server_ids`; `ServerUpdate.notes` nur bei geändertem Wert. Neue Testdatei mit SPDX-Header: je Feld 422 über der Grenze, unveränderte Alt-Notiz bleibt speicherbar; Snapshot neu. Die oasdiff-Ausnahmen zieht T6 nach.
Abhängt von: T3
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_schema_limits.py tests/test_server_name_and_address.py tests/test_api_keys.py tests/test_ansible.py tests/test_users.py tests/test_openapi_snapshot.py
Doku: → T5

### T5 — Doku: interne Routen, Import, Feldgrenzen, Leerlauf (R-1949, R-1989, R-1991, R-2119)  [x]
Komponente: scripts · Dateien: docs/admin/benutzer.html, docs/en/admin/users.html, docs/admin/installation.html, docs/en/admin/installation.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-server-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a21fffd60 2026-12-23T09:04:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: ALLOWED_IPS-Abschnitt nennt die Ausnahme der internen Routen; Import-Abschnitt das Behalten der IDs bei `replace`; API-Referenz die Feldgrenzen; Leerlauf-Absatz und `WEB_IDLE_TIMEOUT_MINUTES` sagen, dass die Grenze eine Funktion des Panels ist und ein Access-Token serverseitig bis zu seinem Ablauf gilt (R-2119). Changelog-Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T6 — oasdiff-Ausnahmen für die neuen Grenzen (R-1991)  [x]
Komponente: scripts · Dateien: scripts/dev/oasdiff-err-ignore.txt, scripts/tests/openapi_breaking_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- openapi_breaking_test) @e8e2d9f3d 2026-12-23T08:59:15+01:00
Review: approve (.ah-out/review/kern-server-21/T6.verdict.json)
Änderung: Die ERR-Meldungen, die oasdiff für die Grenzen aus T3 und T4 gibt (`maxLength`/`maxItems` gesetzt), kommen mit Kevins Freigabe 2026-12-23 als Zeilen in `scripts/dev/oasdiff-err-ignore.txt` und Byte-genau in die Kopie in `scripts/tests/openapi_breaking_test.sh` (Zählwort, Datumsliste).
Abhängt von: T3, T4
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: keine (Gate-Konfiguration; die Grenzen dokumentiert T5)

### T7 — Doku: Steuerzeichen nur in vier Feldern, übrige Feldgrenzen (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @69929759a 2026-12-23T09:13:29+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Absatz „Feldgrenzen“ nennt Steuerzeichen nur für `host`, `username`, `domain` und `url` (Notizen dürfen mehrzeilig sein) und zählt die übrigen Grenzen aus T4 auf (Server-Notizen, API-Key-Name, Playbook, `server_ids`).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- Session 2026-12-23: Die oasdiff-Ausnahmen bekommen eine eigene scripts-Task T6, weil `verify.sh` Testargumente nur für eine Komponente nimmt (wie kern-frp-17); T3 und T4 bleiben server.
- Kevin 2026-12-23: Empfehlungen aus kern-server-20 angenommen (R-1949 Ausnahme für direkte Peers, R-1989 IDs behalten, R-1991 Grenzen als API-Vertrag, R-2119 zuerst Doku).
