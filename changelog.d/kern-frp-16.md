### Changed

- **FRP: HTTPS-Tunnel nur mit Hostname:** Anlegen und Aendern eines HTTPS-Tunnels ohne Eintrag in `custom_domains`
  und ohne `subdomain` lehnt der Server mit `422` ab. Ein schon gespeicherter Tunnel ohne Hostnamen bleibt editierbar;
  der Server laesst ihn aus frpc-Konfiguration, Policy und ZIP-Export weg und warnt einmal im Log (Doku: FRP-Tunnel).
- **FRP: Server-Konfiguration strenger geprueft:** Ein Dashboard-Benutzer mit `:` und ein Dashboard-Port gleich dem
  vHost HTTPS Port ergeben `422`. Eine schon gespeicherte Konfiguration mit diesen Werten uebernimmt der frps-Supervisor
  nicht (`verify_failed`), und der Server nennt beim Start Feld und Regel im Log.
- **FRP: Visitor-Dateien im ZIP-Export je Benutzer:** `GET /api/frp/generate/bulk-zip` enthaelt je Admin und je
  Benutzer mit zugeordnetem Server eine `visitors/<Benutzername>.toml` mit den STCP-Tunneln, die er sehen darf. Die
  namenlose `visitor.toml` entfaellt.
- **frps: Healthcheck mit Heartbeat und Zertifikatsablauf:** Der Healthcheck meldet frps auch dann als unhealthy, wenn
  der Supervisor seit drei Abfragen keinen Heartbeat geschrieben hat. Laeuft das Zertifikat der laufenden Kopie ab,
  steht der Zustand auf `degraded` mit Grund `cert_expired`, und frps laeuft weiter (Doku: Betrieb, frps-Supervisor).

### Fixed

- **FRP: `frps.toml` wird im Minutenlauf abgeglichen:** Eine geaenderte, geloeschte oder nach einem gescheiterten
  Schreiben veraltete `frps.toml` schreibt der Server innerhalb von 60 s neu; den Minutenlauf faehrt nur noch ein
  Worker.
- **FRP: gleichzeitige Aenderungen:** Gleichzeitiges Anlegen der FRP-Konfiguration oder von Tunneln ergibt keine
  doppelte Konfiguration und keinen doppelten Hostnamen mehr; ein automatisch vergebener Visitor-Port wird bei einer
  Kollision neu vergeben.
- **FRP: Policy bei vielen Hostnamen:** Die Konfliktpruefung der Hostnamen waechst nicht mehr quadratisch mit ihrer
  Zahl, und jede Aenderung an Tunneln baut die Proxy-Liste nur einmal.
- **Provisionierung: Aktivierung und Fortschritt robuster:** Die Aktivierung ersetzt den Monitor-Key erst, wenn alle
  Datenbankschritte gelungen sind. Eine Antwort des Monitoring-Dienstes oder des frps-Dashboards, die kein erwartetes
  JSON ist, ergibt eine Fehlermeldung statt `500`, und die Fortschrittsanzeige haelt waehrend der Abfrage beim
  Monitoring-Dienst keine Datenbankverbindung.
- **frps-Image: Werkzeuge des Supervisors:** Das Image installiert `su-exec`, `openssl` und `curl` selbst, statt sich
  auf das Basis-Image zu verlassen.
