# kern-frp-17 — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-17 · Review: am Ende
Spec: docs/features/kern-frp-17.md (Roadmap R-1997)
Heavy: linux-full — Server-API (FRP); Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Ausdrückliches null und freies protocol an den FRP-Routen (R-1997)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/schemas.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/frp/config_router.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/openapi.snapshot.json, scripts/dev/oasdiff-err-ignore.txt, changelog.d/kern-frp-17.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frp_input_hardening.py tests/test_openapi_snapshot.py) @50368aece 2026-12-22T09:02:31+01:00
Review: am Ende (Branch-Review)
Änderung: In `FrpTunnelUpdate` und `FrpServerConfigUpdate` gibt ein ausdrückliches `null` für nicht-nullbare Felder (`tunnel_type`, `protocol`, `local_ip`, `name`, `server_addr`) 422, wie es `bind_port` schon tut. `protocol` wird `Literal["ssh", "rdp", "web"]` in Create und Update. `except IntegrityError` der Tunnel-Update-Route meldet nur eine Verletzung von `uq_frp_tunnel_visitor_port` als Port-Konflikt, andere Verletzungen bekommen 409 mit eigenem Text. Die oasdiff-ERR-Zeilen kommen datiert mit R-1997 in die Ausnahmedatei (Kevin 2026-12-22). Test: je Feld `null` → 422 und die Zeile bleibt unverändert, ein fremdes `protocol` → 422, dazu eine fremde IntegrityError.
Beweis: Audit 2026-12-09 FRP-04, main@970875b74 apps/server/app/modules/frp/tunnel_router.py:322-334,385-387
Dedup-Key: bug:server:tunnel_router.py:audit-2026-12-09-frp-04
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_openapi_snapshot.py
Doku: changelog.d/kern-frp-17.md; API-Referenz → T2

### T2 — API-Referenz zu R-1997 nachziehen (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @d209dfa48 2026-12-22T09:22:12+01:00
Review: am Ende (Branch-Review)
Änderung: Die handgepflegte API-Referenz nennt die neuen 422-Fälle (ausdrückliches `null` für `name`/`server_addr` bzw. `tunnel_type`/`protocol`/`local_ip`, `protocol` nur `ssh|rdp|web`) und die 409 „Tunnel verletzt eine Datenbank-Bedingung“, DE+EN. Fund der Abschlussprüfung (wichtig, Kriterium 6).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/api-reference.html DE+EN
Task-Review: am Ende

### T3 — Gate-Test kennt die R-1997-Ausnahmen (PR-CI #840)  [x]
Komponente: scripts · Dateien: scripts/tests/openapi_breaking_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- openapi_breaking_test) @dcfcb43eb 2026-12-22T13:55:06+01:00
Review: am Ende (Branch-Review)
Änderung: `openapi_breaking_test.sh` hält die Ausnahmeliste `scripts/dev/oasdiff-err-ignore.txt` Byte für Byte als Kopie; T1 hat die acht R-1997-Zeilen (Kevin 2026-12-22: oasdiff-Ausnahmen ja) nur in die Datei geschrieben, der Test war in der PR-CI rot (`the exception file drifted`). Die acht Zeilen kommen in die Kopie, Zählwort und Datumsliste im Kommentar ziehen nach.
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: keine (Test)

## Entscheidungen
- T1: null per Typ verboten (Feld nicht Optional, Default None nur „nicht gesendet“), wie `bind_port`; das Schema zeigt es. `config_router.py` braucht keine Änderung: die 500er entstanden am Schema-Durchlass. Der Port-Konflikt wird an `diag.constraint_name == "uq_frp_tunnel_visitor_port"` (psycopg) erkannt; die Create-Route behält ihren Sammel-409 (dort ist der Indexkonflikt die einzige erreichbare Verletzung nach den Vorab-Prüfungen).
- T1: Gegenprobe gegen den alten Code: 10 failed, 1 passed (der Port-Konflikt-Fall, wie erwartet).
