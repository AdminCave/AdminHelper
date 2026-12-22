# kern-monitoring-66: Check-Update, Objektliste, Ausnahmen, Waisen, Listen, Entwarnung, Wettläufe

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-1955, R-1956, R-2004, R-2005, R-2135, R-2136,
R-2137). Vier Zeilen fahren nicht mit und gehen mit einer Frage an Kevin in kern-monitoring-67:
R-2003 (Unique-Constraint je Template, Server und `def_id`: Alembic-Migration samt Bereinigung
bestehender Dubletten), R-2007 (Regel-Overrides, Migration), R-2013 (Dämpfung je Stufe:
Verhaltensänderung, neue Spalte), R-2145 (Schwellen für SMART-Lebenszeitzähler: Verhalten und
Config-Vertrag).

## Problem je Zeile

- **R-1955:** `CheckUpdate` (`apps/monitoring/app/schemas.py`) nimmt `null` für `consecutive_fails`
  und `config` an; `update_check` (`app/routers/checks.py`) speichert es, der Check wechselt danach
  keinen Status mehr. `name: null` und `check_definitions: null` (Template-Update) enden als 500.
- **R-1956:** `GET /objects` (`app/routers/objects.py`, `list_objects`) lädt `MonitorState.object_values`
  (bis 256 KiB) in jeder Objektzeile mit; `_serialize_with_states` und `/status` laden die Spalte,
  obwohl sie sie nicht lesen.
- **R-2004:** `tag_sync._cleanup_orphans` löscht alle Daten einer `server_id`, die im ersten nicht
  leeren Inventar fehlt, ohne Karenz; ein einzelnes unvollständiges Inventar löscht so Checks,
  Verlauf und Ausnahmen eines lebenden Servers.
- **R-2005:** Eine abgelaufene einmalige Ausnahme oder Wartung gilt als beendet (`exception_scope.py`,
  Zustand `expired`), trägt aber kein `ended_at`; die Aufräumung im Scheduler
  (`_run_history_cleanup`) löscht nur nach `ended_at`, die Zeilen bleiben für immer und werden bei jeder
  Alarmentscheidung geladen.
- **R-2135:** `/exceptions`, `/maintenance` und `/status/server/{id}` liefern alles ohne `limit`/`offset`;
  jede Ausnahme-Antwort zählt die betroffenen Objekte über alle Objekte.
- **R-2136:** `delete_template` (`app/routers/templates.py`) und die Sync-Routen senden die
  Entwarnungen synchron im Request; `delete_check` tut das im Hintergrund.
- **R-2137:** `POST /agent-keys/{id}` (`app/routers/admin.py`) prüft-dann-schreibt ohne Sperre, zwei
  parallele Aufrufe enden als 500; paralleles Abschalten eines Checks legt zwei Skip-Ausnahmen an.

## Ziel und Nicht-Ziele

Ziel: jede Zeile behoben, je mit einem Test, der vorher rot ist. Nicht-Ziele: keine Migration in diesem
Zug, kein neuer Pflichtparameter in einer API (Paginierung nur optional, ohne Angabe wie heute), keine
Prüfung von `server_id` gegen das Inventar beim Anlegen (die Karenz deckt den Tippfehler: ein
unbekannter Server wird nach Ablauf aufgeräumt).

## Entscheidungen der Session

- R-2004: Die Karenz liegt im Speicher des Dienstes (fehlt seit, je `server_id`); gelöscht wird erst,
  wenn ein Server 24 Stunden lang in jedem nicht leeren Inventar fehlte. Ein Neustart setzt die Uhr
  zurück und verzögert das Löschen nur: keine Spalte, keine Migration.
- R-2005: Der Scheduler setzt `ended_at` und `ended_reason = "expired"` bei abgelaufenen einmaligen
  Ausnahmen; danach greift die bestehende Aufbewahrung von 90 Tagen. `MonitorMaintenance` hat keine
  Spalte `ended_at`: eine einmalige Wartung wird 90 Tage nach `ends_at` gelöscht (keine Migration).
- R-2135: Optionale `limit`/`offset` mit `X-Total-Count` über `ah_common.pagination.paginate`, wie
  `/objects` und `/checks`.

## Betroffene Komponenten

Nur `apps/monitoring/` (Schemas, Routen, Scheduler, Tag-Sync). OpenAPI-Snapshot ändert sich mit R-2135
und R-1955 (`tests/openapi.snapshot.json`).

## Doku-Impact

API-Referenz des Monitoring-Dienstes (Paginierung der drei Listen, 422 statt Speichern bei `null`) und
Betrieb (Karenz vor dem Aufräumen gelöschter Server), DE+EN; `changelog.d/kern-monitoring-66.md`.

## Risiken und Rollback

Die Karenz verzögert das Aufräumen gelöschter Server um 24 Stunden: deren Checks laufen solange weiter
und können Alarme auslösen. Jede Task ist einzeln zurücknehmbar.
