<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-notify-7 — Benachrichtigungen: Eingabegrenzen, Regelauswahl, Ziel-URLs verschlüsselt

Roadmap R-1946, R-1950, R-1995.

## Problem
- **R-1946:** Die Felder `email` und `telegram_chat_id` von `PUT /api/notification-prefs`
  (`NotificationPrefsUpdate`, `apps/server/app/modules/notifications/schemas.py`) haben keine Längengrenze; das
  E-Mail-Muster `_EMAIL_PATTERN` wird mit `re.match` geprüft.
- **R-1950:** Die Regelliste `subscriptions` hat keine Obergrenze (auch `categories` je Regel nicht), und
  `service.resolve_recipients` lädt bei jedem Ereignis alle aktiven Regeln aller Nutzer und je Regel ihren Nutzer.
- **R-1995:** `notification_settings.ntfy_url`/`webhook_url` und `notification_outbox.address` liegen im Klartext in
  der Datenbank; eine ntfy-URL trägt ihr Token als `?auth=`.

## Ziel & Nicht-Ziele
- Ziel R-1946: `email` höchstens 254 Zeichen, `telegram_chat_id` die Form einer Chat-ID (wie
  `NotifyChannelTestRequest`); `_EMAIL_PATTERN` ohne überlappende Wiederholung, geprüft mit `re.fullmatch` an allen
  Stellen.
- Ziel R-1950: höchstens `SUBSCRIPTIONS_MAX` (50) Regeln je Person und `CATEGORIES_MAX` (32) Kategorien je Regel,
  darüber 422; `resolve_recipients` wählt die Regeln per SQL nach Schwere aus und lädt die Nutzer in einer Abfrage.
- Ziel R-1995: ntfy- und Webhook-URL der Einstellungen und die Adresse jedes Outbox-Eintrags versiegelt mit
  `app.core.secretbox` (AES-GCM aus `SECRET_KEY`, Zweck = Spalte); eine Alembic-Migration versiegelt die vorhandenen
  Werte, der Downgrade entsiegelt sie.
- Nicht-Ziele: E-Mail-Adresse und Telegram-Chat-ID der Tabelle `users` versiegeln (kein Geheimnis); eine eigene
  Schlüsselrotation für `secretbox`.

## Betroffene Komponenten & Dateien
`apps/server/app/modules/notifications/` (`schemas.py`, `service.py`, `models.py`, `router.py`, `incidents.py`,
`escalation.py`, `outbox.py`, `digest.py`), eine neue Migration unter `apps/server/alembic/versions/`, Tests unter
`apps/server/tests/` (`test_notification_settings.py`, `test_notification_channels.py`, neue Tests je Zeile).

## Datenmodell / API / Migrationen
- API: neue 422 bei zu langen bzw. zu vielen Eingaben; die Antwort-Schemas bleiben (`ntfyUrl`/`webhookUrl` der
  eigenen Einstellungen weiter im Klartext für ihre Besitzerin). OpenAPI-Snapshot ändert sich um die neuen Grenzen.
- Migration (R-1995): Spalten `ntfy_url_enc`, `webhook_url_enc` (`LargeBinary`) und `notification_outbox.address_enc`
  statt der Klartextspalten; die Modelle behalten `ntfy_url`, `webhook_url`, `address` als Python-Eigenschaften, so
  bleiben die Aufrufer unverändert. Nach einem Wechsel von `SECRET_KEY` öffnen sich die Werte nicht mehr: die URL gilt
  als nicht gesetzt, ein Outbox-Eintrag wird verworfen.

## Externe Integrationen
Keine neue; ntfy und Webhook bekommen dieselbe URL wie bisher.

## Trade-offs & Alternativen
- Outbox: die Adresse beim Senden aus den Einstellungen lesen statt sie zu kopieren — ändert, wohin ein schon
  eingereihter Ping geht; verworfen. Versiegeln hält das Verhalten.
- Nur ntfy-/Webhook-Einträge der Outbox versiegeln — zwei Spaltenformen für eine Spalte; verworfen, alle Einträge
  werden versiegelt.

## Risiken & Rollback
Migration auf vorhandenen Daten: Test mit Alt-Zeilen (upgrade → Werte öffnen sich; downgrade → Klartext zurück).
Rollback = Downgrade der Migration. Grenzen: ein Bestand über 50 Regeln bleibt gespeichert, nur das nächste
Speichern verlangt die Grenze.

## Doku-Impact
`docs/admin/installation.html` (Zeile `SECRET_KEY`: schließt auch die gespeicherten ntfy-/Webhook-Ziele auf) und
`docs/developer/server.html` (Tabellen `notification_settings`, `notification_outbox`), DE+EN; Grenzen der Regeln in
`docs/admin/monitoring.html` (EN `docs/en/admin/monitoring.html`); `changelog.d/kern-notify-7.md`.

## Offene Fragen
- R-1995 ist eine Datenmigration (CLAUDE.md §2): versiegeln wie oben, mit der Folge, dass ein Wechsel von
  `SECRET_KEY` die ntfy-/Webhook-Ziele der Nutzer löscht (neu eintragen) — Empfehlung: ja, wie die Geheimnisse des
  Admin-Panels (R-1531).
