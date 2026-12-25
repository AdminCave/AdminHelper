# Access-Tokens an die Anmeldesitzung binden

Roadmap R-2466 (Zug kern-web-9). Fortsetzung von `docs/features/kern-web-5.md`, dort als Nicht-Ziel genannt.

## Problem
Eine Abmeldung sperrt die Tokens, die ihr vorgelegt werden. Andere Tokens derselben Anmeldung kennt der Server nicht als zusammengehörig.

## Ziel und Nicht-Ziele
- Ziel: Jedes Token trägt die ID seiner Anmeldesitzung (`sid`). Der Login vergibt sie, der Refresh behält sie. Eine Abmeldung beendet die Sitzung: Danach gilt kein Token mit dieser ID mehr.
- Ziel: Andere Browser und Geräte desselben Kontos bleiben angemeldet (Kevin 2026-12-25).
- Nicht-Ziel: eine Liste der Sitzungen oder ein Abmelden fremder Sitzungen in der Oberfläche.
- Nicht-Ziel: Änderungen an Web oder Desktop. Beide behandeln Tokens als undurchsichtig und beantworten ein `401` schon heute.

## Betroffene Komponenten und Dateien
- `apps/server/app/core/auth.py`: Prüfung der Sitzungs-ID, Beenden einer Sitzung.
- `apps/server/app/modules/users/auth_router.py`: Login, Bootstrap, Refresh, Logout.
- Tests: `apps/server/tests/test_auth_session_binding.py` (neu).

## Datenmodell, API, Migrationen
Keine Migration: Die beendete Sitzung steht als eigene Zeile in `token_blacklist` (`jti` = `sid`), bis das letzte Token der Sitzung abgelaufen sein muss; der vorhandene Aufräum-Job löscht sie. Routen, Bodies und Antworten bleiben gleich; neu ist nur der Claim `sid` im Token.

## Externe Integrationen
Keine.

## Trade-offs
- `sid` für jede Anmeldung (gewählt) oder nur für Browser: Ein Weg für alle ist einfacher, und für Desktop und Skripte bedeutet Abmelden dasselbe.
- Zeile in `token_blacklist` (gewählt) oder eigene Tabelle: Beide IDs sind UUIDs, die Prüfung bleibt eine einzige Abfrage, und es braucht keine Migration.

## Risiken und Rollback
Tokens aus der Zeit vor dem Update tragen keine `sid`. Sie gelten weiter bis zu ihrem Ablauf, und die Abmeldung sperrt bei ihnen wie bisher nur die vorgelegten Tokens; der erste Refresh vergibt eine `sid`. Rollback: Commits zurücknehmen; ein älterer Server übergeht den Claim.

## Doku-Impact
`docs/developer/api-reference.html`, `docs/developer/server.html`, `docs/admin/benutzer.html`, jeweils DE und EN, dazu `changelog.d/kern-web-9.md`.

## Offene Fragen
Keine.
