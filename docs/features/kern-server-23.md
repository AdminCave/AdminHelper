# Server: Grenzen und Logs nachgezogen (kern-server-23)

Zug aus acht Nachlesezeilen des Servers (Roadmap R-2443, R-2456, R-2467, R-2496, R-2450, R-2499, R-2512, R-2545).
Kevin hat sie am 2026-12-25 angenommen, für R-2443 mit der Entscheidung: Ratelimit je Benutzer, keine Migration.

## Problem und Ziel

| Zeile | Heute | Ziel |
|---|---|---|
| R-2443 | Die Selbstbedienung beim Enrollment (Token für sich selbst, eigenes Gerät widerrufen) hat keine Mengengrenze. | Beide Routen zählen je Benutzer und antworten über der Grenze mit `429`. Admin-Routen bleiben unberührt. |
| R-2456 | Der Speicherpfad der Hooks (`save_connections`) prüft `keyPath` nicht wie die API; die Zeichenprüfung ist in Server und Desktop verschieden. | Eine Regel: keine Steuerzeichen (C0, DEL, C1) und keine Zeichen, die die Schreibrichtung umschalten. Hooks laufen durch dieselbe Prüfung; ein unverändert zurückgeschriebener Altwert bleibt speicherbar. |
| R-2467 | Log-Zeilen der Zertifikatsbindung maskieren nicht jeden Wert gleich. | Jeder Wert aus der Anfrage steht mit `%r` im Log. |
| R-2496 | Der Webhook-Trigger reicht den Text einer Ausnahme beim Start des Skripts durch. | Der Aufrufer bekommt einen festen Text, das Log die Ausnahme. |
| R-2499 | Die Fehlerausgabe des Webhook-Workers steht mit `%s` im Log. | Mit `%r`, wie im Scheduler-Pfad. |
| R-2512 | `PUT /api/hooks/{id}` mit `enabled=false` lässt `next_run` bis zum nächsten Abgleich stehen, `POST /toggle` leert es sofort. | Beide leeren es sofort. |
| R-2450 | Das E-Mail-Muster der Benachrichtigungen lässt den Doppelpunkt zu. | Der Doppelpunkt ist ausgeschlossen. |
| R-2545 | Ein Playbook aus der Zeit vor den Längengrenzen lässt sich erst nach dem Kürzen wieder speichern. | Die Grenzen gelten beim Bearbeiten nur für geänderte Werte, wie bei Server-Notizen. |

## Nicht-Ziele

- Keine Migration, keine Änderung an gespeicherten Daten.
- Kein allgemeines Ratelimit für angemeldete Benutzer.

## Betroffene Komponenten

Server (`enrollment`, `connections`, `hooks`, `notifications`, `ansible`, `core/identity.py`), Desktop-Backend
(`validation.rs`). API-Vertrag: `429` als dokumentierte Antwort zweier Enrollment-Routen; bei `PlaybookUpdate` fallen die
Längengrenzen aus dem veröffentlichten Schema, der Server prüft sie in der Route und antwortet unverändert mit `422`.

## Trade-offs

- **Fenster und Menge (R-2443):** Der Zähler nutzt das vorhandene Backend (`app/core/rate_limit.py`). Die Grenze liegt
  weit über dem, was ein Benutzer mit mehreren Geräten braucht, und gilt je Route getrennt, damit ein verbrauchtes
  Token-Kontingent den Widerruf eines verlorenen Geräts nicht sperrt. Ein Admin widerruft jederzeit ohne Grenze.
- **Strenges Schema bei `keyPath`:** Die API lehnt einen Altwert mit solchen Zeichen auch unverändert ab. Einen Pfad mit
  Steuerzeichen öffnet der Desktop heute schon nicht; die Eingabe zu korrigieren ist der richtige Weg.

## Risiken und Rollback

Klein: jede Task ist einzeln zurücknehmbar. Ein Hook, der bisher einen unzulässigen `keyPath` schrieb, bricht jetzt mit
einer Meldung ab.

## Doku-Impact

`docs/developer/api-reference.html`, `docs/developer/server.html`, `docs/developer/desktop.html` (DE+EN), CHANGELOG-Fragment.
