# kern-gateway-4: Gateway-Basis, Logs der Datenebene, Adresswechsel der Dienste

Roadmap: R-2515, R-2455, R-2457, R-2454, R-1829, R-2451.

## Problem / Motivation
- **R-2515:** Das Gateway-Image steht auf nginx 1.30.6; 1.30.9 ist die aktuelle stabile Version.
- **R-2455, R-2457:** Auf :443 folgen Fehler-Log und Access-Log nicht durchgehend derselben Darstellung der
  Anfragezeile, und die Warnung des Servers zum Query-Fallback beschreibt einen alten Stand.
- **R-1829:** Startet ein Dienst neu und bekommt dabei eine andere Adresse, fragt nginx den Namen erst nach bis zu
  30 Sekunden neu ab (`resolver … valid=30s`) und antwortet so lange 502. Der Stack-Test der CA-Rotation ist daran
  zweimal rot geworden.
- **R-2454:** Der TLS-Reload kurz nach dem Start griff nicht. Auf `main` behoben (6cb272b4e, Dauerlauf 50/50 grün); die
  Zeile schließt mit diesem Zug, ohne eigene Task.
- **R-2451:** Vier Nits aus der Prüfung von kern-ca-18.

## Ziel & Nicht-Ziele
Ziel: aktuelle Basis, einheitliche Logs auf :443, nach einem Dienst-Neustart höchstens einige Sekunden 502.
Nicht-Ziele: den Query-Fallback entfernen (Kevin 2026-12-25: bleibt); die Ebenen :8444 und :8445.

## Betroffene Komponenten & Dateien
`apps/gateway/` (Dockerfile, `nginx.conf`, `docker-entrypoint.sh`), `docker-compose.yml` (postgres),
`apps/server/app/core/auth.py` (nur Text), Tests des Gateway-Containers und der Compose-Härtung,
`scripts/tests/integration_stack_test.sh`.

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
nginx: `resolver` (https://nginx.org/en/docs/http/ngx_http_core_module.html#resolver), `error_log`
(https://nginx.org/en/docs/ngx_core_module.html#error_log), `client_header_timeout`.

## Trade-offs & Alternativen
- **Fehler-Log der App-Pfade nur ab `crit` (gewählt, Kevin 2026-12-25):** nginx kennt für das Fehler-Log kein eigenes
  Format. Upstream-Fehler stehen dort dann nicht mehr; sie bleiben als 502 im Access-Log und im Log des Servers.
- **`valid=5s` statt fester Adressen (gewählt):** eine DNS-Frage je Name alle fünf Sekunden an den Docker-Resolver auf
  demselben Host. Verworfen: feste IPs im Compose-Netz (kollidieren mit fremden Netzen), Reload von außen.

## Risiken & Rollback
Neues Basis-Image: `Heavy: linux-full` und der Stack-Job der PR-CI. Je Task ein Commit, einzeln zurücknehmbar.

## Doku-Impact
`docs/admin/benutzer.html`, `docs/admin/troubleshooting.html` (DE+EN), CHANGELOG.

## Offene Fragen
Keine.
