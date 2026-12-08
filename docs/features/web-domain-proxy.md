# Monitoring web_domain: Zertifikat hinter einem TLS-Proxy (web-domain-proxy)

Roadmap: R-1925 (Kevin 2026-12-02: diktiert, eigenes Nachrelease 0.48.3).

## Problem
Das Modul `web_domain` (`apps/monitoring/app/catalog/modules/web_domain.py`) prüft je TLS-vhost zweimal:
- **`certificate`** (Agent, `apps/agent/internal/probe/web_vhost_cert.go`): ein Handshake auf Loopback mit der Domain
  als SNI. Er bewertet Ablauf (14/3 Tage) und Name (`hostname_ok`).
- **`outside`** (zentral, Sensor `tls`): ein Handshake von außen. Er bewertet den Ablauf nicht (`expiry: false`, Kevin
  2026-11-18: eine Ablaufwarnung je Domain).

Steht ein TLS-Proxy (HAProxy, ein Load-Balancer) vor dem Webserver, sieht der Agent nur das Zertifikat des Backends:
- Ist es selbst signiert oder auf einen anderen Namen ausgestellt, meldet `certificate` dauerhaft kritisch
  (`hostname_ok = false`), obwohl außen alles stimmt.
- Den Ablauf des öffentlichen Zertifikats prüft niemand, weil `outside` ihn dem Agent überlässt.

## Ziel (Kevin 2026-12-02)
- Der Fingerabdruck (SHA-256 des Leaf-Zertifikats) innen (`certificate`) wird mit dem von außen (`outside`) verglichen.
- **Verschieden** heißt: Vor dem Webserver steht ein TLS-Proxy.
  - `certificate` meldet höchstens `info` und nennt den Grund.
  - `outside` bewertet den Ablauf mit den Schwellen des Agent-Checks: unter 14 Tagen Warnung, unter 3 Tagen oder
    abgelaufen kritisch.
- **Gleich oder ohne Daten einer Seite** (alter Agent, Name nicht öffentlich, Ergebnis veraltet): wie heute.

## Nicht-Ziele
- Die Hinweise self-signed, `proxy_protocol` und `set_real_ip_from` werden nicht ausgewertet. Sie stehen nur in der
  Doku als Erklärung.
- Die Katalog-Definition der Checks ändert sich nicht. Eine Änderung von `fields` oder `rules` änderte den
  `module_check_hash` und öffnete jede übernommene Instanz als „geändert“ zur Neuübernahme.

## Mitgeprüft (aus der Zeilennotiz)
- **Verlauf `pending → OK → kritisch` nach etwa 10 Minuten:**
  - Die Dämpfung (`consecutive_fails`, Standard 3) zeigt den ersten Fehlschlag einer neuen Prüfung als `ok`
    (`check_engine.effective_status`, R-0419).
  - Der Agent schickt das stündliche Ergebnis mit jedem 5-Minuten-Report erneut. Jede Neubewertung desselben
    Messwerts zählt als weiterer Fehlschlag. So werden drei Reports zu „drei Fehlschlägen“.
  - Mit diesem Fix kommt der Proxy-Fall nicht mehr dahin. Die Zählweise selbst gilt für alle Probe-Checks und wird
    eine eigene Roadmap-Zeile.
- **„Keine Kennzahlen“ in der Detailansicht:**
  - Ein Probe-Check hat nur das Ersatz-Objekt (`kind check`, `app/objects.py`), und das trägt keine Kennzahlen.
  - Das gilt für alle Probe-Checks und wird ebenfalls eine eigene Roadmap-Zeile.

## Betroffene Komponenten & Dateien
- **Agent:**
  - `apps/agent/internal/probe/web_vhost_cert.go`: zusätzlicher Wert `served_sha256` (Hex, klein).
  - Test in `web_vhost_cert_linux_test.go`.
- **Monitoring, neu `apps/monitoring/app/web_proxy.py`:**
  - die Paarung (`web_domain`, `certificate` ↔ `outside`)
  - die Frische-Grenzen
  - der Vergleich
- **Monitoring, `apps/monitoring/app/routers/agent.py`** (`_evaluate_push_check`), für einen `certificate`-Check von
  `web_domain`:
  - liest `served_sha256` aus dem rohen Probe-Ergebnis des Reports
  - liest `details.sha256` aus dem gespeicherten Zustand des `outside`-Checks derselben Instanz, nur wenn er frisch ist
  - setzt beides als `config["_fingerprints"]`
- **Monitoring, `apps/monitoring/app/checkers/probe.py`:**
  - speichert `fingerprints` in den Details
  - bewertet bei verschiedenen Abdrücken höchstens `info`
  - Meldung: „behind a TLS proxy … expiry rated by outside“
- **Monitoring, `apps/monitoring/app/check_engine.py`** (`_load_context`): für einen `outside`-Check von `web_domain`
  den frischen Abdruck innen aus den Details des `certificate`-Checks (`CheckContext.inside_sha256`).
- **Monitoring, `apps/monitoring/app/checkers/context.py`:** neues Feld `inside_sha256`.
- **Monitoring, `apps/monitoring/app/checkers/central.py`:** reicht `inside_sha256` an `_tls` weiter.
- **Monitoring, `apps/monitoring/app/central/tls.py`:**
  - `probe`/`judge` bekommen `inside_sha256`
  - ist `expiry` aus und der eigene Abdruck verschieden, gelten die festen Schwellen 14/3 Tage
  - `details.proxy = true`
- **Doku:**
  - `docs/admin/monitoring.html` + EN (Zeile `web_domain`)
  - `changelog.d/web-domain-proxy.md`

## Datenmodell / API / Migrationen
- Keine Migration und kein API-Vertrag.
- Neu sind nur Schlüssel in JSON-Details: `fingerprints` beim Probe-Check, `proxy` beim zentralen Check.
- Der Agent schickt einen Wert mehr. Ein älterer Server verwirft ihn, weil er nicht in `fields` steht.

## Trade-offs & Alternativen
- **Feld in `fields` statt roher Wert:** sauberer gespeichert, aber der geänderte Definitions-Hash fordert eine
  Neuübernahme jeder Instanz. Verworfen.
- **Allgemeiner Mechanismus im Katalog** (etwa ein `when` mit Feldvergleich): mehr Schema, Prüfung und Doku für einen
  einzigen Fall (YAGNI). Die Paarung steht deshalb fest in `web_proxy.py`.
- **Relative Schwellen von `tls` (Anteil der Laufzeit) statt 14/3 Tage:** Kevin will die Schwellen des Agent-Checks
  (Zeilennotiz).

## Risiken & Rollback
- **Erneuerung ohne Proxy:** Innen und außen sehen bis zum nächsten Lauf der anderen Seite (höchstens eine Stunde)
  verschiedene Abdrücke. Bewertet wird in dieser Zeit ein frisches Zertifikat, also ohne falschen Alarm.
- **Mehrere Backends hinter einem Balancer:** Die Abdrücke sind verschieden, das ist der gewollte Proxy-Fall.
- **Rollback:** Revert. Gespeicherte zusätzliche Detail-Schlüssel stören nicht.

## Doku-Impact
- `docs/admin/monitoring.html` DE+EN, Zeile `web_domain`: Proxy-Fall, Vergleich der Abdrücke, Schwellen von außen,
  schwache Hinweise als Erklärung.
- CHANGELOG `### Fixed`.

## Offene Fragen
Keine. Verhalten und Schwellen hat Kevin am 2026-12-02 vorgegeben.
