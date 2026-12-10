<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-21 — Betriebsskripte härten

Roadmap R-1979, R-1980, R-1981, R-2102, R-2104 (Einzelheiten in der privaten Roadmap).

## Problem / Motivation
Fünf Stellen in den Betriebsskripten verhalten sich weicher als gewollt:
- `install.sh` (Runtime-Bundle, Agent-Repo) und `update.sh` (Bundle, Agent-Repo) entpacken Archive als root mit den
  Eigentümern aus dem Archiv.
- `install.sh` ohne `--ref` nimmt den Tag von `releases/latest`; passt er nicht auf das Release-Muster, landet er im
  Zweig für Branch-Refs.
- `diagnostics.sh` maskiert einen der Schlüssel aus `.env.example` nicht.
- `uninstall.sh` startet zum Löschen von Host-Daten ein ungepinntes Hilfs-Image.
- `agent-install.sh` macht mit angegebenem `--ca-fp`, aber einem Agent, der die Option nicht kennt, ohne
  Fingerprint-Prüfung weiter.

## Ziel & Nicht-Ziele
Ziel: jede Stelle schließt hart (Abbruch mit klarer Meldung) oder arbeitet mit festen Eigentümern bzw. gepinntem
Image. Nicht-Ziele: `restore.sh` (eigene Zeilen), neue Optionen, Änderung des Bundle-Formats.

## Betroffene Komponenten & Dateien
- `scripts/install.sh` (`fetch_bundle_into`, `fetch_repo_into`, Bootstrap-Zweig ohne `--ref`), `scripts/update.sh`
  (Bundle-Extrakt, `update_agent_repo`) · Test `scripts/tests/install_test.sh`, `scripts/tests/update_test.sh`
- `scripts/diagnostics.sh` (`SECRET_KEYS`) · `scripts/tests/diagnostics_test.sh`
- `scripts/uninstall.sh` (`nuke_path`) · `scripts/tests/uninstall_test.sh`
- `scripts/agent-install.sh` (Provision-Argumente) · `scripts/tests/agent_install_test.sh`

## Datenmodell / API / Migrationen
Keine.

## Trade-offs & Alternativen
- Entpacken: `--no-same-owner` (Eigentümer = ausführender Nutzer), wie `restore.sh` es schon tut. Bestehende
  Installationen behalten fremde Eigentümer: `update.sh` nennt sie mit dem `chown`-Befehl, ändert sie aber nicht
  selbst (eine Installation durch ein Nicht-root-Konto ist gültig).
- Tag aus `releases/latest`: nur ein exakter Release-Tag (`vX.Y.Z`; `releases/latest` liefert keine Vorabversion) gilt; sonst Abbruch mit
  Hinweis auf `--ref`. Ein ausdrücklich angegebener Branch-Ref bleibt der Dev-Weg.
- Hilfs-Image in `uninstall.sh`: das postgres-Image der Installation (`docker compose config --images postgres`,
  per Digest gepinnt, wie `update.sh`/`restore.sh`), ohne Netz; ist es nicht ermittelbar, keine Container-Löschung,
  sondern die vorhandene Warnung. Alternative fester `alpine`-Digest im Skript: veraltet ohne Pflege.
- `agent-install.sh`: mit `--ca-fp` und zu altem Agent Abbruch mit Hinweis auf das Server-Update statt Rückfall.
  Ohne `--ca-fp` bleibt Trust-on-first-use wie dokumentiert.

## Risiken & Rollback
Ein Rollout mit altem Agent und `--ca-fp` bricht jetzt ab (gewollt; der Agent kommt aus dem Repo des Servers, ein
Server-Update behebt es). Rollback je Task per Revert.

## Doku-Impact
`docs/admin/agent-deployment.html` (DE+EN): zu alter Agent mit `--ca-fp` bricht ab. `docs/admin/installation.html`
(DE+EN): ohne `--ref` nur ein Release-Tag. CHANGELOG über `changelog.d/ops-21.md`.

## Offene Fragen
Keine.
