# kern-frp-16: FRP-Server: Eingaben, Bulk-ZIP, Policy-Kosten, Abgleich, Aktivierung, frps-Image

Roadmap: R-1954, R-1997, R-1998, R-2002, R-2126, R-2127, R-2128, R-2129, R-2130, R-2131, R-2132, R-2133, R-2134
(Projekt-Audit 2026-12-09, von Kevin 2026-12-09 angenommen).

## Problem / Motivation
- **R-1954:** Ein HTTPS-Tunnel ohne `custom_domains` und ohne `subdomain` wird angenommen
  (`app/modules/frp/schemas.py`, `FrpTunnelCreate`/`FrpTunnelUpdate`) und als Proxy ohne Hostnamen geschrieben
  (`config_generator.py:496`). frpc verlangt für HTTP(S)-Proxies einen von beiden. Lehnt es die Datei ab, fallen alle
  Tunnel des Hosts aus. Das Verhalten von frpc wird beim Bau an der frp-Quelle nachgelesen.
- **R-1997:** Die Update-Routen schreiben ein ausdrückliches `null` durch. `local_ip: null` wird zu
  `localIP = "None"`. `tunnel_type`/`protocol: null` enden im Sammel-409 „Visitor-Port ist bereits belegt“
  (`tunnel_router.py:250`). `name`/`server_addr: null` an der Config enden im 500. `protocol` ist ein freier String.
  Gebaut in `docs/features/kern-frp-17.md`.
- **R-1998:** Ohne Server-Zuordnungen enthält das Bulk-ZIP eine gemeinsame `visitor.toml` mit dem Benutzer
  `ops-admin` (`generate_router.py:257`), den `allowUsers` der Hosts nicht kennt. Mit Zuordnungen bekommen Admins
  ohne Zuordnung keine Datei.
- **R-2002:** `FrpServerConfig.tunnels` ist `lazy="selectin"` (`models.py:38`). Jeder `get_frp_config`, auch der
  `config-hash`-Poll jedes Agents, lädt alle Tunnel.
- **R-2126:** `activate_provision` ersetzt den Monitor-Key beim Monitoring-Dienst (`provisioning/router.py:227`).
  Danach kommen noch DB-Schritte und der Commit. Scheitert ein solcher Schritt, ist der Key des laufenden Agents
  ungültig.
- **R-2127:** Scheitert das Schreiben von `frps.toml` nach dem Commit (`config_router.py:88,183`), meldet die API
  Erfolg. Einen Abgleich wie bei der Policy gibt es nicht.
- **R-2128:** `provision_progress` hält die DB-Session, während es den Monitoring-Dienst fragt (bis 3 s).
- **R-2129:** Jeder Tunnel-Schreibzugriff baut die Policy zweimal (Konfliktprüfung vorab, danach `sync_policy`).
  `_conflicts` ist quadratisch (`policy.py:200`), und jeder Worker baut die Policy alle 60 s neu.
- **R-2130:** `resp.json().get(...)` (`status_router.py:71,79`) und ungeprüfte `hostFacts`-Typen
  (`progress.py:109`) enden bei fremder Antwortform im 500.
- **R-2131:** `dashboard_user` darf `:` enthalten, was Basic-Auth bricht (`frps-supervisor.sh`, `fetch_proxies`).
  `dashboard_port` wird nicht gegen `vhost_https_port` geprüft (`schemas.py:242`).
- **R-2132:** Prüfen, dann schreiben, ohne Sperre: die Singleton-Config (`config_router.py:54`), der
  Domain-Konflikt (`tunnel_router.py:146`) und der automatisch vergebene Visitor-Port (der Verlierer bekommt 409).
- **R-2133:** Der Supervisor braucht `su-exec`, `openssl`, `curl` und `awk`. `apps/frps/Dockerfile` installiert keines
  davon selbst.
- **R-2134:** `health` liest nur `state`, nicht das Alter des Heartbeats. `cert_expired` wird nur beim Übernehmen
  einer neuen Kopie geprüft.

## Ziel & Nicht-Ziele
Ziel: Jeder Fund ist behoben und mit einem Test belegt, der vorher rot war (BUG) bzw. vorher und nachher grün ist
(REF).
Nicht-Ziele: die Aufteilung von `frps-supervisor.sh` (FRP-10); eine Allowlist für `extra_config`; eine eigene
Alpine-Basis statt `snowdreamtech/frps` (R-0458, R-1588); DB-Constraints für Singleton-Config oder Hostnamen
(bräuchten eine Migration).

## Betroffene Komponenten & Dateien
Server (`apps/server/app/modules/frp/`: `schemas.py`, `tunnel_router.py`, `config_router.py`,
`config_generator.py`, `generate_router.py`, `models.py`, `_helpers.py`, `policy.py`, `status_router.py`;
`app/modules/provisioning/`: `router.py`, `progress.py`, `helpers.py`; `app/modules/enrollment/service.py`),
frps-Image (`apps/frps/Dockerfile`, `apps/frps/frps-supervisor.sh`).

## Datenmodell / API / Migrationen
Keine Migration. Die API lehnt bisher angenommene, fehlerhafte Eingaben mit 422 ab:
- HTTPS-Tunnel ohne Hostnamen;
- `null` für nicht-nullbare Felder;
- ein `protocol` außerhalb von `ssh`/`rdp`/`web`;
- `:` in `dashboard_user`;
- `dashboard_port` gleich `vhost_https_port`.

Der OpenAPI-Snapshot ändert sich für `protocol` (Literal). Das Bulk-ZIP enthält statt `visitor.toml` je Admin und je
zugeordnetem Benutzer eine `visitors/<name>.toml`. Der Generator lässt gespeicherte HTTPS-Tunnel ohne Hostnamen aus,
was den `config-hash` betroffener Hosts einmal ändert.

## Externe Integrationen
frp 0.72.0: Validierung von HTTP(S)-Proxies (subdomain/customDomains) in der frp-Quelle
(`pkg/config/v1/validation/proxy.go`, https://github.com/fatedier/frp), beim Bau von T1 nachgelesen; bis dahin
nicht verifiziert. Basic-Auth: RFC 7617 §2 (die user-id darf keinen Doppelpunkt enthalten).

## Trade-offs & Alternativen
- **Hostname-Pflicht:** Prüfung an der Grenze plus Generator-Filter für Altzeilen, nach dem Muster der
  `without_*`-Filter. Nur der Filter allein ließe weiter kaputte Eingaben zu.
- **Sperren (R-2132):** ein `pg_advisory_xact_lock` über die FRP-Schreibpfade statt Constraints (die eine Migration
  bräuchten). Empfehlung: Advisory-Lock, weil kein Schema berührt wird. Die Server-Zeilensperre der Aktivierung
  nimmt diesen Lock nicht. Die Reihenfolge ist im Test festgehalten.
- **Minutenlauf (R-2129/R-2127):** Ein Worker je Runde über `pg_try_advisory_lock`. Die anderen überspringen die
  Runde.
- **Aktivierung (R-2126):** zuerst die DB-Schritte mit `flush`, dann der Monitoring-Aufruf, dann der Commit. Die
  Zeilensperre hält bis zum Commit. Scheitert der Monitoring-Aufruf, wird zurückgerollt wie heute.

## Risiken & Rollback
Die Konfliktlogik der Policy ist sicherheitsrelevant. Die Optimierung in R-2129 bekommt deshalb einen
Äquivalenztest gegen die alte Funktion. Die Aktivierung liegt auf dem Risikopfad (Enrollment), dort prüft `security`
die Task. Jede Task ist ein eigener Commit und lässt sich einzeln zurücknehmen.

## Doku-Impact
`docs/admin/frp-tunnel.html` (DE+EN): Hostname-Pflicht für HTTPS-Tunnel und der neue Inhalt des Bulk-ZIP.
`docs/developer/server.html` (DE+EN): `frps.toml`-Abgleich im Minutenlauf. Changelog-Fragment.

## Offene Fragen
Keine. Kevin hat die Zeilen samt beschriebener Lösung am 2026-12-09 angenommen.
