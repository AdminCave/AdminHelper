<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ops-26 — frpc mit Lizenztext und Lizenzangabe ausliefern

Roadmap: R-1985 (Kevin 2026-12-09: angenommen; Kevin 2026-12-22: Heavy scenario darf die Session fahren)

## Problem / Motivation
Fünf Artefakte geben frpc aus dem frp-Release (Apache-2.0) weiter, ohne Lizenztext und ohne Nennung. Die
Paket-Metadaten melden außerdem nur GPL:
- Agent-deb: `apps/agent/build-deb.sh` legt `frpc` nach `/usr/bin/frpc`.
- Agent-rpm: `apps/agent/build-rpm.sh` und `apps/agent/rpm/adminhelper-agent.spec`, mit `License: GPL-3.0-or-later`.
- FreeBSD-pkg: `apps/agent/build-pkg.sh`, Manifest mit `"licenselogic": "single", "licenses": ["GPLv3+"]`.
- Release-Asset `frpc-windows-x86_64.exe` (`.github/workflows/release.yml`, Job `agent`) und der Windows-Update-Satz
  (`apps/agent/build-windows-update.sh`).
- Desktop-Bundles mit `frpc` als Sidecar (`apps/desktop/src-tauri/tauri.conf.json`, `externalBin`).

`THIRD_PARTY_LICENSES.md` nennt frp nicht. Apache-2.0 §4(a) verlangt, dass jeder Empfänger eine Kopie der Lizenz
erhält. frp führt keine NOTICE-Datei: Die Abfrage `v0.72.0/NOTICE` lieferte am 2026-12-22 einen 404. §4(d) greift
also nicht.

## Ziel & Nicht-Ziele
- Ziel: Jedes Artefakt, das frpc enthält, enthält auch den unveränderten Lizenztext von frp. Die Paket-Metadaten
  nennen beide Lizenzen. `THIRD_PARTY_LICENSES.md` führt frp mit Version und Lizenz.
- Nicht-Ziel: Lizenztexte für die Go-, Rust- oder Node-Abhängigkeiten der Binaries. Die führt
  `THIRD_PARTY_LICENSES.md` heute schon, eine eigene Zeile wäre das.
- Nicht-Ziel: der Windows-Update-Satz. `apps/agent/internal/selfupdate/fetch.go` verlangt in `SHA256SUMS` genau
  drei Dateien (`len(sums) != 3`). Eine vierte Datei würde jedes ausgerollte Windows-Agent-Update brechen, und eine
  Datei außerhalb von `SHA256SUMS` lädt der Agent nie. Den Lizenztext auf dem Windows-Host legt künftig der Agent
  selbst ab (eingebettet, beim Platzieren von `frpc.exe`). Das wird eine neue Roadmap-Zeile (Agent-Code,
  `linux-full` + `windows`). Das Release-Asset bekommt den Text hier schon.

## Betroffene Komponenten & Dateien
- `third_party/frp/LICENSE` (neu): der Text von `fatedier/frp` `v0.72.0`, SHA-256
  `c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08`. Ohne SPDX-Kopf, weil der Text unverändert bleibt.
- `THIRD_PARTY_LICENSES.md`: neuer Abschnitt „frp (frpc)“, Eintrag in „Auflagen & Hinweise“.
- `apps/agent/build-deb.sh`, `apps/agent/deb/copyright` (neu): `/usr/share/doc/adminhelper-agent/copyright` im
  maschinenlesbaren Debian-Format, Files `usr/bin/frpc` mit Apache-2.0, dazu die Lizenzdatei.
- `apps/agent/build-rpm.sh`, `apps/agent/rpm/adminhelper-agent.spec`: `License: GPL-3.0-or-later AND Apache-2.0`,
  `%license` für die frp-Lizenz.
- `apps/agent/build-pkg.sh`: `"licenselogic": "and"`, `"licenses": ["GPLv3+", "APACHE20"]`, die Lizenzdatei in die
  plist. Das betrifft das Agent-Paket, nicht das OPNsense-Plugin-Paket, das kein frpc trägt.
- `.github/workflows/release.yml`: `dist/frpc-windows-x86_64.LICENSE.txt` neben dem Asset. Es läuft durch
  `SHA256SUMS`, wie jede Datei unter `release/`.
- `apps/desktop/src-tauri/tauri.conf.json`: `bundle.resources` mit dem Lizenztext.
- Tests: `scripts/tests/agent_package_license_test.sh` (neu) baut das deb mit Dummy-Binaries und liest die
  rpm-Spec. Dazu `scripts/tests/pkg_repo_build_test.sh` und ein Quelltext-Test im Desktop-Backend.

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
- Apache License 2.0, §4: https://www.apache.org/licenses/LICENSE-2.0
- Debian copyright-format 1.0: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
- rpm `%license`: das Makro der rpm-Spec-Syntax (rpm.org). `License:` mit SPDX-Ausdruck `AND`.
- FreeBSD pkg-create(8), Manifest-Felder `licenselogic` (`single`/`and`/`or`) und `licenses`. `APACHE20` ist der
  Kürzel der Ports-Lizenzliste.
- Tauri v2 `bundle.resources`, Map-Form Quelle → Ziel (https://v2.tauri.app/develop/resources/). Dass die
  Ressourcen in deb, rpm und MSI landen, belegt die Doku nicht wörtlich (nicht verifiziert). Der Beweis ist ein
  Bundle-Inhalt aus dem `cargo tauri build`-Smoke (deb).

## Trade-offs & Alternativen
- Lizenztext im Repo statt aus dem frp-Archiv beim Build: Die Build-Skripte bekommen heute nur das Binary
  (`FRPC_BINARY`, `./frpc`), die Archive liegen nur im CI. Ein Text im Repo ist überprüfbar (SHA-256 im Test), und
  ein Versions-Bump von frp wechselt ihn bewusst mit. Empfehlung: im Repo.
- `LICENSES/Apache-2.0.txt` (REUSE-Ort) statt `third_party/frp/LICENSE`: `LICENSES/` gilt für Dateien des Repos,
  und Apache-2.0 trägt hier keine eigene Datei. Empfehlung: `third_party/frp/`.

## Risiken & Rollback
- build-pkg.sh und der Release-Workflow liegen auf Signierpfaden. Kevin hat 2026-12-15 und 2026-12-18 erlaubt, sie
  zu mergen. Die Signierlogik bleibt unberührt, es ändern sich nur Paketinhalt und Asset-Liste.
- Ein Release prüft, dass `release/` genau die Dateien aus `SHA256SUMS` enthält. Das neue Asset entsteht vor der
  Summenbildung im Job `agent` und fällt damit unter diese Prüfung.
- Rollback: Revert des Merges. Bereits ausgelieferte Pakete bleiben gültig.

## Doku-Impact
`THIRD_PARTY_LICENSES.md`. `docs/developer/cicd.html` und die EN-Fassung nennen das neue Release-Asset.
`changelog.d/ops-26.md`.

## Offene Fragen
Keine aus Kevins Bereich. Die Windows-Host-Seite wird eine neue Zeile (siehe Nicht-Ziele).
