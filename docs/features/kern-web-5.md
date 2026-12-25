# Web: Abmelden über alle Tabs, unbestätigte Abmeldung

Roadmap R-1978, R-2085 (Zug kern-web-5).

## Problem
- **R-1978:** Abmelden betrifft nur den Tab, in dem man sich abmeldet. Andere offene Tabs zeigen die Oberfläche weiter an und behalten ihr eigenes Access-Token im Speicher, bis es abläuft, die Sitzung endet oder der Idle-Wächter greift.
- **R-2085:** Erreicht die Abmeldung den Server nicht (kein Netz, Gateway-Fehler, Frist), räumt das Panel nur lokal auf. Das Refresh-Cookie bleibt gültig, und der nächste Seitenaufruf stellt die Sitzung wieder her. Der Nutzer erfährt davon nichts.

## Ziel und Nicht-Ziele
- Ziel: Jedes Sitzungsende in einem Tab (Knopf, Idle-Wächter, abgelaufene Sitzung, 401/403 beim Start) beendet die Oberfläche in allen Tabs desselben Browsers. Die anderen Tabs räumen dabei nur lokal auf (Stores leeren, Token aus dem Speicher). Sie senden selbst weder Logout noch Refresh.
- Ziel: Eine Abmeldung, die der Server nicht bestätigt hat, bleibt sichtbar. Ein bleibender Hinweis erscheint, und ein Merker in `localStorage` sorgt dafür, dass der nächste Start die Abmeldung nachholt und abgemeldet bleibt, statt die Sitzung über das Cookie wiederherzustellen. Ein Login löscht den Merker.
- Nicht-Ziel: Access-Tokens serverseitig an die Browser-Sitzung binden. Das ändert Token-Format und API-Verhalten und ist damit Kevins Bereich; dafür gibt es eine eigene Roadmap-Zeile.
- Nicht-Ziel: Desktop-Client (eigene Sitzungsführung).

## Betroffene Komponenten und Dateien
- `apps/web/src/lib/stores/auth.ts`: `endSession()`, `hydrate()`, `login()`, Empfang des Tab-Signals.
- `apps/web/src/lib/api/auth.ts`: `logout()` meldet, ob der Server die Abmeldung bestätigt hat.
- `apps/web/src/lib/i18n/dictionaries.ts`: Text des Hinweises (DE und EN).
- Tests: `apps/web/src/lib/stores/auth.test.ts`, `apps/web/src/lib/api/client.crosstab.test.ts` (zwei Modulinstanzen als zwei Tabs).

## Datenmodell, API, Migrationen
Keine. Es gibt keine neue Route. Im Browser kommen neu dazu: der Kanal `BroadcastChannel('adminhelper-auth')` und als Rückfall ein `storage`-Ereignis auf einem Schlüssel; dazu der Merker in `localStorage`.

## Externe Integrationen
Die Browser-APIs BroadcastChannel und das `storage`-Ereignis (MDN). Beide liefern nur an andere Kontexte desselben Origins, nicht an den Absender.

## Trade-offs
- Nur Web (gewählt) oder Web plus Server-Bindung: Die Server-Bindung deckt auch eingefrorene Tabs ab, ist aber eine API-Änderung. Sie wird als eigene Zeile Kevin vorgelegt.
- Ein spätes Signal darf eine neuere Sitzung des Empfängers nicht beenden. Das Signal trägt deshalb seinen Zeitpunkt, und der Empfänger verwirft Signale, die älter sind als sein eigener Login.

## Risiken und Rollback
Ein Empfänger, der selbst einen Logout oder Refresh schickt, könnte die Erkennung einer Refresh-Wiederverwendung auslösen; die Tests halten fest, dass er keine Anfrage sendet. Rollback: die Commits zurücknehmen; es gibt keine Daten- oder API-Änderung.

## Doku-Impact
`docs/developer/webui.html` (Zeile `auth` der Store-Tabelle) und `docs/admin/benutzer.html`, jeweils DE und EN, dazu `changelog.d/kern-web-5.md`.

## Offene Fragen
Keine für diesen Zug. Die serverseitige Bindung der Tokens wird eine eigene Roadmap-Zeile (neu).
