# kern-server-21 — Server: interne Routen, Import-IDs, Feldgrenzen, Leerlauf

Roadmap: R-1949, R-1989, R-1991, R-2119 (Projekt-Audit 2026-12-09, von Kevin 2026-12-09 angenommen; die offenen
Fragen aus kern-server-20 hat Kevin am 2026-12-23 nach Empfehlung entschieden). R-2112 (Passwortwechsel) fährt als
eigener Zug `kern-server-22`, R-2118 (Rollenmodell der DB) als Architektur-Vorhaben.

## Problem / Motivation
- **R-1949:** Ist `ALLOWED_IPS` gesetzt, prüft `IPFilterMiddleware.dispatch` (`core/middleware.py`) jede Anfrage,
  auch `/api/internal/*`. Diese Routen ruft das Monitoring im Compose-Netz direkt auf (`server:8080`), nicht über
  das Gateway. Es zählt also die Container-Adresse, die die Admin-Doku ausdrücklich nicht in die Liste schreibt:
  Hub-Events, Tag-Sync und Notify-Config enden still in 403.
- **R-1989:** `import_connections` im Modus `replace` löscht alle Verbindungen und vergibt jeder importierten eine
  neue UUID (`connections/router.py`). Nach Export und Re-Import sind Sitzungsverlauf (FK `CASCADE`) und
  Tunnel-Verknüpfungen (FK `SET NULL`) weg.
- **R-1991:** `ConnectionCreate`/`ConnectionUpdate` begrenzen `host`, `username`, `domain`, `url`, `notes`, `tags`
  und die Importliste nicht und prüfen die Form von `host`, `username` und `url` nicht
  (`connections/schemas.py`). Ebenso ohne Grenze: `ServerCreate.notes`, `ApiKeyCreate.name`,
  `PlaybookCreate.name/description/content`, `UserUpdate.server_ids`.
- **R-2119:** Die Leerlaufgrenze (`WEB_IDLE_TIMEOUT_MINUTES`) setzt nur das Web-Panel durch; ein Access-Token gilt
  serverseitig weiter bis zu seinem Ablauf. Die Doku sagt das nicht.

## Ziel & Nicht-Ziele
**Ziel (Kevins Entscheidungen 2026-12-23):**
- R-1949: `/api/internal/*` ist vom IP-Filter ausgenommen, wenn die Anfrage direkt kommt (Peer kein vertrauter
  Proxy, keine Weiterleitungs-Header). `X-Internal-Key` bleibt Pflicht; das Gateway beantwortet `/api/internal`
  weiter mit 404. Über das Gateway gilt der Filter wie bisher.
- R-1989: `replace` behält eine mitgelieferte gültige UUID. Bestehende Zeilen mit dieser ID werden aktualisiert,
  nicht gelöscht; gelöscht werden nur Verbindungen, die der Import nicht mehr enthält. Doppelte IDs im Import
  ergeben 422. `merge` vergibt weiter neue IDs (es legt Kopien an).
- R-1991: Grenzen an der API wie im Audit vorgeschlagen; eine bestehende Zeile über einer neuen Grenze bleibt
  speicherbar, solange das Feld unverändert zurückkommt.
- R-2119: Die Doku nennt die Leerlaufgrenze eine Funktion des Panels und die serverseitigen Laufzeiten.

**Nicht-Ziele:** Kürzere Browser-Token (später, eigene Zeile bei Bedarf); `extra: "allow"` bleibt; keine
Grenzen in den Clients (die 422 des Servers reicht); kein Umbau des Rollenmodells.

## Betroffene Komponenten & Dateien
Nur `server` plus Doku:
- `apps/server/app/core/middleware.py` (R-1949), Test `tests/test_middleware_ip_filter.py` o. ä. (beim Bau gegen
  den vorhandenen Test greppen)
- `apps/server/app/modules/connections/router.py`, `schemas.py` (R-1989, R-1991)
- `apps/server/app/modules/servers/schemas.py`, `router.py`, `api_keys/schemas.py`, `ansible/schemas.py`,
  `users/schemas.py` (R-1991)
- `apps/server/tests/test_openapi_snapshot.py` samt Snapshot, `scripts/dev/oasdiff-err-ignore.txt` und die Kopie in
  `scripts/tests/openapi_breaking_test.sh`, falls oasdiff die neuen Grenzen als ERR meldet
- `docs/admin/benutzer.html`, `docs/en/admin/users.html`, `docs/admin/installation.html`,
  `docs/en/admin/installation.html`, `docs/developer/api-reference.html` (+ EN)

## Datenmodell / API / Migrationen
Keine Migration. API: `POST /api/connections/import` behält bei `replace` IDs (Verhalten); die Request-Schemas
bekommen `maxLength`/`maxItems`/`pattern` (OpenAPI-Snapshot, oasdiff-Ausnahmen mit Kevins Freigabe 2026-12-23).
Web- und Desktop-Typen ändern sich nicht (Grenzen stehen nicht in den TS-Typen).

Grenzen (R-1991): `host` ≤ 253, ohne führenden `-`, ohne Leer- und Steuerzeichen; `username`, `domain` ≤ 255, ohne
Steuerzeichen, `username` ohne führenden `-`; `url` ≤ 2048, leer oder `http(s)://`; `notes` ≤ 10 000;
`tags` ≤ 50 Einträge zu je ≤ 50 Zeichen; Importliste ≤ 5 000 Einträge. `ServerCreate/Update.notes` ≤ 10 000,
`ApiKeyCreate.name` 1–100, `PlaybookCreate/Update.name` ≤ 255, `description` ≤ 2 000, `content` ≤ 1 000 000,
`UserCreate/Update.server_ids` ≤ 10 000 Einträge zu je ≤ 64 Zeichen.

## Trade-offs & Alternativen
- R-1949: Ausnahme nur für direkte Peers statt ganz für `/api/internal`: über das Gateway kommt ohnehin ein 404,
  aber ein zweiter Proxy vor dem Server soll den Filter nicht umgehen. Alternative (nur Doku) verworfen: ein
  Admin, der der Doku folgt, legt das Monitoring still lahm.
- R-1991: Grenzen im Update-Schema nur für geänderte Werte (Prüfung im Router gegen den gespeicherten Wert) statt
  harter Schema-Grenzen; sonst scheitert ein Client, der eine Altzeile unverändert zurückschickt.

## Risiken & Rollback
- R-1989: Aktualisieren statt Löschen muss die Schreibschutzregeln nicht neu prüfen (Import ist Admin-only).
  Rollback: Revert des Task-Commits.
- R-1991: Eine zu enge Grenze weist echte Daten ab; die Werte folgen dem Audit und den Grenzen des Desktops.

## Doku-Impact
`benutzer.html`/`users.html` (ALLOWED_IPS und interne Routen, Leerlauf), `installation.html` (DE+EN,
`WEB_IDLE_TIMEOUT_MINUTES`), `api-reference.html` (DE+EN, Import-Verhalten, Feldgrenzen); CHANGELOG über
`changelog.d/kern-server-21.md`.

## Offene Fragen
Keine (Kevin 2026-12-23: Empfehlungen angenommen).
