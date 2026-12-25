# Server: Passwortwechsel durch den Benutzer (kern-server-22)

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2112, SRV-10). Am 2026-12-23 hat Kevin die Empfehlung
angenommen: ein eigener Zug, der Route und UI in Web und Desktop umfasst.

## Problem

Ein Passwort setzt heute nur ein Admin: `PUT /api/users/{id}` (`apps/server/app/modules/users/router.py`)
oder die CLI. Ein normaler Benutzer kann sein eigenes Passwort nicht ändern. Die Admin-Doku verspricht
das aber (`docs/admin/benutzer.html:58`: „Normale Benutzer können ihr eigenes Passwort in den Einstellungen
ändern.“, EN `docs/en/admin/users.html`).

## Ziel

- Eine neue Route `POST /api/auth/password` für jeden angemeldeten Benutzer, ob Admin oder nicht. Der Body
  ist `{current_password, new_password}`.
- Sie prüft das aktuelle Passwort mit bcrypt. Fehlversuche zählen in dasselbe IP-Limit wie der Login
  (`_check_rate_limit`).
- Bei Erfolg wird das Passwort neu gehasht und `tokens_valid_after = now` gesetzt. Das beendet alle
  Sitzungen des Kontos, auch die laufende, genau wie beim Passwortwechsel eines Admins über `PUT`.
  Die Route antwortet mit 204, und der Server schreibt den Audit-Eintrag `user.password_changed`.
- Ein falsches aktuelles Passwort ergibt **400** („Aktuelles Passwort falsch“), nicht 401. Ein 401
  würden Web und Desktop für ein abgelaufenes Token halten und erneuern oder abmelden. Der Fehlversuch
  landet im Audit als `failure`.
- Das neue Passwort hat dieselben Grenzen wie bei `UserUpdate`: 8 bis `PASSWORD_MAX_LEN` Zeichen.
- **Web:** Im Benutzerblock der Sidebar gibt es den Knopf „Passwort ändern“. Er öffnet einen Dialog mit
  drei Feldern: aktuelles Passwort, neues Passwort und Wiederholung, die übereinstimmen muss. Nach dem
  Erfolg meldet das Panel ab und zeigt einen Hinweis, wie es UserModal heute beim eigenen Passwort tut.
- **Desktop:** Ein neues Tauri-Command `change_password` schickt den POST über `authed_send`. Die
  Einstellungen bekommen einen Abschnitt „Konto“, der nur im Server-Workspace mit Anmeldung erscheint und
  denselben Dialog enthält. Nach dem Erfolg geht es weiter über `logoutAndReload` mit Hinweis.

## Nicht-Ziele

- Keine Passwortregeln über die Länge hinaus.
- Kein „Passwort vergessen“ und kein Mail-Reset.
- Die laufende Sitzung bekommt kein neues Token-Paar. Eine Abmeldung ist einfacher und entspricht dem
  heutigen Verhalten bei `PUT`.
- API-Keys (`api_keys`) bleiben unberührt. Sie hängen nicht am Passwort.

## Betroffene Komponenten und Dateien

- Server: `apps/server/app/modules/users/auth_router.py` (Route), `schemas.py` (`PasswordChange`),
  `tests/test_password_change.py` (neu), `tests/openapi.snapshot.json`.
- Web: `apps/web/src/lib/api/auth.ts`, `apps/web/src/modals/PasswordModal.svelte` (neu, mit Test),
  `apps/web/src/lib/components/layout/Sidebar.svelte`, `apps/web/src/lib/i18n/dictionaries.ts`.
- Desktop-Backend: `apps/desktop/src-tauri/src/auth.rs`, `commands.rs`, `main.rs`.
- Desktop-UI: `apps/desktop/ui/src/lib/bridge/index.ts`,
  `apps/desktop/ui/src/components/settings/AccountSection.svelte` (neu, mit Test), `SettingsDialog.svelte`,
  `apps/desktop/ui/src/lib/i18n/dictionaries.ts`.

## Datenmodell, API, Migrationen

Keine Migration. Die Route ist neu und ändert nichts Bestehendes, das oasdiff-Gate ist also nicht
berührt. Der OpenAPI-Snapshot wird im Server-Task neu erzeugt. Web und Desktop bekommen keinen neuen
Antworttyp (204 ohne Body).

## Trade-offs

- **Abmelden statt neuer Tokens:** Neue Tokens müssten nach dem Wasserzeichen ausgestellt werden. `iat`
  zählt in ganzen Sekunden, das Wasserzeichen ist genauer als eine Sekunde (`core/auth.py`), deshalb wäre
  ein Token aus derselben Sekunde ungültig. Das ließe sich nur mit Warten oder einem Eingriff in die
  Containment-Logik lösen. Abmelden ist einfacher und so schon eingeführt. **Empfehlung: abmelden.**
- **400 statt 401 oder 403:** Siehe Ziel.

## Risiken und Rollback

- Auth-Pfad, deshalb `security` je Task.
- Bei Missbrauch mit gestohlener Sitzung: Ohne das aktuelle Passwort kann niemand das Passwort ändern.
  Das Rate-Limit begrenzt das Raten des aktuellen Passworts.
- Rollback: Revert des PRs. Es gibt keine Daten, die zurückgebaut werden müssten.

## Doku-Impact

- Admin-Doku Benutzer DE+EN: der Satz zum eigenen Passwort mit dem Weg in Web und Desktop.
- API-Referenz DE+EN: die neue Route.
- `changelog.d/kern-server-22.md`.

## Offene Fragen

Keine. Die Wahl abmelden statt neuer Tokens und die Antwort 400 trifft die Session nach Kevins Wort vom
2026-12-23 („Ich nehme deine Empfehlung“).
