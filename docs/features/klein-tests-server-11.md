<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-11 — Testcode-Audit Server, Teil A (R-2241, R-2242, R-2243, R-2245, R-2279, R-2280, R-2281)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `server-a` (`.ah-out/audit/tests/`, lokal). Nur pytest-Testcode unter
`apps/server/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2241 (TSA-01):** `test_route_auth_gate.py` zählt `require_scope` als Authentifizierung. Acht Router sind mit ihm
  eingebunden, ein neuer Endpunkt ohne JWT/Key darin bliebe grün.
- **R-2242 (TSA-02):** Von den Admin-Routen haben alle unter `/api/users` und `/api/api-keys` keinen 403-Test mit
  Nicht-Admin-JWT.
- **R-2243 (TSA-03):** `IPFilterMiddleware` ist nur in einem Ablehnungsfall direkt getestet; Einbau in die App,
  Durchlass und Pfadverhalten fehlen.
- **R-2245 (TSA-05):** Der Selbstlösch-Guard (einziger Schutz im Löschpfad) und die Sperre der Admin-Zeilen bei der
  Herabstufung haben keinen Test.
- **R-2279 (TSA-10):** Die Barriere des Bootstrap-Wettlaufs hängt an `auth_router.hash_password`, das der Pfad seit
  2026-11-23 nicht mehr aufruft (`users.service.create_user` hasht); die Überlappung wird nicht mehr erzwungen.
- **R-2280 (TSA-11):** `!= 403` besteht über einen 422 der Body-Prüfung; das Produkt antwortet unter Enforcement ohne
  Zertifikat 403.
- **R-2281 (TSA-12):** `test_custom_expiration` prüft nur `sub`, nicht das Ablaufdatum.

## Ziel & Nicht-Ziele
Ziel: jede Zeile hat einen Test, der an der benannten Eigenschaft rot wird (Gegenprobe je Task). Nicht-Ziele:
Produktcode ändern.

## Zugeschnitten und zurückgestellt
- R-2244 (R-1986): der Test deckt SRV-02, das Produkt ist ungefixt, er wäre bis dahin rot.
- R-2278 (R-1978): das Sollverhalten weiterer Access-Tokens nach Logout (WEB-01) steht nicht fest.

## Betroffene Komponenten & Dateien
Komponente `server`, nur Tests: `test_route_auth_gate.py`, neu `test_admin_routes_role.py` und
`test_ip_filter_app.py` (T1); `test_users_last_admin.py` (T2); `test_bootstrap.py`, `test_mtls_scope.py`,
`test_auth.py` (T3).

## Trade-offs
- T1: Die Sammelmatrix läuft über die Routen mit `get_current_admin` und braucht je Route eine Anfrage (~75 s,
  Passwort-Hash je Anmeldung). Eine Pin-Liste einzelner Routen im Walker-Test fängt, dass eine Herabstufung auf einen
  User-Check die Route aus der Matrix fallen ließe.
- T2: Die Wettlauf-Probe hält die Zeile der anderen Admins mit `FOR UPDATE` in einer zweiten Sitzung (Muster aus
  `test_users_promotion_event.py`), statt zu schlafen.

## Risiken & Rollback
Nur Testcode; Rollback ist `git revert` der Task-Commits.

## Doku-Impact
Keiner (nur Tests).

## Offene Fragen
Keine.
