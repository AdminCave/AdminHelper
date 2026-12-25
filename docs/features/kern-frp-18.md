# kern-frp-18: FRP-Nachlese: Hostnamen-Liste, Policy-Abgleich, Healthcheck

Roadmap: R-2471, R-2476, R-2478, R-2479, R-2482 (von Kevin 2026-12-25 angenommen).

## Problem / Motivation
- **R-2471:** Die Hostnamen eines HTTPS-Tunnels stehen kommagetrennt in `custom_domains`. Der Generator übernimmt auch
  leere Einträge der Liste in `customDomains` (`config_generator.py`, `generate_frpc_toml`), während Hostnamen-Prüfung und
  Policy sie übergehen. Die drei Stellen sollen dieselbe Liste sehen.
- **R-2476:** `sync_policy` schreibt die Policy-Datei nach dem Commit, jeder Aufrufer für sich; Lesen und Schreiben
  zweier gleichzeitiger Abgleiche sind nicht geordnet. Die Datei soll dem zuletzt festgeschriebenen DB-Stand folgen.
- **R-2478, R-2479, R-2482:** Reste aus kern-frp-16: Kommentare und Docstrings, die nicht mehr stimmen, vertauschte
  R-IDs, ein Test mit knappem Zeitfenster und die Healthcheck-Grenze von frps, die die
  Dauer einer Abfragerunde nicht einrechnet.

## Ziel & Nicht-Ziele
- Leere Einträge fallen im Generator weg; das gilt auch für gespeicherte Altzeilen. Die API nimmt die Eingabe weiter an
  (kein neues 422, kein Vertragsbruch).
- `sync_policy` liest und schreibt unter einer eigenen Sperre in der Session des Aufrufers, mit frischem Stand. Die
  vorab gelesenen Eingaben (R-2129) reicht keine Route mehr durch.
- Healthcheck-Grenze: drei Abfragen plus die Fristen einer Runde (`FRPS_READ_SECONDS`, `FRPS_STOP_SECONDS`,
  `FRPS_KILL_SECONDS`).
- Nicht-Ziele: das frps-Image und seine Pins, neue Zustände im Statusvertrag.

## Betroffene Komponenten & Dateien
`apps/server/app/modules/frp/` (`config_generator.py`, `policy.py`, `tunnel_router.py`, `generate_router.py`),
`apps/server/app/core/events.py`, `apps/frps/frps-supervisor.sh`,
Tests unter `apps/server/tests/`.

## Datenmodell / API / Migrationen
Keine Migration, keine Änderung am API-Vertrag.

## Externe Integrationen
frp v0.72, `customDomains` in der frpc-Konfiguration: https://gofrp.org/en/docs/features/http-https/

## Trade-offs & Alternativen
- Leere Einträge im Schema ablehnen träfe Altzeilen nicht und bräche Clients, die sie heute senden. Empfehlung:
  Generator.
- Frisches Lesen kostet je Tunnel-Schreibzugriff wieder einen zweiten Policy-Aufbau. Seit R-2129 ist er nicht mehr
  quadratisch; Richtigkeit geht hier vor.

## Risiken & Rollback
Ein Host mit einem leeren Eintrag bekommt eine geänderte `frpc.toml`; bis der Agent sie beim nächsten Abgleich holt,
passt sein laufender Proxy nicht zur Policy. Rollback: Revert des Commits.

## Doku-Impact
`docs/admin/` (Betrieb, Healthcheck-Grenze) DE+EN, `changelog.d/kern-frp-18.md`.

## Offene Fragen
Keine.
