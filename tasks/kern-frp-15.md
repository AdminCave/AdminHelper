<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-15 — Task-Ledger
Status: erledigt · Branch: feature/kern-frp-15 · Review: pro Task
Spec: docs/features/kern-frp-15.md (Roadmap R-1952, R-1999, R-2000, R-1953, R-2001)
Heavy: linux-full — Server-API, Alembic-Migration und FRP-Policy/Tunnel-Konfiguration; der nächtliche Sammellauf fährt Stack und frps-Live-Tests
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Selbst-Widerruf prüft die Herkunft der Anfrage (R-1952)  [x]
Komponente: server · Dateien: apps/server/app/modules/enrollment/router.py, apps/server/tests/test_device_api.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @e71cc6f08 2026-12-10T03:37:29+01:00
Review: approve (.ah-out/review/kern-frp-15/T1.verdict.json)
Änderung: `revoke_own_device` (`enrollment/router.py:142`) lehnt mit 403 ab, wenn `Sec-Fetch-Site` gesetzt und nicht
`same-origin` ist, oder wenn `Origin` gesetzt ist und nicht zur eigenen Origin passt. Ohne beide Header bleibt alles
wie heute (Desktop). Der Test zeigt: abgelehnt, Linie nicht widerrufen, kein Audit; ohne Header 204.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_device_api.py
Doku: → T7

### T2 — Provision-Token löschen, neues Token löst alte ab (R-1999)  [x]
Komponente: server · Dateien: apps/server/app/modules/provisioning/router.py, apps/server/tests/test_provisioning.py, apps/server/tests/test_provision_token_audit.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @d21f827f7 2026-12-10T03:40:10+01:00
Review: approve (.ah-out/review/kern-frp-15/T2.verdict.json)
Änderung: Neue Route `DELETE /api/servers/{server_id}/provision/tokens/{token_id}` (Admin und Scope-Guard wie die
Nachbarn, 204, 404 bei fremdem Server, Audit `provision.token.revoked`). `create_provision_token`
(`provisioning/router.py:100`) entwertet die offenen Tokens desselben Servers. Tests: ein gelöschtes oder abgelöstes
Token gibt 401 bei `activate`, Nicht-Admin 403, OpenAPI-Snapshot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provisioning.py tests/test_provision_token_audit.py tests/test_openapi_snapshot.py
Doku: → T7

### T3 — Desktop: Knopf „Token widerrufen“ im Provisionierungs-Tab (R-1999)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/provisioning.ts, apps/desktop/ui/src/lib/api/provisioning.test.ts, apps/desktop/ui/src/components/infra/tabs/ProvisioningTab.svelte, apps/desktop/ui/src/components/infra/tabs/ProvisioningTab.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @86001d80c 2026-12-10T03:55:42+01:00
Review: approve (.ah-out/review/kern-frp-15/T3.verdict.json)
Änderung: `provisioningApi.revokeToken(server, serverId, tokenId)` ruft die Route aus T2. Der Tab zeigt je offenem
Token einen Knopf mit Rückfrage und lädt danach die Liste neu. Der Test prüft Methode und Pfad des Aufrufs.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T7
Abhängt von: T2

### T4 — FRP-Geheimnisse versiegelt in der Datenbank, mit Migration (R-2000)  [x]
Komponente: server · Dateien: apps/server/app/core/secretbox.py, apps/server/app/modules/frp/models.py, apps/server/tests/test_frp_secret_sealing.py, apps/server/alembic/versions/5fd798499b04_seal_frp_secrets.py, apps/server/app/modules/frp/policy.py, apps/server/app/modules/frp/generate_router.py, apps/server/app/modules/frp/_helpers.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @da19104de 2026-12-10T04:27:42+01:00
Review: approve (.ah-out/review/kern-frp-15/T4.verdict.json)
Änderung: Ein Spaltentyp (TypeDecorator) versiegelt beim Schreiben und öffnet beim Lesen; der Zweck ist die Spalte.
Er gilt für `auth_token`, `dashboard_password` und `secret_key` (`frp/models.py:25,30,102`). Eine neue
Alembic-Revision versiegelt die Altzeilen, ihr Downgrade öffnet sie. Ein Wert, der nicht öffnet, wird ein lauter
Fehler, kein leerer String. Test (neue Datei, SPDX): Spalte roh ohne Klartext, Generator-Ausgabe vor und nach der
Migration gleich, Migration hin und zurück an Altzeilen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_secret_sealing.py tests/test_frp_config.py tests/test_frp_key_generation_migration.py tests/test_frp_query_count.py tests/test_config_generator.py tests/test_frp_policy.py
Doku: → T7

### T5 — Tunnel-Schlüssel rotieren bei Zugriffsverlust (R-1953)  [x]
Komponente: server · Dateien: apps/server/app/modules/frp/_helpers.py, apps/server/app/modules/users/router.py, apps/server/app/modules/enrollment/router.py, apps/server/tests/test_frp_rotation_on_access_loss.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @c8cf05463 2026-12-10T04:46:26+01:00
Review: approve (.ah-out/review/kern-frp-15/T5.verdict.json)
Änderung: Ein Helfer würfelt die `secret_key`s der STCP-Tunnel neu, die ein Benutzer vor dem Verlust sah (Admin: alle,
sonst die seiner Server). Ihn rufen `update_user` (Zuordnung oder Admin-Rolle entzogen), `delete_user`,
`revoke_device` (`users/router.py:84,162,221`) und der Selbst-Widerruf, jeweils vor `sync_policy`. Test (neue Datei,
SPDX): je Auslöser rotieren die betroffenen Tunnel, die übrigen nicht, und ein Wechsel ohne Verlust rotiert nichts.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_rotation_on_access_loss.py tests/test_device_api.py tests/test_frp_policy.py
Doku: → T7
Abhängt von: T1, T4

### T6 — Installer-URL an die Server-Version gebunden (R-2001)  [x]
Komponente: server · Dateien: apps/server/app/modules/provisioning/catalog.py, apps/server/app/modules/provisioning/router.py, apps/server/tests/test_provisioning_catalog.py, apps/server/app/core/config.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @31f82b60f 2026-12-10T04:31:45+01:00
Review: approve (.ah-out/review/kern-frp-15/T6.verdict.json)
Änderung: Der Katalog (`catalog.py:24,145,189`) nimmt die Basis-URL aus `APP_VERSION`, das das Image setzt
(`Dockerfile:16-17`). Bei einer Release-Version (`X.Y.Z`) ist das `…/v<X.Y.Z>/scripts`, sonst bleibt es `main`. Test:
jede ausgegebene URL trägt den Tag; `dev` und leer ergeben `main`.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provisioning_catalog.py
Doku: → T7

### T7 — Doku DE+EN und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/frp-tunnel.html, docs/en/admin/frp-tunnel.html, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/developer/server.html, docs/en/developer/server.html, changelog.d/kern-frp-15.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @fe5a026c4 2026-12-10T04:48:47+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Das Restrisiko in `frp-tunnel.html` neu fassen (Rotation bei Zugriffsverlust, versiegelte Geheimnisse).
`agent-deployment.html` bekommt die Installer-URL des Katalogs und das Widerrufen von Provision-Tokens,
`server.html` die neue Route. Das CHANGELOG-Fragment wird neutral formuliert.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien dieser Task
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-10 R-1999: Löschroute plus Ablösung (neues Token entwertet die offenen desselben Servers).
- Kevin 2026-12-10 R-2000: secretbox mit Alembic-Migration; Abnahme an einer Kopie seiner Daten vor der Beta.
- Kevin 2026-12-10 R-2001: Tag-gebundene URL aus der Server-Version, Entwicklungsbuilds zeigen `main`.
- Kevin 2026-12-10 R-1953: in diesem Zug nur die Auto-Rotation; der Visitor-Schlüssel je Benutzer wird eine eigene
  Zeile, `zurückgestellt`.
- T4: die drei versiegelten Spalten laden `deferred`, die Sammel-Leser der Geheimnisse (Policy, Generate, frpc-Eingaben)
  mit `undefer`: ein Wert, der nach einem `SECRET_KEY`-Wechsel nicht mehr öffnet, legt nur das Lesen des Geheimnisses
  lahm, nicht Serverliste, Löschen oder Neusetzen (Prüfer T4, wichtig).
- T5: die Rotation wählt STCP-Tunnel mit `secret_key IS NOT NULL` in SQL, nicht per `if tunnel.secret_key` nach dem
  Laden: das müsste jeden Schlüssel öffnen, und nach einem `SECRET_KEY`-Wechsel scheiterte dann Benutzer löschen
  oder Gerät widerrufen. Ein versiegelter Leerwert `''` bliebe so erfasst; kein Schreibpfad speichert ihn (security
  T5, Nit).
