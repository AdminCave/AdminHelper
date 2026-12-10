# Server: Eingaben, Rücknahme, Sperre, Audit, Härtung — Task-Ledger
Status: erledigt · Branch: feature/kern-server-20 · Review: pro Task
Spec: docs/features/kern-server-20.md (Roadmap R-1986, R-1987, R-1988, R-2113, R-2114, R-2115, R-2116, R-2117)
Heavy: linux-full — Server-API (Update-Routen, Löschen, Export, Admin-Proxy); Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — null auf Pflichtfeldern ergibt 422 (R-1986)  [x]
Komponente: server · Dateien: apps/server/app/modules/ansible/schemas.py, apps/server/app/modules/connections/schemas.py, apps/server/tests/test_ansible.py, apps/server/tests/test_connections_storage.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @52563339e 2026-12-10T16:00:07+01:00
Review: approve (.ah-out/review/kern-server-20/T1.verdict.json)
Änderung: `PlaybookUpdate` und `ConnectionUpdate` lehnen ein gesendetes `null` für Felder ab, deren Spalte NOT NULL ist (mindestens `name` beim Playbook, `kind` bei der Verbindung; die übrigen Felder beim Bau gegen die Modelle prüfen). Der Typ im OpenAPI bleibt gleich. Test: je Route `null` auf ein Pflichtfeld einer vorhandenen Zeile ergibt 422, die Zeile bleibt unverändert.
Beweis: Audit 2026-12-09 SRV-02, main@970875b74 ansible/router.py:157 (null in NOT-NULL-Spalte)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ansible.py tests/test_connections_storage.py tests/test_openapi_snapshot.py
Doku: → T9

### T2 — Playbook-Update nimmt die Datei bei Commit-Fehler zurück (R-1987)  [x]
Komponente: server · Dateien: apps/server/app/modules/ansible/router.py, apps/server/tests/test_ansible.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @fb2d0a2c2 2026-12-10T16:03:40+01:00
Review: approve (.ah-out/review/kern-server-20/T2.verdict.json)
Änderung: `update_playbook` fährt erst `db.flush()`, dann die Dateioperation (schreiben, alte Datei löschen, umbenennen), dann den Commit; scheitert der Commit, stellt es Inhalt und Namen wieder her (wie die Anlage-Route aufräumt). Test: Commit per Monkeypatch scheitern lassen, Dateiname und Inhalt bleiben unverändert, für Inhaltsänderung und Umbenennung.
Beweis: Audit 2026-12-09 SRV-03, main@970875b74 ansible/router.py:175 (Datei vor dem Commit geändert)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ansible.py
Doku: keine (Fehlerpfad ohne dokumentiertes Verhalten)
Abhängt von: T1

### T3 — Letzten Admin nicht löschen, auch nebenläufig (R-1988)  [x]
Komponente: server · Dateien: apps/server/app/modules/users/router.py, apps/server/tests/test_users_last_admin.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e4d81fbee 2026-12-10T16:07:51+01:00
Review: approve (.ah-out/review/kern-server-20/T3.verdict.json)
Änderung: `delete_user` sperrt beim Löschen eines Admins die Admin-Zeilen wie die Herabstufung (`with_for_update`) und prüft nach der Sperre, dass ein weiterer Admin bleibt und der Aufrufer noch Admin ist; sonst 400. Sperrreihenfolge wie in `update_user`. Test mit zwei Sitzungen nach dem Muster der Herabstufung: gegenseitiges Löschen lässt einen Admin übrig.
Beweis: Audit 2026-12-09 SRV-04, main@970875b74 users/router.py:168 (keine Sperre)
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_users_last_admin.py tests/test_users.py
Doku: → T9

### T4 — Export der Verbindungen im Audit-Log (R-2113)  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/router.py, apps/server/tests/test_connections_import.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @c3c552f62 2026-12-10T16:09:38+01:00
Review: approve (.ah-out/review/kern-server-20/T4.verdict.json)
Änderung: `GET /api/connections/export` schreibt genau eine Audit-Zeile `connections.exported` mit der Anzahl (wie `connections.imported`). Kein Standard-Limit für Listen (Spec, Nicht-Ziel). Test: ein Export schreibt genau eine Audit-Zeile mit Akteur und Anzahl.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_import.py
Doku: → T9

### T5 — PyYAML direkt deklariert (R-2114)  [x]
Komponente: server · Dateien: apps/server/requirements.in, apps/server/requirements.txt
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @15afb577e 2026-12-10T16:10:52+01:00
Review: approve (.ah-out/review/kern-server-20/T5.verdict.json)
Änderung: `pyyaml` in `requirements.in`; `requirements.txt` mit dem Befehl aus seinem Kopf ohne Upgrade neu erzeugen (nur die `via`-Angabe ändert sich, die Pins und Hashes bleiben).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ansible.py
Doku: keine (Abhängigkeit, kein Verhalten)

### T6 — Warnung bei kurzem SECRET_KEY (R-2115)  [x]
Komponente: server · Dateien: apps/server/app/core/config.py, apps/server/tests/test_secret_key_file.py, docs/admin/installation.html, docs/en/admin/installation.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @19cbef6b1 2026-12-10T16:12:14+01:00
Review: approve (.ah-out/review/kern-server-20/T6.verdict.json)
Änderung: Ein `SECRET_KEY` aus der Umgebung unter 32 Zeichen wird weiter benutzt, aber der Server warnt beim Start (ohne den Wert zu loggen). Kein Abbruch: bestehende Installationen starten weiter (Spec). Test: kurzer Wert ergibt die Warnung, ein langer keine. Die Zeile `SECRET_KEY` der Installations-Doku DE+EN nennt die Warnung.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_secret_key_file.py
Doku: docs/admin/installation.html, docs/en/admin/installation.html

### T7 — Login-Benutzername maskiert im Log (R-2116)  [x]
Komponente: server · Dateien: apps/server/app/core/identity.py, apps/server/tests/test_log_request_path.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @af60e49ae 2026-12-10T16:13:32+01:00
Review: approve (.ah-out/review/kern-server-20/T7.verdict.json)
Änderung: Die Log-Zeile zum Client-Cert, das nicht zum Benutzer gehört, gibt den Benutzernamen mit `%r` aus. Test: ein Benutzername mit Zeilenumbruch erzeugt keine zweite Log-Zeile.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_log_request_path.py
Doku: keine (Log-Format)

### T8 — Admin-Proxy reicht mehrfache Query-Parameter weiter (R-2117)  [x]
Komponente: server · Dateien: apps/server/app/modules/monitoring_proxy/router.py, apps/server/tests/test_monitoring_proxy_errors.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @6cea19413 2026-12-10T16:14:58+01:00
Review: approve (.ah-out/review/kern-server-20/T8.verdict.json)
Änderung: Der Proxy übergibt `request.query_params.multi_items()` an httpx. Test: `?a=1&a=2` kommt am Ziel mit beiden Werten an.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_monitoring_proxy_errors.py
Doku: keine (internes Verhalten)

### T9 — Changelog  [x]
Komponente: scripts · Dateien: changelog.d/kern-server-20.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @61d5ec3e4 2026-12-10T16:17:18+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fragment (umlautfrei) für T1, T2, T3, T4 und T6.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/kern-server-20.md
Task-Review: am Ende

### T10 — Doku Audit-Eintrag beim Export (R-2113)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @110071b6e 2026-12-10T16:27:24+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: der Audit-Eintrag `connections.exported` aus T4 fehlte in Betrieb/Audit-Log und API-Referenz (DE+EN).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Seiten DE+EN
Task-Review: am Ende

## Entscheidungen
- 2026-12-10: R-1949, R-1989, R-1991, R-2112, R-2118, R-2119 fahren nicht mit, sie warten auf Kevins Entscheidung (Spec, Offene Fragen) und gehen in den Zug `kern-server-21`.
- 2026-12-10: R-2115 als Warnung statt Abbruch (Empfehlung im Audit, kein sichtbarer Bruch bestehender Installationen).
