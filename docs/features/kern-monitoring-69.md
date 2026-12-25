# Monitoring: Nachlese Meldungen, Aufräumen, Templates (kern-monitoring-69)

Zug aus den Prüfungen von kern-monitoring-64 bis -68 und kern-notify-8 (Roadmap R-2504, R-2511, R-2556, R-2546,
R-2547, R-2503, R-2506). Kevin hat die Zeilen am 2026-12-25 angenommen.

## Problem

- **R-2504:** Die Checker `http`, `ping` und `tcp` übernehmen den Text einer Ausnahme in die Meldung des Checks. Der
  Wortlaut kommt aus Bibliotheken und ist nicht festgelegt.
- **R-2511:** Erreicht die Löschung eines Servers das Monitoring nicht, holt es das Aufräumen erst nach 24 Stunden
  nach. Der Hub versucht es nur einmal.
- **R-2556:** `apply_result` wertet ein internes Kennzeichen der Probe-Bewertung bei jedem Check-Typ aus.
- **R-2546:** `POST`/`PUT /templates` nimmt zwei Definitionen mit derselben `def_id` an. Das Zuweisen scheitert danach
  mit 409 „already assigned“, der Tag-Abgleich ohne Meldung in der Oberfläche.
- **R-2547:** `PUT /alerts/{id}` mit einem neuen `match_server_id` endet mit 500, wenn der Ziel-Server dieselbe
  Template-Regel schon hat.
- **R-2503:** Die Warteschlange der Mail-Checks (`central/limits.py`) hält je Check-ID beliebig viele Ziele, bis sie
  verfallen.
- **R-2506:** Heißt ein Einzelcontainer wie ein Compose-Projekt, überspringt die Erkennung das Projekt.

## Ziel

- Meldungen der drei Checker nennen einen festen Grund: den Text des Betriebssystems zu einem Fehlercode, den Grund
  der Zertifikatsprüfung oder den Typ der Ausnahme.
- Der Hub wiederholt das Aufräumen alle 5 Minuten, bis das Monitoring es bestätigt, höchstens 7 Tage nach der Löschung.
- Das Kennzeichen gilt nur bei Checks vom Typ `probe`.
- Doppelte `def_id` in einer Liste: 422 beim Speichern. Verschieben auf einen Server mit derselben Regel: 409.
- Je Check-ID höchstens vier Ziele in der Mail-Warteschlange; das älteste weicht.
- Compose-Projekt und gleichnamiger Einzelcontainer: das Projekt behält den Namen als Schlüssel.

## Nicht-Ziele

- Keine Änderung an `routers/agent.py`, `schemas.py` und `models.py` (Programm „Monitoring neu“ ändert sie gerade).
- Keine Migration, keine neue Route, kein neues Feld.
- Vorhandene Templates mit doppelter `def_id` werden nicht umgeschrieben; das nächste Speichern meldet sie.

## Betroffene Dateien

- `apps/monitoring/app/checkers/{http,ping,tcp}.py`, neu `checkers/reason.py`
- `apps/monitoring/app/check_engine.py`, `central/limits.py`, `discovery.py`, `routers/{templates,alerts}.py`
- `apps/server/app/modules/hooks/scheduler.py`, `scheduler_main.py`, neu `modules/servers/monitoring_cleanup.py`
- Tests je Komponente, Doku.

## Trade-offs

- Das Nachholen (R-2511) liest die Löschungen aus dem Audit-Log, statt eine eigene Tabelle anzulegen: keine Migration,
  und das Aufräumen ist idempotent. Ein Neustart des Scheduler-Prozesses wiederholt die Aufrufe der letzten 7 Tage
  einmal. Schlägt schon der Audit-Eintrag fehl, bleibt die 24-Stunden-Frist des Monitorings.
- Zwei erledigte Zeilen fahren nicht mit: R-2498 (der Hub kürzt den Text seit kern-notify-8 selbst) und R-2552
  (seit kern-monitoring-68 nutzt die Dämpfung die Spalte wie im Docstring beschrieben).

## Risiken & Rollback

Meldungstexte ändern sich im Wortlaut; Status und Benachrichtigung bleiben. Jede Task ist einzeln zurücknehmbar.

## Doku-Impact

`docs/developer/server.html` (System-Jobs), `docs/admin/monitoring.html` (Aufräumen nach Löschung),
`docs/developer/monitoring.html` (Antworten der Template- und Alert-Routen), je DE + EN, `changelog.d/kern-monitoring-69.md`.

## Offene Fragen

Keine.
