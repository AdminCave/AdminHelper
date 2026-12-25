# kern-frp-17 — Ausdrückliches null und freies protocol an den FRP-Routen

Roadmap: R-1997 (Projekt-Audit 2026-12-09, FRP-04; Kevin 2026-12-09 angenommen, Kevin 2026-12-22: oasdiff-Ausnahmen ja).
Aus kern-frp-16 T2 verschoben.

## Problem / Motivation
`PUT /api/frp/tunnels/{id}` und `PUT /api/frp/server-config/{id}` schreiben ein ausdrückliches `null` durch:
- `local_ip: null` landet als `localIP = "None"` in der frpc-Config.
- `tunnel_type`/`protocol: null` verletzen `NOT NULL`; der `except IntegrityError` der Update-Route meldet das als
  409 „Visitor-Port ist bereits belegt“.
- `name`/`server_addr: null` an der Server-Config enden im 500.
- `protocol` ist ein freier String, obwohl nur `ssh`, `rdp`, `web` Sinn ergeben.

## Ziel & Nicht-Ziele
Ziel: `null` für nicht-nullbare Felder ist 422 (wie schon `bind_port`), `protocol` ist `ssh|rdp|web` in Create und
Update, und nur eine Verletzung von `uq_frp_tunnel_visitor_port` heißt Port-Konflikt.
Nicht-Ziel: Bestandszeilen mit fremdem `protocol` migrieren (die Antwortmodelle bleiben `str`, Lesen bleibt möglich).

## Betroffene Komponenten & Dateien
`apps/server/app/modules/frp/schemas.py`, `tunnel_router.py`, `config_router.py`;
Tests `apps/server/tests/test_frp_input_hardening.py`, OpenAPI-Snapshot; `scripts/dev/oasdiff-err-ignore.txt`
(ERR-Ausnahmen, Kevins Ja vom 2026-12-22).

## Datenmodell / API / Migrationen
Keine Migration. API: Request-Schemas werden enger (null → 422, protocol-Enum); oasdiff meldet das als ERR, die
Zeilen kommen datiert mit R-1997 in die Ausnahmedatei. Antworten unverändert.

## Trade-offs & Alternativen
`null` per Typ verbieten (Feld nicht Optional, Default None nur als „nicht gesendet“) — das Muster von `bind_port`;
Alternative wäre ein `model_validator`, der `null` abweist: unsichtbar im Schema, verworfen.

## Risiken & Rollback
Ein Client, der heute `null` sendet, bekommt 422 statt eines stillen Fehlers; Web und Desktop senden nur geänderte
Felder (zu prüfen im Test der Web-Formulare über die PR-CI). Rollback: Revert des Commits.

## Doku-Impact
Changelog-Fragment; die API-Doku entsteht aus OpenAPI. Keine Admin-Seite beschreibt `null`.

## Offene Fragen
keine
