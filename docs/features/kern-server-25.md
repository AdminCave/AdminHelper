<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-25: Anlegen eines Benutzers und ein gleichzeitig gelöschter Server

Zug `tasks/kern-server-25.md`: R-2618.

## Problem / Motivation

`create_user` in `apps/server/app/modules/users/service.py` fängt jeden `IntegrityError` und meldet ihn als vergebenen
Namen. Löscht jemand einen zugeordneten Server, während der Benutzer entsteht, antwortet `POST /api/users` deshalb
`409` „Benutzername bereits vergeben“, obwohl der Name frei ist.

## Ziel & Nicht-Ziele

- Nur die Eindeutigkeit des Namens (`ix_users_username`) ergibt `UsernameTaken`; jeder andere Fehler der Datenbank
  geht weiter.
- `POST /api/users` hält die zugeordneten Server beim Lesen fest (`FOR KEY SHARE`). Ein Server, der gerade gelöscht
  wird, zählt dann wie ein unbekannter: Der Benutzer entsteht ohne ihn.
- Nicht: `PUT /api/users/{id}`.

## Betroffene Komponenten & Dateien

`apps/server/app/modules/users/service.py`, `apps/server/app/modules/users/router.py` und ihre Tests.

## Datenmodell / API / Migrationen

Keine.

## Trade-offs & Alternativen

Ein eigener Fehlertext für den gelöschten Server wäre ein neuer Fall in der API. Eine unbekannte ID lässt die Route
heute schon still weg; der gelöschte Server folgt derselben Regel.

## Risiken & Rollback

Das Löschen eines Servers wartet, bis der Benutzer angelegt ist. Zurücknehmbar per Revert.

## Doku-Impact

Nur der Changelog; die Doku beschreibt den Fall nicht.

## Offene Fragen

Keine.
