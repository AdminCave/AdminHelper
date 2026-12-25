<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-server-19 — Server: Access-Logs, Client-Adresse hinter Proxys, keyPath

Roadmap R-1990, R-1992, R-2434.

## Problem
- **R-1990:** Ein API-Key, der als Query-Parameter `?api_key=` kommt (dokumentierter Fallback für Sync-URLs), steht
  im Klartext in den Access-Logs von uvicorn und vom Gateway. Der Server warnt heute nur und bittet ums Rotieren
  (`apps/server/app/core/auth.py:231`).
- **R-1992:** `_ip_from_proxy_headers` (`apps/server/app/core/middleware.py:216`) nimmt den linken Eintrag von
  `X-Forwarded-For`. Hinter dem mitgelieferten Gateway gibt es nur einen Eintrag; hinter einer Kette vertrauter
  Proxys ist der linke Eintrag nicht der, den der letzte vertraute Proxy festgestellt hat.
- **R-2434:** `keyPath` einer Verbindung wird vom Desktop zum Pfad einer Schlüsseldatei. Ein API-Key darf ihn heute
  frei setzen und ändern, anders als die geschützten Optionen und `trustCert`; im Schema ist er unbegrenzt.

## Ziel & Nicht-Ziele
- Ziel: Kein Access-Log des Servers oder des Gateways enthält den Wert eines `api_key`-Parameters.
- Ziel: Die Client-Adresse kommt aus `X-Forwarded-For` von rechts: der erste Eintrag, der nicht selbst ein
  vertrauter Proxy ist. Hinter dem mitgelieferten Gateway (ein Eintrag) ändert sich nichts.
- Ziel: Nur ein Benutzer-Login setzt oder ändert `keyPath`; ein API-Key darf ihn unverändert zurückschicken oder
  leeren. `keyPath` höchstens 4096 Zeichen, ohne Steuerzeichen.
- Nicht-Ziel: Logs anderer Proxys vor dem Gateway (dafür bleibt der Header der empfohlene Weg).
- Nicht-Ziel ohne Kevins Wort: den Fallback `?api_key=` abschaffen (API-Vertrag, T3 `[?]`).

## Betroffene Komponenten & Dateien
- `apps/pycommon/ah_common/logging_config.py` (Filter am Logger `uvicorn.access`; gilt für alle drei Python-Dienste)
- `apps/gateway/nginx.conf` (Map `$request_masked`)
- `apps/server/app/core/middleware.py` (`_ip_from_proxy_headers`, `resolve_client_ip`)
- `apps/server/app/modules/connections/router.py`, `schemas.py` (`_require_login_to_trust`-Muster, Validator)
- Tests: `test_logging_config.py`, `test_gateway_container.py`, `test_ip_filter.py`, `test_connections_options_authz.py`

## Datenmodell / API / Migrationen
- Keine Migration. `keyPath`: neue 403 für API-Keys (setzen/ändern) und 422 für überlange Werte oder Steuerzeichen;
  der Validator ist ein `AfterValidator`, das OpenAPI-Schema bleibt gleich (keine oasdiff-Ausnahme).
- Verschieben einer Verbindung (`_TARGET_FIELDS`) zählt nicht als Änderung von `keyPath`. Der Import ist nur für
  Admins und bleibt unberührt.

## Externe Integrationen
- nginx `map` mit Regex-Captures: https://nginx.org/en/docs/http/ngx_http_map_module.html
- uvicorn Access-Log: `record.args` = (Client, Methode, Pfad samt Query, HTTP-Version, Status).

## Trade-offs & Alternativen
- Maskieren: Enthält die Query einen Parameter `api_key` (auch prozentkodiert), wird die ganze Query durch `***`
  ersetzt, statt nur den Wert. Das ist einfacher und fängt mehrfache und kodierte Schreibweisen; der Rest der Query
  fehlt dann im Log dieser Anfrage. Empfehlung: ganze Query.
- XFF: von rechts lesen ist der übliche Weg (RFC 7239 §5.2 sinngemäß). Alternative „Anzahl Hops konfigurieren“ ist
  ein neuer Schalter; nicht nötig.

## Risiken & Rollback
- Setups mit mehreren Proxys, die heute den linken Eintrag sehen, sehen danach den ersten nicht vertrauten von rechts.
  Das ist die gewollte Korrektur; die Doku nennt es. Rollback: Revert des Task-Commits.
- Eine Integration, die `keyPath` per API-Key setzt, bekommt 403; Benutzer-Login bleibt möglich.

## Doku-Impact
`docs/admin/benutzer.html`/`docs/en/admin/users.html` (Fallback, Logs), `docs/admin/installation.html`/`en`
(`TRUSTED_PROXIES`: Leserichtung), `docs/developer/api-reference.html`/`en` (`keyPath` nur Login),
`changelog.d/kern-server-19.md`.

## Offene Fragen
- **T3 (Kevin):** Fällt der Fallback `?api_key=` ganz weg? Empfehlung: nein, er bleibt (Sync-URLs, Bestand) und
  wird mit diesem Zug in Server- und Gateway-Log maskiert; die Doku nennt ihn als veraltet.
