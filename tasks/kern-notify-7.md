<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-notify-7 — Benachrichtigungen: Eingabegrenzen, Regelauswahl, Ziel-URLs verschlüsselt — Task-Ledger
Status: erledigt · Branch: feature/kern-notify-7 · Review: pro Task
Spec: docs/features/kern-notify-7.md (Roadmap R-1946, R-1950, R-1995)
Heavy: linux-full — Server-API und Alembic-Migration (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Kontaktfelder der eigenen Einstellungen begrenzen  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/schemas.py, apps/server/tests/test_notification_prefs_limits.py, apps/server/tests/openapi.snapshot.json, tasks/kern-notify-7.md, apps/server/tests/test_notify_admin_channels.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @110dfe2c1 2026-12-10T06:53:03+01:00
Review: approve (.ah-out/review/kern-notify-7/T1.verdict.json)
Änderung: R-1946: `email` höchstens 254 Zeichen, `telegram_chat_id` als Chat-ID (`-?[0-9]{1,20}`); `_EMAIL_PATTERN`
ohne überlappende Wiederholung, überall `re.fullmatch`. Neue Testdatei (SPDX-Header): zu lange und ungültige Werte
422, gültige gespeichert, ein Muster-Lauf über 254 Zeichen bleibt unter einer festen Zeit.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_prefs_limits.py tests/test_notification_settings.py tests/test_notify_admin_channels.py tests/test_openapi_snapshot.py
Doku: → T4

### T2 — Regelzahl begrenzen, Regeln per SQL auswählen  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/schemas.py, apps/server/app/modules/notifications/service.py, apps/server/tests/test_notification_prefs_limits.py, apps/server/tests/test_notifications.py, apps/server/tests/openapi.snapshot.json, tasks/kern-notify-7.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @53de5a2d8 2026-12-10T06:59:10+01:00
Review: approve (.ah-out/review/kern-notify-7/T2.verdict.json)
Änderung: R-1950: `subscriptions` höchstens `SUBSCRIPTIONS_MAX` (50), `categories` je Regel höchstens 32 mit
Länge je Eintrag; `resolve_recipients` filtert die Regeln per SQL nach Schwere und lädt ihre Nutzer in einer
Abfrage. Tests: 51 Regeln 422; Empfänger unverändert für die bestehenden Fälle; Regeln unter der Schwere werden
nicht geladen (Abfragezahl begrenzt).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_prefs_limits.py tests/test_notifications.py tests/test_openapi_snapshot.py
Doku: → T4
Abhängt von: T1

### T3 — ntfy-/Webhook-Ziele und Outbox-Adressen versiegeln  [x]
Komponente: server · Dateien: apps/server/app/modules/notifications/models.py, apps/server/alembic/versions/c4e6a8b0d2f4_notification_targets_sealed.py, apps/server/tests/test_notification_targets_sealed.py, apps/server/tests/test_notification_settings.py, tasks/kern-notify-7.md, apps/server/app/modules/notifications/outbox.py, apps/server/app/modules/notifications/digest.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @c2f88d39d 2026-12-10T07:14:12+01:00
Review: approve (.ah-out/review/kern-notify-7/T3.verdict.json)
Änderung: R-1995: Spalten `ntfy_url_enc`, `webhook_url_enc`, `notification_outbox.address_enc` (`LargeBinary`,
`secretbox.seal`, Zweck = Spaltenname) statt Klartext; die Modelle behalten `ntfy_url`, `webhook_url`, `address` als
Eigenschaften. Migration (SPDX-Header) versiegelt Bestand, Downgrade entsiegelt. Tests (neue Datei, SPDX): Rohwert
in der DB ist kein Klartext, Werte öffnen sich, fremder `SECRET_KEY` → None/Eintrag verworfen, Migration hin und
zurück mit Alt-Zeilen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_targets_sealed.py tests/test_notification_settings.py tests/test_notification_channels.py tests/test_migrations_smoke.py tests/test_outbox.py tests/test_notification_digest.py tests/test_notification_escalation.py
Doku: → T4

### T4 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, docs/developer/server.html, docs/en/developer/server.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-notify-7.md, tasks/kern-notify-7.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @fdd194de3 2026-12-10T07:19:56+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Grenzen der Regeln (50 je Person), `SECRET_KEY` schließt die gespeicherten ntfy-/Webhook-Ziele auf,
Tabellen der Entwicklerdoku; Changelog-Fragment umlautfrei, ohne Angriffspfad.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/installation.html, docs/admin/monitoring.html, docs/developer/server.html DE+EN · changelog.d/kern-notify-7.md
Task-Review: am Ende

### T5 — Migration hinter main einreihen, Schlüsseldatei in der Betriebsdoku  [x]
Komponente: server · Dateien: apps/server/alembic/versions/c4e6a8b0d2f4_notification_targets_sealed.py, apps/server/tests/test_notification_targets_sealed.py, docs/admin/betrieb.html, docs/en/admin/operations.html, tasks/kern-notify-7.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @4a85ba905 2026-12-10T07:30:03+01:00
Review: approve (.ah-out/review/kern-notify-7/T5.verdict.json)
Änderung: Abschlussprüfung (security, wichtig): main trägt seit R-2000 `5fd798499b04` mit derselben `down_revision`;
`c4e6a8b0d2f4` setzt jetzt darauf auf (sonst zwei Köpfe, `alembic upgrade head` scheitert). Prüfer-Nit: `data/.secret_key`
in der Betriebsdoku nennt die versiegelten Kanalziele (DE ohne Warnung).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_targets_sealed.py tests/test_migrations_smoke.py tests/test_outbox.py tests/test_notification_digest.py
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html

### T6 — SECRET_KEY-Doku nennt die FRP-Geheimnisse  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, docs/en/admin/operations.html, tasks/kern-notify-7.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @d23690cee 2026-12-10T07:42:31+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Abschlussprüfung (reviewer, wichtig): seit dem eingemergten R-2000 versiegelt derselbe Schlüssel auch die
FRP-Geheimnisse, deren Folge eine andere ist; die SECRET_KEY-Zeile nennt sie mit Verweis auf `frp-tunnel.html#sealed-secrets`.
Nit: keine Bitzahl für `.secret_key`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/installation.html, docs/en/admin/installation.html, docs/en/admin/operations.html
Task-Review: am Ende

### T7 — oasdiff: Grenzen an PUT /api/users/me/notification-prefs als angenommene Einschränkung (R-1946, R-1950)  [x]
Komponente: scripts · Dateien: scripts/dev/oasdiff-err-ignore.txt, scripts/tests/openapi_breaking_test.sh, docs/developer/cicd.html, docs/en/developer/cicd.html, tasks/kern-notify-7.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @3ac2d973a 2026-12-10T08:02:37+01:00
Review: approve (.ah-out/review/kern-notify-7/T7.verdict.json)
Änderung: Die sieben ERR-Funde der neuen Eingabegrenzen (`email` 254, `telegram_chat_id` 33 plus Muster, `subscriptions` 50, Kategorien je Abo 32 mit 1–64 Zeichen) bekommen je eine Zeile in oasdiff-err-ignore.txt; die geschlossene Liste im Test und cicd.html DE+EN ziehen nach. Harness-Pfad auf Kevins Wort.
Verify: bash scripts/dev/verify.sh scripts --strict -- openapi_breaking_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

## Entscheidungen
- T1: `telegram_chat_id` nimmt neben der numerischen ID auch `@kanalname` (5–32 Zeichen), wie die Telegram-API; `""` leert wie null.
- T1: Die Testnachricht des Admin-Panels nimmt dieselbe Chat-Form (`_TELEGRAM_CHAT`). Der lokale Teil des E-Mail-Musters schließt Zeichen aus, die eine Adressliste im Header teilen oder quoten (Prüfer-Fund am selben Muster). Ein gespeicherter Altwert der Chat-ID, der die Form nicht hat, verlangt beim nächsten Speichern eine Korrektur (422).
- Kevin 2026-12-10: R-1995 so bauen: ntfy-/Webhook-URLs und Outbox-Adressen mit secretbox versiegeln, die Alembic-Migration versiegelt den Bestand (Downgrade entsiegelt), nach einem SECRET_KEY-Wechsel gelten die Ziele als nicht gesetzt und Outbox-Einträge werden verworfen; die SECRET_KEY-Doku nennt die Folge.
- T3: Ein verworfener Outbox-Eintrag bleibt als `failed` mit `last_error` = `LOST_TARGET` stehen (wie ein endgültig gescheiterter, die Bereinigung räumt ihn), der Digest verwirft solche Einträge vor dem Versand und schickt den Rest. Das Downgrade unter fremdem `SECRET_KEY` setzt URLs auf NULL und löscht Outbox-Zeilen, deren Adresse sich nicht öffnet (die Spalte ist NOT NULL). Auch Telegram-Chat-IDs und E-Mail-Adressen der Outbox werden versiegelt: eine Spalte, eine Regel.
- T5: Zweck der Versiegelung bleibt der Spaltenname wie bei `notify_channel_config` im selben Modul (security-Nit, main nutzt für FRP `table.column`): eine Konvention je Modul, kein Umbau bestehender Werte.
- Kevin 2026-12-10: Die sieben oasdiff-Brüche der Grenzen an `PUT /api/users/me/notification-prefs` (R-1946, R-1950) einzeln in oasdiff-err-ignore.txt annehmen (Harness-Pfad, T7); die Session reiht #783 danach selbst ein.
