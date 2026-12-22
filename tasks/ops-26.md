<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# ops-26 — frpc mit Lizenztext und Lizenzangabe ausliefern — Task-Ledger
Status: erledigt · Branch: feature/ops-26 · Review: pro Task
Spec: docs/features/ops-26.md (Roadmap R-1985)
Heavy: scenario --agents 1 --rpm — build-deb.sh/build-rpm.sh und die rpm-Spec ändern den Paketinhalt; echte deb- und rpm-Installation auf Lane-VMs (Kevin 2026-12-22: Heavy scenario darf die Session fahren)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Lizenztext von frp, deb und rpm (R-1985)  [x]
Komponente: scripts · Dateien: third_party/frp/LICENSE, apps/agent/build-deb.sh, apps/agent/deb/copyright, apps/agent/build-rpm.sh, apps/agent/rpm/adminhelper-agent.spec, scripts/tests/agent_package_license_test.sh, scripts/tests/run.sh, THIRD_PARTY_LICENSES.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- agent_package_license_test) @4baf8ab1b 2026-12-22T09:46:33+01:00
Review: approve (.ah-out/review/ops-26/T1.verdict.json)
Änderung: `third_party/frp/LICENSE` ist der unveränderte Text von frp v0.72.0. deb: `/usr/share/doc/adminhelper-agent/copyright` (DEP-5, `usr/bin/frpc` Apache-2.0) und `frpc-LICENSE`. rpm: `License: GPL-3.0-or-later AND Apache-2.0` und `%license`. Der neue Test (SPDX-Kopf) prüft die SHA-256 des Texts, baut das deb mit Dummy-Binaries und liest die Spec; er steht in der Testliste von `run.sh`. `THIRD_PARTY_LICENSES.md` bekommt den Abschnitt frp.
Beweis: Audit 2026-12-09 CI-03 · Dedup-Key: bug:ci:third_party_licenses.md:audit-2026-12-09-ci-03
Verify: bash scripts/dev/verify.sh scripts --strict -- agent_package_license_test
Doku: THIRD_PARTY_LICENSES.md (in dieser Task) · Rest → T4

### T2 — FreeBSD-pkg: Lizenzlogik und Lizenzdatei (R-1985)  [x]
Komponente: scripts · Dateien: apps/agent/build-pkg.sh, scripts/tests/pkg_repo_build_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- agent_package_license_test) @8b5ee85f6 2026-12-22T09:57:27+01:00
Review: approve (.ah-out/review/ops-26/T2.verdict.json)
Änderung: Das Manifest des Agent-Pakets setzt `"licenselogic": "and"` und `"licenses": ["GPLv3+", "APACHE20"]`; die plist bekommt `share/doc/adminhelper-agent/frpc-LICENSE`. Das Plugin-Paket bleibt unverändert. Der Test prüft Manifest und Dateiliste des gebauten Pakets.
Verify: bash scripts/dev/verify.sh scripts --strict -- agent_package_license_test
Doku: → T4
Abhängt von: T1

### T3 — Release-Asset und Desktop-Bundle (R-1985)  [x]
Komponente: desktop · Dateien: .github/workflows/release.yml, apps/desktop/src-tauri/tauri.conf.json, apps/desktop/src-tauri/src/main.rs
Evidenz: run.sh[quick] desktop: 3 passed, 0 failed, 15 skipped, 0 test-skips @040eb302a 2026-12-22T10:30:17+01:00
Review: approve (.ah-out/review/ops-26/T3.verdict.json)
Änderung: Der Job `agent` legt `dist/frpc-windows-x86_64.LICENSE.txt` aus `third_party/frp/LICENSE` neben das Asset. `tauri.conf.json` bündelt den Text über `bundle.resources` als `licenses/frpc-LICENSE`. Ein Quelltext-Test im Desktop-Backend prüft den Eintrag und den Pfad, und dass `release.yml` den Text kopiert.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: → T4
Abhängt von: T1

### T4 — Doku: frp-Lizenz in den Artefakten (R-1985)  [x]
Komponente: scripts · Dateien: docs/developer/cicd.html, docs/en/developer/cicd.html, changelog.d/ops-26.md, THIRD_PARTY_LICENSES.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a494a13e2 2026-12-22T10:33:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `cicd.html` (DE+EN) nennt das neue Release-Asset und den Lizenztext in deb, rpm, pkg und im Desktop-Bundle. Dazu das Changelog-Fragment (umlautfrei).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T5 — pkg-Test kennt den frp-Lizenztext (Abschlussprüfung)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/packaging_pkg_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run ^TestBuildPkgPacksBothABIsAndSignsTheirRepos$) @0a0b5c608 2026-12-22T10:58:37+01:00
Review: approve (.ah-out/review/ops-26/T5.verdict.json)
Änderung: `checkPkgCreate` erwartet in plist und Stage-Baum `share/doc/adminhelper-agent/frpc-LICENSE` (0644, Text aus `third_party/frp/LICENSE`) und prüft im Manifest `licenselogic` = `and` und `licenses` = `[GPLv3+, APACHE20]`; seit T2 war der Test rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run ^TestBuildPkgPacksBothABIsAndSignsTheirRepos$
Doku: keine (Test)

### T6 — Rust-Test liest release.yml nicht mehr (PR-CI #842)  [x]
Komponente: server · Dateien: apps/desktop/src-tauri/src/main.rs, scripts/tests/agent_package_license_test.sh
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_changes.py) @f9740cc65 2026-12-22T12:04:37+01:00
Review: approve (.ah-out/review/ops-26/T6.verdict.json)
Änderung: Der Rust-Test `the_frpc_license_text_ships_with_frpc` bindet `.github/workflows/release.yml` per `include_str!` ein; die Datei liegt außerhalb des CI-Bereichs `rust-windows`, `test_what_the_rust_sources_include_is_in_the_scope_of_rust_windows` ist in der PR-CI rot. Die Prüfung des Windows-Release-Assets wandert nach `agent_package_license_test.sh`, der Rust-Test prüft nur noch Bundle-Ressource und Lizenzdatei.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_changes.py
Doku: keine (Test)

## Entscheidungen
- Heavy 2026-12-22 auf eba24bb4b: `multibox.sh --agents 1 --rpm` (Lane ops-26): `multibox: 12 ok, 0 failed, 1 skipped`, exit 0; der eine SKIP ist der MTLS_ENFORCE-Guard, der nur mit `--enforce` läuft und nicht zu den Flags im Kopf gehört; deb-Agent und rpm-Agent (rockylinux) gebaut, installiert und per mTLS enrolled; die drei Lane-VMs danach zerstört, `vm.py list` ohne eigene VM der Lane.
- T4: Der Bundle-Inhalt aus `cargo tauri build` (Spec, Beweis) ist nicht als Prüfzeile im Smoke belegt; belegt ist, dass `tauri-build` die Map-Ressource nach `target/debug/licenses/frpc-LICENSE` kopiert, der Bundler nutzt dieselben `ResourcePaths`. Eine `dpkg-deb -c`-Zeile im Smoke wäre eine Workflow-Änderung außerhalb dieses Zugs (Reviewer-Nit T3).
- T3: Der Desktop-Crate hat kein `lib.rs`; der Quelltext-Test steht bei den übrigen `tauri.conf.json`-Tests in `main.rs`. Er liest die Lizenzdatei über `CARGO_MANIFEST_DIR` und belegt so den Quellpfad der Ressource; `tauri-build` kopiert sie beim Build.
- T2: `pkg_repo_build_test` steht nicht in der Testliste von `run.sh` (Schritt `pkg-repo-build` der Integrationsebene, PR-CI-Job), `verify.sh` kann ihn nicht fahren; Verify ist die Lint-/Shellcheck-Stufe `scripts`, der Test lief direkt (Summary im Commit-Body) und läuft in der PR-CI.
- 2026-12-22: Der Windows-Update-Satz bleibt unverändert. `selfupdate/fetch.go` verlangt in `SHA256SUMS` genau drei Dateien; eine vierte würde jedes ausgerollte Update brechen. Die Host-Seite unter Windows (Agent legt den Text neben `frpc.exe`) wird eine eigene Roadmap-Zeile.
