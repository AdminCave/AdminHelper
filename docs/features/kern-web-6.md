# kern-web-6: Benutzerformular, FRP-Status, Ladefehler, Toasts, Dialoge, Test-Versand, schmale Ansicht, Kontrast

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2086, R-2087, R-2088, R-2089, R-2090, R-2091,
R-2093, R-2094), nur Web-Frontend. R-2092 (Cache-Control und gzip für die Auslieferung) fährt nicht
mit: es ändert `apps/server/app/main.py`, das der offene Branch `feature/kern-frp-16` ebenfalls
ändert; es geht in `kern-web-7`.

## Problem je Zeile

- **R-2086:** `userUpdatePayload` (`apps/web/src/lib/utils/userForm.ts:32-36`) schickt beim Bearbeiten
  immer `is_admin` und `server_ids` aus dem Listen-Snapshot. Hat ein anderer Admin den Benutzer
  inzwischen geändert, überschreibt ein reiner Passwortwechsel dessen Rechte still.
- **R-2087:** Scheitert `api.status()`, bleibt `status` `null`; der Dialog zeigt dauerhaft
  „Wird geladen…“ (`apps/web/src/modals/FrpStatusModal.svelte:64`).
- **R-2088:** Users, ApiKeys, Hooks, Audit, Frp und Certificates zeigen nach einem Ladefehler nur einen
  Toast und dann „keine Daten“ oder eine leere Seite; vier haben keinen Ladezustand, keine bietet
  „Erneut versuchen“.
- **R-2089:** Jeder Toast verschwindet nach 3 s (`apps/web/src/lib/stores/notifications.ts:22`), auch
  ein Fehler; die Art ist nur am Farbpunkt erkennbar, die Region ist `aria-live="polite"`
  (`apps/web/src/lib/components/ui/Toast.svelte:13`).
- **R-2090:** `Modal.svelte` schließt bei Klick auf den Hintergrund (`:100-101`), auch wenn die Maus im
  Dialog gedrückt und außerhalb losgelassen wurde, und bei Escape (`:96`), ohne Rückfrage; ein
  angezeigtes Einmal-Geheimnis oder ein ausgefülltes Formular ist dann weg.
- **R-2091:** Der Client bricht jede Anfrage nach 15 s ab (`apps/web/src/lib/api/client.ts:27`); der
  Server darf für einen Test-Versand bis 30 s brauchen (`_SEND_DEADLINE`,
  `apps/server/app/modules/notifications/sender.py:121`). `testChannel` und `testTemplate`
  (`apps/web/src/lib/api/notify.ts:26`, `:46`) verlieren dann Ergebnis und Fehlergrund.
- **R-2093:** Unter 768 px bleibt die Seitenleiste 200 px breit
  (`apps/web/src/lib/components/layout/Sidebar.svelte:268-270`); Tabellen haben keinen eigenen
  Scroll-Container.
- **R-2094:** `--text-subtle` (`apps/web/src/styles/global.css:27`, `:138`) erreicht 3,4–3,8:1, das
  helle `--warning` (`:154`) 3,65:1; WCAG AA verlangt für Text 4,5:1.

## Ziel und Nicht-Ziele

Ziel: Jede Zeile ist behoben und mit einem Test belegt (Vitest, jsdom). Nicht-Ziele: kein neues
Seitenlayout, kein mobiles Menü über das Einklappen der Seitenleiste hinaus, keine Änderung an Server
oder API.

## Lösung je Zeile

- **R-2086:** Das Update schickt nur geänderte Felder: `is_admin` und `server_ids` nur, wenn sie vom
  Stand beim Öffnen abweichen (Vergleich ohne Reihenfolge). Ein reiner Passwortwechsel trägt keine
  Rechte mehr.
- **R-2087:** Ein Ladefehler setzt einen Fehlerzustand; der Dialog zeigt die Meldung und
  „Erneut versuchen“.
- **R-2088:** Eine kleine gemeinsame Komponente für Laden/Fehler (Meldung mit „Erneut versuchen“); die
  sechs Seiten unterscheiden Laden, Fehler und leer.
- **R-2089:** Fehler-Toasts bleiben, bis sie weggeklickt werden; jeder Toast nennt seine Art auch als
  Text für Screenreader; Fehler laufen über eine `assertive`-Region (`role="alert"`).
- **R-2090:** Der Hintergrund schließt nur, wenn Drücken und Loslassen auf ihm geschehen. Ein Dialog
  kann sich als „geschützt“ melden (ausgefülltes Formular, angezeigtes Einmal-Geheimnis): dann
  schließen Hintergrund-Klick und Escape erst nach einer Rückfrage.
- **R-2091:** `testChannel` und `testTemplate` setzen ihr Zeitlimit über dem des Servers (45 s).
- **R-2093:** Unter 768 px klappt die Seitenleiste auf Symbolbreite ein; Tabellen liegen in einem
  horizontal scrollbaren Container.
- **R-2094:** `--text-subtle` und das helle `--warning` werden so abgedunkelt bzw. aufgehellt, dass
  sie auf ihren Flächen 4,5:1 erreichen; ein Test rechnet das Kontrastverhältnis aus den Tokens nach.

## Trade-offs

- R-2086: echte Konfliktprüfung (ETag/Version) wäre ein API-Vertrag; die Differenz-Payload behebt den
  stillen Rechteverlust ohne Server-Änderung. Ändern zwei Admins dasselbe Feld, gewinnt weiter der
  letzte.
- R-2090: Rückfrage nur bei „geschützten“ Dialogen, nicht bei jedem; reine Anzeige-Dialoge schließen
  weiter sofort.

## Risiken und Rollback

Nur Frontend; jede Task ist einzeln zurücknehmbar. Die Kontraständerung verschiebt Farben sichtbar,
aber nur in Graustufen und Warnton.

## Doku-Impact

Bedienverhalten von Dialogen und Hinweisen: `docs/admin/web-ui.html` bzw. die Seite, die das Web-Panel
beschreibt, DE+EN, falls sie Toasts oder Dialoge erwähnt; Changelog-Fragment. Heavy: none.

## Offene Fragen

Keine aus Kevins Bereich: die Zeilen sind angenommen, das sichtbare Verhalten folgt aus ihrem Titel.

## Hinweis Design-Tokens

`--text-subtle` und `--warning` stammen aus dem Design-System (`apps/web/src/styles/tokens.test.ts`, Kopf),
die Desktop-UI trägt dieselben Werte (`apps/desktop/ui/src/styles/app.css:27`, `:157`, `:177`). Dieser Zug
ändert nur das Web; der Gleichlauf der Desktop-UI wird eine eigene Roadmap-Zeile.
