<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-18 — PKI/Gateway: Eingaben, Zertifikats-Reload, Timeouts, Härtung

Roadmap R-2015, R-2017, R-2020, R-2146, R-2147, R-2148, R-2238. R-2014 fährt nicht mit (überlappt `feature/ops-21`
in `scripts/install.sh`), es geht in `tasks/kern-ca-19.md`.

## Problem
- **R-2015:** `Issuer._load_csr` fängt nur den Parser ab; `csr.is_signature_valid` (und `pki.check_csr_key`) werfen
  bei einem unbekannten Schlüsseltyp `ValueError` außerhalb des `try`, `/enroll` und `/renew` antworten 500.
- **R-2017:** `storage._classify_sans` macht aus allem, was keine IP ist, einen DNS-SAN. Ein Name mit Umlaut wirft in
  `x509.DNSName` beim Start (Traceback, Restart-Schleife); eine URL oder ein CIDR wird stumm ein DNS-SAN, auf den kein
  Client passt.
- **R-2020:** Die Datenebene :443 läuft mit den nginx-Vorgaben (60 s Kopfzeilen, 75 s Keepalive, 60 s Handshake);
  stehende Verbindungen belegen `worker_connections` aller Ebenen. Den TLS-Handshake begrenzt im http-Modul
  `client_header_timeout`; ein eigenes `ssl_handshake_timeout` gibt es nur im stream-Modul (berichtigt mit kern-gateway-4).
- **R-2146:** Die Pfad-Variante des Webhook-Triggers trägt das Token in der Anfragezeile, die das Access-Log des
  Gateways im Format `combined` mitschreibt.
- **R-2147:** `cap_drop: [ALL]` fehlt bei `postgres`, `db-init`, `server`, `scheduler`, `ca-issuer`, `monitoring`,
  `victoria`; das Gateway sitzt im `default`-Netz neben dem auth-losen `victoria` und `monitoring`; `pg-backup` hat
  kein `logging: *default-logging`.
- **R-2148:** `uvicorn[standard]` zieht sechs ungenutzte Pakete in den Issuer.
- **R-2238:** Compose startet das Gateway, sobald der Issuer *gestartet* ist; der Entrypoint wartet nur, bis die vier
  Dateien existieren. Beim gemeinsamen Start lädt nginx das Material des vorigen Laufs, der Issuer schreibt kurz danach
  das neue; nginx liest es erst beim nächsten eigenen Neustart.

## Ziel & Nicht-Ziele
- Ziel: jeder CSR-Fehler ist 403; `DOMAIN`/`EXTRA_SANS` werden geprüft (internationalisierte Namen als A-Label,
  ungültige `EXTRA_SANS`-Einträge mit Warnung übersprungen, ein ungültiger `DOMAIN` beendet den Start mit einer
  Meldung, die Wert und Grund nennt); :443 mit kurzen Timeouts für Handshake und Kopfzeilen; Hook-Token im Access-Log maskiert;
  einheitliche Capabilities, Gateway ohne `default`-Netz; Issuer ohne `[standard]`; das Gateway startet erst nach
  dem bereitgestellten Material und lädt neu ausgestelltes Material von selbst nach.
- Nicht-Ziele: ein Verbindungsdeckel je Adresse auf :443 (Agenten hinter einem NAT teilen eine Adresse);
  `read_only` für alle Dienste (je Dienst eigene tmpfs-Liste, eigener Zug, wenn gewünscht); die Root-Passphrase
  (R-2014).

## Betroffene Komponenten & Dateien
`apps/ca-issuer/app/issuer.py`, `app/storage.py`, `app/main.py`, `requirements.in`/`requirements.txt`;
`apps/gateway/nginx.conf`, `apps/gateway/docker-entrypoint.sh`; `docker-compose.yml`; Tests unter
`apps/ca-issuer/tests/` und `apps/server/tests/test_gateway_container.py`, `test_compose_startup_order.py`,
`test_compose_hardening.py`.

## Datenmodell / API / Migrationen
Keine Migration, kein API-Vertrag. `/enroll` und `/renew` antworten für einen CSR mit unbekanntem Schlüsseltyp 403
statt 500.

## Trade-offs & Alternativen
- R-2238: Reload im Gateway per Prüfschleife im Entrypoint (Prüfsumme der vier Dateien, bei Änderung `nginx -t` und
  `nginx -s reload`) statt eines Signals vom Issuer: der Issuer bleibt ohne Zugriff auf den Gateway-Container, ein
  halb geschriebenes Paar besteht `nginx -t` nicht und wird erst beim nächsten Durchlauf geladen. Dazu
  `depends_on: ca-issuer: service_healthy` (der Issuer wird erst nach dem Bereitstellen gesund).
- R-2017: A-Label statt Ablehnen eines internationalisierten Namens (Clients lösen ihn ohnehin als A-Label auf).

## Risiken & Rollback
Compose- und Gateway-Änderungen prüft der Stack-Job der PR-CI und der Sammellauf. Jede Task ist einzeln
zurücknehmbar.

## Doku-Impact
`docs/admin/troubleshooting.html` (+EN): Prüfung von `DOMAIN`/`EXTRA_SANS`, Reload des Gateways;
`docs/developer/`-Architekturseite zum Gateway (Timeouts, Log-Maskierung, Netze), DE+EN; `changelog.d/kern-ca-18.md`.

## Offene Fragen
Keine aus Kevins Bereich.
