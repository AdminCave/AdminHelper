<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-15 — Server/FRP: Widerruf, Geheimnisse und Installer-Quelle

Roadmap: R-1952, R-1999, R-2000, R-1953, R-2001 (Härtung aus dem Projekt-Audit 2026-12-09; Einzelheiten privat).
Zeilenangaben `origin/main@93b046834`.

## Problem / Motivation
- **R-1952:** `POST /api/enrollment/self/revoke` (`apps/server/app/modules/enrollment/router.py:142`) weist das Gerät
  nur über sein Client-Zertifikat aus. Die Route prüft nicht, woher die Anfrage kommt.
- **R-1999:** Ein Provision-Token (`provisioning/router.py:100-140`, 24 h) lässt sich nicht widerrufen. Es gibt keine
  Lösch-Route, und ein neues Token lässt die alten gültig.
- **R-2000:** `FrpServerConfig.auth_token`, `dashboard_password` und `FrpTunnel.secret_key`
  (`frp/models.py:25,30,102`) liegen im Klartext in der Datenbank, obwohl `core/secretbox.py` dafür bereitsteht.
- **R-1953:** Wenn ein Benutzer gelöscht wird, eine Zuordnung oder die Admin-Rolle verliert oder ein Gerät widerrufen
  wird, sperrt das die API, aber nicht die STCP-Tunnel. Deren `secret_key` wird nur von Hand rotiert
  (`tunnel_router.py:360`). `docs/admin/frp-tunnel.html` nennt das als Restrisiko.
- **R-2001:** Der Installationskatalog (`provisioning/catalog.py:24,145,189`) zeigt `agent-install.sh` von `main`.
  Das gilt für jede Server-Version, nicht nur für die des laufenden Releases.

## Ziel & Nicht-Ziele
Ziel (Kevin 2026-12-10, Entscheidungen im Ledger):
- Der Selbst-Widerruf nimmt nur Anfragen an, die nicht von einer fremden Web-Seite ausgelöst wurden. Der Desktop
  sendet weder `Sec-Fetch-Site` noch `Origin` und bleibt unberührt.
- Provision-Tokens:
  - Ein Admin kann ein offenes Token löschen: `DELETE /api/servers/{server_id}/provision/tokens/{token_id}`, auditiert,
    mit einem Knopf im Provisionierungs-Tab des Desktops.
  - Ein neu geprägtes Token entwertet die offenen desselben Servers.
- Die drei FRP-Geheimnisse liegen versiegelt in der DB (secretbox, Zweck = Spalte). Eine Alembic-Migration
  versiegelt die Altzeilen und öffnet sie beim Downgrade wieder.
- Bei jedem Zugriffsverlust (Benutzer gelöscht, Zuordnung entzogen, Admin-Rolle entzogen, Gerät widerrufen durch Admin
  oder selbst) würfelt der Server die `secret_key`s der STCP-Tunnel neu, die der Benutzer bis dahin sah. Danach
  synchronisiert er die Policy.
- Der Katalog bindet die Installer-URL an den Release-Tag der laufenden Server-Version (`APP_VERSION` aus dem
  Image, `Dockerfile:16-17`). Ein Build ohne Release-Version (`dev`, Branch-Builds) zeigt weiter `main`.

Nicht-Ziele:
- Ein Visitor-Schlüssel je Benutzer (Stufe 2 von R-1953). Das wird eine eigene, zurückgestellte Zeile.
- Ein Rotieren von `auth.token` bei Zugriffsverlust.
- Die Doku-Einzeiler für `install.sh` und `agent-install.sh` bleiben bei `main`, wie in `.claude/rules/release.md`.
- Keine Änderung an `scripts/install.sh`, `update.sh` oder `agent-install.sh`.

## Betroffene Komponenten & Dateien
- Server: `modules/enrollment/router.py`, `modules/provisioning/{router,catalog}.py`, `modules/frp/models.py`,
  ein Helfer für die Rotation in `modules/frp/`, `modules/users/router.py`, `core/secretbox.py`
  (Spaltentyp), eine neue Alembic-Revision, `tests/openapi.snapshot.json` und die Tests.
- Desktop-UI: `lib/api/provisioning.ts`, `components/infra/tabs/ProvisioningTab.svelte`.
- Doku DE+EN: `docs/admin/frp-tunnel.html`, `docs/admin/agent-deployment.html`, `docs/developer/server.html`.
  Dazu `changelog.d/kern-frp-15.md`.

## Datenmodell / API / Migrationen
- Neue Route `DELETE /api/servers/{server_id}/provision/tokens/{token_id}`: 204, Admin plus Scope-Guard wie die
  Nachbarn, 404 bei fremdem Server. Neuer Audit-Typ `provision.token.revoked`.
- `POST …/provision/token` entwertet offene Tokens desselben Servers. Sie gelten danach als verbraucht oder abgelaufen
  und tauchen nicht mehr in der Liste auf; es kommt keine neue Spalte dazu.
- Migration R-2000: die drei Spalten werden versiegelt gespeichert. Den Typ wählt die Task: ein `TypeDecorator`, der
  in der Spalte Text (base64 von nonce‖ciphertext) ablegt, damit die Leser unverändert bleiben. Upgrade versiegelt,
  Downgrade öffnet. Öffnet ein Wert nicht (anderer `SECRET_KEY`), meldet der Server das laut und gibt ihn nicht als
  leeren Wert weiter.
- Kein Vertrags-Drift zu Web und Agent. Der Desktop bekommt eine neue Funktion `revokeToken` im API-Client.

## Externe Integrationen
Keine neuen. FRP: STCP prüft den `secretKey` zwischen Visitor und Proxy
(https://gofrp.org/en/docs/features/stcp-sudp/stcp/). Eine Rotation wirkt auf neue Verbindungen, sobald frpc des
Agents und die Visitors die neue Konfiguration haben.

## Trade-offs & Alternativen
- R-1952: Die Prüfung könnte auch im Gateway sitzen. Empfehlung: in der Route, denn sie ist die einzige
  zustandsändernde Route ohne JWT, und der Test bleibt im Server.
- R-1953: Statt der Rotation käme eine Mitteilung mit einem Knopf „Rotieren“ in Frage. Kevin hat sich für die
  automatische Rotation entschieden. Folge: Andere Benutzer derselben Tunnel verbinden sich erst wieder, wenn Agent
  und Desktop synchronisiert haben (bis etwa 5 min).
- R-2001: Die Alternative wäre die Auslieferung über den eigenen Repo-Port; das berührt Kevins Skripte. Die gewählte
  Tag-URL hat die Folge, dass ein Hotfix am Installer alte Server nicht erreicht.

## Risiken & Rollback
- Die Migration R-2000 ist Kevins Bereich (Entscheidung im Ledger). Downgrade getestet. Ein verlorener `SECRET_KEY`
  macht die Werte unlesbar; dann Tunnel neu anlegen. Abnahme an einer Kopie von Kevins Daten vor der Beta.
- Die Rotation R-1953 kann Verbindungen kurz unterbrechen (siehe oben). Rollback: Task-Commit revertieren.
- Jede Task lässt sich einzeln revertieren. Die Migration hat ein Downgrade.

## Doku-Impact
- `frp-tunnel.html`: das Restrisiko neu fassen, also Rotation bei Zugriffsverlust und Verschlüsselung der Geheimnisse.
- `agent-deployment.html`: die Installer-URL des Katalogs und das Löschen von Provision-Tokens.
- `server.html`: die neue Route.

## Offene Fragen
Keine. Kevins Antworten vom 2026-12-10 stehen im Ledger unter `## Entscheidungen`.
