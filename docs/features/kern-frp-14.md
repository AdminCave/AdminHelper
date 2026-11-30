# kern-frp-14 — frps-policy: abgelehnte Benutzerverbindungen gedrosselt loggen

Roadmap: R-1861 (REF, Kevin 2026-11-29: angenommen)

## Problem
`apps/agent/internal/frpspolicy/handler.go` schreibt je abgelehnter Benutzerverbindung (`NewUserConn`) eine
`WARN`-Zeile `user connection refused`. Ein Visitor, dessen Tunnel nicht mehr in der Policy steht, versucht es
bis zu seinem nächsten Reconnect bei jeder Verbindung erneut. Das Log von frps wächst dadurch ohne Grenze.

## Ziel und Nicht-Ziele
- Ziel: Je Schlüssel (Benutzer, Proxy, Grund) erscheint höchstens eine `WARN`-Zeile pro Minute. Wurden
  dazwischen Ablehnungen unterdrückt, nennt die nächste Zeile ihre Zahl im Feld `suppressed`. Die Entscheidung
  über eine Verbindung bleibt dieselbe; gedrosselt wird nur das Log.
- Nicht-Ziel: `Login` und `NewProxy` werden nicht gedrosselt. Beide kommen nur einmal je Anmeldung vor.
- Nicht-Ziel: frps-seitige Rate-Limits und Metriken.

## Betroffene Komponenten und Dateien
- `apps/agent/internal/frpspolicy/handler.go`: kleiner Drossel-Typ mit Mutex, Map und Uhr als Feld (für
  Tests). Abgelaufene Einträge werden beim Schreiben entfernt, die Map ist auf 4096 Schlüssel begrenzt; ist sie
  voll, wird ohne Drossel geloggt.
- `apps/agent/internal/frpspolicy/handler_test.go`: Test für die Drosselung, das Feld `suppressed`, getrennte
  Schlüssel und die Obergrenze.
- Doku: `docs/admin/betrieb.html` und `docs/en/admin/operations.html` (Absatz zum Log), dazu `changelog.d/kern-frp-14.md`.

## Datenmodell, API, Migrationen
Keine Änderungen, auch kein Wire-Format. Die Antwort an frps bleibt unverändert.

## Trade-offs
Zur Wahl standen ein Token-Bucket je Schlüssel und ein festes Fenster mit Zähler. Das feste Fenster mit
`suppressed` ist einfacher und beim Lesen eindeutig, deshalb fällt die Wahl darauf. Eine Zusammenfassung
per Timer, ohne neue Ablehnung, braucht eine Goroutine; nach YAGNI entfällt sie. Die Zahl erscheint mit der
nächsten Ablehnung.

## Risiken und Rollback
Ein Fehler kann Ablehnungen im Log verbergen. Der Test deckt jeden Schlüssel und die Obergrenze ab. Rollback
ist ein Revert.

## Doku-Impact
Betriebsdoku DE und EN: ein Satz zu `user connection refused` mit Drosselung und `suppressed`, dazu der
Changelog.

## Offene Fragen
keine
