<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-provision-3 — Widerruf eines eingelösten Provision-Tokens

**Problem (R-2444):** `DELETE /api/servers/{server_id}/provision/tokens/{token_id}` löscht auch ein eingelöstes Token
und antwortet 204. Löst der Agent das Token gleichzeitig ein, liest der Admin „widerrufen“, obwohl der Agent
provisioniert ist.

**Ziel:** Der Widerruf löscht nur ein offenes Token (`used_at IS NULL` in der Löschbedingung, wie bei der Einlösung);
sonst 409, das Token bleibt in der Liste, kein Audit-Eintrag. **Nicht-Ziel:** den Agent bei 409 zurückziehen; dafür
gibt es das Widerrufen des Zertifikats und das Löschen des Servers.

**API:** 409 neu, 204 und 404 unverändert, keine Migration. Der Desktop bietet den Knopf nur für offene Tokens an,
meldet einen Fehler schon heute und lädt danach neu.

**Risiken:** Ein Skript, das eingelöste Tokens über die Route löscht, bekommt 409; alte Tokens räumt der Scheduler ab.
Rollback: Revert.

**Doku-Impact:** `docs/developer/server.html` DE+EN.
