# kern-gateway-3 — Enrollment-Plane enger fassen

Roadmap: R-1831 (Kevin 2026-11-29: angenommen)

## Problem / Motivation
Die zertifikatslose Ebene `:8444` des Gateways reicht drei Pfadgruppen an den Server weiter:
`/api/servers/<id>/provision/activate`, `/api/hooks/trigger` und `/api/hooks/trigger/<token>`. Die Regeln
dafür sollen enger werden (Befund einer Sicherheitsprüfung, Details privat). Heute ist das nicht ausnutzbar.

## Ziel & Nicht-Ziele
- Ziel: `:8444` leitet einen Request nur weiter, wenn sein Pfad wörtlich einer der drei Formen entspricht;
  alles andere beantwortet das Gateway selbst mit `404`, wie heute jeden anderen Pfad.
- Nicht-Ziel: Änderungen an `:443`, `:8445`, am Server oder an den Routen selbst.

## Betroffene Komponenten & Dateien
- `apps/gateway/nginx.conf` (Server-Block `listen 8444`, die drei weiterleitenden Locations)
- `apps/server/tests/test_gateway_container.py` (Container-Test der Enrollment-Plane)

## Datenmodell / API / Migrationen
Keine. Server-IDs (`uuid4`), Provisionierungs- und Hook-Token (`token_urlsafe`) bestehen nur aus
`[A-Za-z0-9_-]`; legitime Aufrufe ändern sich nicht.

## Externe Integrationen
nginx: `$request_uri` (der unveränderte Request-URI samt Query), `if` mit `return` innerhalb einer Location
(https://nginx.org/en/docs/http/ngx_http_core_module.html#var_request_uri,
https://nginx.org/en/docs/http/ngx_http_rewrite_module.html#if).

## Trade-offs & Alternativen
- **Empfohlen:** je weiterleitender Location `if ($request_uri !~ "<wörtliche Form>") { return 404; }`. Streng,
  klein, `return` in `if` ist die unbedenkliche Form.
- Alternative: `proxy_pass http://app$uri$is_args$args`. Reicht den normalisierten Pfad weiter, aber
  ungeprüft dekodiert; verworfen.

## Risiken & Rollback
Eine Server-ID außerhalb von `[A-Za-z0-9_-]` würde nach dem Fix nicht mehr aktiviert; IDs entstehen als
`uuid4`. Rollback: Commit revertieren.

## Doku-Impact
Keine Seite: `docs/admin/betrieb.html` beschreibt schon, dass `:8444` alle übrigen Pfade mit `404` beantwortet.
Changelog-Fragment neutral.

## Offene Fragen
Keine.
