# kern-web-8: Auslieferung der Oberfläche, Audit-Zeitraum, Ersteinrichtung, Versionsanzeige

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2092, R-2219). Beide Zeilen hat Kevin am 2026-12-09
angenommen.

## Problem je Zeile

- **R-2092:** Der Server liefert `index.html` (SPA-Fallback `spa_fallback`, `apps/server/app/main.py`) und die
  Assets (`/assets`, `StaticFiles`) ohne `Cache-Control`. Nach einem Update kann der Browser die alte
  `index.html` aus dem Cache nehmen, die auf Bundles verweist, die es nicht mehr gibt. Das Gateway
  (`apps/gateway/nginx.conf`, `gzip_types`) komprimiert `application/javascript`, nicht aber
  `text/javascript`. Neuere nginx-Versionen liefern `.js` als `text/javascript` aus, dann geht das JS-Bundle
  unkomprimiert (nicht verifiziert, welcher MIME-Typ im Image gilt; beide Typen aufzunehmen ist harmlos).
- **R-2219:**
  - Die Audit-Seite (`apps/web/src/pages/Audit.svelte`) zeigt nur die neuesten 200 Einträge. Sie hat weder
    Blättern noch Zeitraum. Der Server blättert schon (`limit`/`offset`), kennt aber keinen Zeitraum.
  - Für den ersten Admin gibt es nur den Weg über `curl` an `POST /api/auth/bootstrap` (Installations-Doku).
    Die Oberfläche hat kein Formular dafür.
  - Die Oberfläche zeigt keine Version. `apps/web/package.json` steht auf 0.38.0 und wird beim Release nicht
    mitgezogen.

## Ziel

- **R-2092:**
  - `index.html` und der SPA-Fallback bekommen `Cache-Control: no-cache`.
  - Dateien unter `/assets` (Vite-Namen mit Inhalts-Hash) bekommen `Cache-Control: public, max-age=31536000,
    immutable`.
  - Übrige statische Dateien (Fonts, Favicon) bleiben ohne Header.
  - `gzip_types` nimmt zusätzlich `text/javascript` auf.
- **R-2219:**
  - `GET /api/audit` nimmt `since` und `until` (ISO-8601). Gefiltert wird auf `timestamp >= since` und
    `timestamp < until`, ein Wert ohne Zone gilt als UTC.
  - Die Audit-Seite hat Felder „von“ und „bis“ (Datum) sowie Zurück und Weiter (`offset`). „Weiter“ gibt es,
    solange eine volle Seite kam.
  - `GET /api/auth/me` liefert zusätzlich `version` (`APP_VERSION` des Servers). Die Sidebar zeigt sie.
  - Die Anmeldeseite hat einen Link „Ersteinrichtung“. Er öffnet ein Formular mit Setup-Token, Benutzername,
    Passwort und Wiederholung, das `POST /api/auth/bootstrap` ruft und danach angemeldet ist. Eine 409 sagt
    „bereits eingerichtet“.

Nicht-Ziele:
- kein Statusendpunkt „Einrichtung nötig?“ ohne Anmeldung (er verriete den Zustand des Servers);
- keine Version ohne Anmeldung (nginx hat `server_tokens off`);
- kein Bump von `apps/web/package.json` (Release-Pfad, `scripts/release/check-versions.sh`).

## Betroffene Komponenten & Dateien

| Komponente | Dateien |
|---|---|
| server | `apps/server/app/main.py`; `apps/server/app/modules/audit/router.py`; `apps/server/app/modules/users/auth_router.py`, `schemas.py` (`UserMe.version`); Tests; OpenAPI-Snapshot |
| gateway | `apps/gateway/nginx.conf` (Test am Text im Server-Testordner, wie `test_identity_header_contract.py`) |
| web | `apps/web/src/lib/api/{types,audit,auth}.ts`; `pages/Audit.svelte`, `pages/Login.svelte`; `lib/components/layout/Sidebar.svelte`; i18n; Tests |

## Datenmodell / API / Migrationen

Keine Migration. Additive API:
- Query-Parameter `since` und `until` an `GET /api/audit`;
- Feld `version` in `UserMe`.

Der Desktop liest `/api/auth/me` nicht über die Web-Typen. Ob `sync-from-web.sh --check` betroffen ist, wird
in T3 geprüft.

## Trade-offs & Alternativen

- **Ersteinrichtung ohne Status:** Das Formular steht immer hinter einem Link, der Server antwortet nach der
  Einrichtung mit 409. Ein öffentlicher Statusendpunkt wäre bequemer, sagt aber jedem, ob der Server noch
  übernommen werden kann. Empfehlung: ohne Status.
- **Version an `/me`:** Ein eigener Endpunkt wäre eine Route mehr. `/me` lädt die Oberfläche ohnehin nach der
  Anmeldung.
- **Blättern ohne Gesamtzahl:** Der Server setzt die Header des Blätterns schon (`paginate`). Die Seite braucht
  aber nur „volle Seite → weiter“, das bleibt robust gegen neue Einträge während des Blätterns.

## Risiken & Rollback

- **Bootstrap-Formular:** Es nutzt nur den bestehenden Endpunkt (Ratelimit, Sperre, Token-Hash). Die
  Oberfläche speichert den Token nicht. Rollback: Revert der Web-Task.
- **`immutable` auf `/assets`:** Vite-Namen tragen einen Hash, eine geänderte Datei bekommt also einen neuen
  Namen. Rollback: Revert von T1.

## Doku-Impact

- `docs/admin/installation.html` (DE+EN): Ersteinrichtung über das Formular, `curl` bleibt als Alternative.
- `docs/developer/api-reference.html` (DE+EN): `since`/`until` und `version`.
- Changelog-Fragment.

## Heavy

`linux-full`: Server-API und Gateway. Der Sammellauf deckt Web-E2E und Stack.

## Offene Fragen

Keine. Die Entscheidungen oben liegen im angenommenen Umfang der Zeilen und stehen im Ledger unter
`## Entscheidungen`.
