# kern-agent-41: Paket-Upgrade ohne Tunnel-Stopp, abgeschaltete Units bleiben aus, Liste gepinnter Release-Schlüssel

Roadmap: R-2021, R-2468, R-2154 (Kevin 2026-12-23: Empfehlungen angenommen).

## Problem / Motivation
- **R-2021:** deb `prerm upgrade` stoppt `adminhelper-agent.timer` und `frpc.service`
  (`apps/agent/deb/DEBIAN/prerm:13`). Bricht das Upgrade vor `postinst configure` ab, bleibt der Tunnel aus und
  der Host über AdminHelper unerreichbar. rpm ist schon richtig (`%preun` tut beim Upgrade nichts).
- **R-2468:** rpm `%posttrans` (`apps/agent/rpm/adminhelper-agent.spec:83`) und ebenso deb `postinst configure`
  (`apps/agent/deb/DEBIAN/postinst:26`) rufen bei jedem Upgrade `reenable` und `start`: eine Unit, die die
  Admin abgeschaltet hat (etwa mit `adminhelper-agent service uninstall`), läuft nach dem nächsten Upgrade wieder.
- **R-2154:** Das Windows-Self-Update pinnt genau einen minisign-Schlüssel
  (`apps/agent/internal/selfupdate/minisign.go:22`). Eine Schlüssel-Rotation hätte keinen Weg: ein Agent mit
  dem alten Pin lehnt jedes mit dem neuen Schlüssel signierte Release ab.

## Ziel & Nicht-Ziele
- Upgrade (deb und rpm): nichts wird gestoppt oder neu eingeschaltet; jede eingeschaltete Unit wird neu gestartet
  (der Timer, frpc auf dem neuen Binary). Erstinstallation und Neuinstallation nach `dpkg -r` (Zustand `rc`) bzw.
  `rpm -e`: wie heute, Timer immer, frpc nur mit `frpc.toml`.
- Ein Upgrade von Paketen bis 0.48 mit Units unter `/etc/systemd/system` setzt die verwaisten `.wants`-Links weiter
  neu (R-2152): eine Unit gilt dann als eingeschaltet, wenn `systemctl is-enabled` es sagt oder ihr `.wants`-Link
  noch da ist.
- Agent: eine Liste gepinnter Release-Schlüssel (heute einer; der nächste kommt vor einer Rotation dazu). Die
  Signatur wählt den Schlüssel über ihre Key-ID. Signierpfade (`release.yml`, `scripts/release/sign-*.sh`,
  `build-windows-update.sh`) und `MINISIGN_PUBKEY` in `install.sh`/`update.sh` bleiben unverändert.
- Nicht-Ziele: kein Rotationsablauf im Release, kein zweiter Schlüssel jetzt, kein Wechsel der Repo-Signatur
  (GPG) für apt/dnf, FreeBSD-`pkg` unverändert.

## Betroffene Komponenten & Dateien
- `apps/agent/deb/DEBIAN/preinst` (neu), `prerm`, `postinst`, `apps/agent/build-deb.sh` (kopiert `preinst`),
  `apps/agent/rpm/adminhelper-agent.spec` (`%post`, `%posttrans`),
  `apps/agent/cmd/adminhelper-agent/packaging_deb_test.go`, `packaging_rpm_test.go` (systemctl-Stub: `is-enabled`).
- `apps/agent/internal/selfupdate/minisign.go`, `fetch.go`, `apply_windows.go`, `minisign_test.go`, `fetch_test.go`.

## Datenmodell / API / Migrationen
Keine. Marker `/etc/adminhelper/.fresh-install`: deb `preinst install` (auch aus `rc`, dort mit alter Version)
bzw. rpm `%post` mit `$1 = 1` legt ihn an, `postinst configure` bzw. `%posttrans` liest und löscht ihn. Ohne
Marker und mit Vorversion gilt der Lauf als Upgrade.

## Externe Integrationen
dpkg-Maintainer-Skripte: Debian Policy, Kapitel 6 (`preinst install <alte-version>` bei Neuinstallation aus dem
Zustand `rc`, `postinst configure <alte-version>`). rpm-Scriptlets: rpm-scriptlets(7) (`%post` mit `$1`,
`%posttrans` ohne Zähler). minisign-Format wie heute (Key-ID im Signatur-Header).

## Trade-offs & Alternativen
- Marker in `prerm remove` statt `preinst install`: verpasst die Neuinstallation nach `dpkg -r` eines alten
  Pakets, dessen `prerm` keinen Marker schreibt. Empfehlung `preinst`.
- `is-enabled` allein: ob es eine Unit mit verwaistem `.wants`-Link als eingeschaltet meldet, ist nicht verifiziert;
  der zusätzliche `-L`-Test macht es unabhängig davon, die Upgrade-Probe prüft es auf echten Hosts.
- Schlüssel-Liste mit Auswahl per Key-ID statt „jeden Schlüssel probieren“: gleiches Ergebnis, eine Prüfung.

## Risiken & Rollback
Ein Fehler in den Maintainer-Skripten kann Units nach einem Upgrade aus lassen (Host unerreichbar). Abgesichert
durch die Stub-Tests (Install, Upgrade, abgeschaltete Unit, `rc`-Neuinstallation, abgebrochenes Upgrade, alte
Pakete, verwaiste Links) und die Upgrade-Probe unter echtem systemd (Heavy). Rollback: Revert, nächstes Paket.

## Doku-Impact
`docs/admin/agent-deployment.html` (Upgrade-Verhalten, heute „aktiviert … bei jedem Upgrade neu“) DE+EN,
`docs/developer/agent.html` (Self-Update: Schlüssel-Liste) DE+EN, `changelog.d/kern-agent-41.md`.

## Offene Fragen
Keine (Kevin 2026-12-23).
