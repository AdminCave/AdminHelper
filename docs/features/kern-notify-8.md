<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-notify-8 — Benachrichtigungen, Hooks und Indizes (Server)

Zug aus dem Projekt-Audit 2026-12-09 (Abschnitte NOT-03 bis NOT-13 ohne NOT-06): R-1951, R-1993, R-1994,
R-1996, R-2120, R-2121, R-2122, R-2123, R-2124, R-2125. Alle Zeilen hat Kevin am 2026-12-09 angenommen.

## Problem je Zeile

- **R-1951 (NOT-03):** Der Outbox-Drain sendet seriell. HTTP-Ziele haben einen Stall-Schutz
  (`stalled_targets`, `_SLOW_SEND`), E-Mail nicht: `slow` gilt nur für `channel != "email"`, und der SMTP-Pfad
  wirft nie `SendTimeout`. Ein hängendes Relay kostet je E-Mail-Eintrag mindestens 10 s
  (`ah_common/smtp.py`, `timeout=10` je Socket-Operation) und hält damit ntfy, Telegram und Webhook im selben
  Lauf auf.
- **R-1993 (NOT-04):** `escalation.escalate_due` baut Titel und Text aus der Glocken-Zeile (`row.title`,
  `row.body`). Die Zeile schreibt jeder Ping neu, auch die Entwarnung; ein stilles Reopen innerhalb von
  `REOPEN_WINDOW` pingt nicht. Die Eskalation lautet dann „Unacknowledged … RECOVERY …“.
- **R-1994 (NOT-05):** Nach einem Neustart des Scheduler-Dienstes legt der Reconcile jeden Intervall-Hook mit
  einem frischen `IntervalTrigger` an, der bei „jetzt + Intervall“ beginnt; `hooks.last_run` bleibt
  unbeachtet. Jeder Neustart verschiebt den nächsten Lauf um ein volles Intervall.
- **R-1996 (NOT-07):** `incidents._assigned` und `service.resolve_recipients` lesen die zugewiesenen Server
  über `user.servers`; jedes `Server`-Objekt zieht per `selectin` Verbindungen und Tunnel nach.
- **R-2120 (NOT-08):** `hooks/router._do_trigger` hält die `get_db`-Session mit offener Transaktion über die
  ganze Skriptlaufzeit.
- **R-2121 (NOT-09):** Endet der Hook-Worker mit Exit ≠ 0, geht der ganze stderr (Traceback, Serverpfade, bis
  8 MiB) als `error` und `logs` an den Webhook-Aufrufer.
- **R-2122 (NOT-10):** Fremdschlüssel ohne Index: `notification_incident.acked_by`, `.resolved_by`,
  `notification_incident_event.actor_id`, `connection_sessions.user_id`, `user_servers.server_id`.
- **R-2123 (NOT-11):** Konvention 4.130 in `alembic/env.py` (neuer Index auf `audit_log` oder `notification`
  nur `CONCURRENTLY` im Autocommit-Block) prüft kein Test.
- **R-2124 (NOT-12):** `ix_users_id` und `ix_api_keys_id` doppeln den Primärschlüssel-Index.
- **R-2125 (NOT-13):** Ohne Längengrenze: `telegram_chat_id` (der Kanaltest verlangt `^-?[0-9]{1,20}$`, das
  Speichern nicht), `IncomingEvent.body`, Hook-`name`, -`description`, -`script`.

## Ziel und Nicht-Ziele

Jede Zeile wie im Lösungsvorschlag des Audits. Nicht-Ziele: ausgelieferte Revisionen ändern (NOT-11 sagt
ausdrücklich: nicht anfassen); NOT-06 (eigene Zeile, nicht in diesem Zug); eine Gesamtfrist im gemeinsamen
`ah_common.smtp` (der Stall-Schutz in der Outbox reicht, damit ein Relay den Lauf nicht aufhält; `ah_common`
nutzen auch andere Dienste).

## Betroffene Komponenten und Dateien

Nur `apps/server`:
- `app/modules/notifications/outbox.py` (R-1951)
- `app/modules/notifications/escalation.py`, `incidents.py` (R-1993)
- `app/modules/hooks/scheduler.py` (R-1994)
- `app/modules/notifications/incidents.py`, `service.py` (R-1996)
- `app/modules/hooks/router.py`, `script_runner.py` (R-2120, R-2121)
- `app/modules/notifications/models.py`, `connections/models.py`, `users/models.py`, `api_keys/models.py`,
  eine neue Alembic-Revision, ein neuer Test für Konvention 4.130 (R-2122, R-2123, R-2124)
- `app/modules/notifications/schemas.py`, `hooks/schemas.py`, `tests/openapi.snapshot.json` (R-2125)

## Datenmodell, API, Migrationen

- **Migration (R-2122, R-2124):** eine Revision nach `c4e6a8b0d2f4`. Sie legt fünf Indizes an und löscht
  `ix_users_id` und `ix_api_keys_id`. Keine der fünf Tabellen steht in der Liste der Konvention (`audit_log`,
  `notification`); `notification_incident_event` wächst aber mit jedem Ereignis, darum legt die Revision ihren
  Index wie in der Konvention `CONCURRENTLY` im Autocommit-Block an (Vorschlag des Audits). Das Downgrade kehrt
  beides um.
- **Konventionstest (R-2123):** Revisionen nach einem Stichtag (die neue Revision ist die erste) dürfen auf
  `audit_log` und `notification` keinen Index ohne `postgresql_concurrently=True` anlegen. Ältere Revisionen
  bleiben unberührt.
- **API (R-2121, R-2125):** sichtbare Änderung für Aufrufer. Ein abgestürzter Worker liefert dem
  Webhook-Aufrufer einen festen Text, der stderr geht gekürzt ins Server-Log; der Admin-Lauf
  (`run_hook_manually`) zeigt ihn weiter. Neue Längengrenzen ergeben 422 statt Speichern; `openapi.snapshot.json`
  ändert sich mit. Web und Desktop generieren keine Typen aus diesen Schemas (geprüft wird im Bau mit
  `sync-from-web.sh --check`, falls ein Typ berührt ist).
- Kein Wire-Format nach außen (FRP, VictoriaMetrics, Tauri) betroffen.

## Trade-offs

- **R-1951:** Das Audit nennt zwei Wege: das Relay als ein Ziel behandeln (Stall-Schutz wie bei HTTP) oder
  eine Gesamtfrist für SMTP. Empfehlung und Plan: das Relay als ein Ziel. Ein Fehlschlag mit Verbindungs- oder
  Zeitfehler oder ein Versand über `_SLOW_SEND` lässt die übrigen E-Mail-Einträge dieses Laufs ohne Versuch
  warten; HTTP-Kanäle laufen weiter. Eine Gesamtfrist bräuchte einen Thread je Versand oder ein Signal; das
  ist mehr Risiko für wenig Gewinn.
- **R-2125:** Grenzen wie im Audit: `telegram_chat_id` wie im Kanaltest, `body` 8 KiB, Hook-`name` 200,
  `description` 2000, `script` 256 KiB. Bestehende Zeilen bleiben gültig, denn die Grenze gilt nur für
  Eingaben.

## Risiken und Rollback

Die Migration ist das einzige Risiko für Daten; ihr Downgrade stellt die zwei Indizes wieder her und löscht die
fünf neuen. Jede Task ist ein eigener Commit und einzeln zurücknehmbar.

## Doku-Impact

`docs/developer/hooks.html` (Intervall nach Neustart, Antwort bei Worker-Absturz, Längengrenzen) und
`docs/developer/server.html` (Outbox-Stall-Schutz für E-Mail, Eskalationstext, Konvention 4.130 mit Test), je
DE und EN; dazu `changelog.d/kern-notify-8.md`.

## Offene Fragen

Keine aus Kevins Bereich: Alle Zeilen sind angenommen; sichtbares Verhalten und Migration folgen dem
Lösungsvorschlag des Audits.
