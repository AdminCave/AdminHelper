<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-agent-43 — Agent: Windows-Nachlese, Platten, Netzsummen, Pakete — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-43 · Review: pro Task
Spec: docs/features/kern-agent-43.md (Roadmap R-2470, R-2465, R-2464, R-2469, R-2474, R-2480, R-2492, R-2541, R-2568, R-2481, R-2484, R-2485, R-2486, R-2487, R-2493, R-2551)
Heavy: linux-full — apps/agent (Sammellauf); die Windows-Tests fährt die PR-CI (agent-windows)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Self-Update: neuer Versuch nach Frist  [x]
Komponente: agent · Dateien: apps/agent/internal/selfupdate/schedule.go, apps/agent/internal/selfupdate/schedule_test.go, apps/agent/internal/selfupdate/apply_windows.go, apps/agent/internal/selfupdate/apply_windows_test.go, apps/agent/internal/selfupdate/apply_plan.go, apps/agent/internal/selfupdate/fetch.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/selfupdate/) @2d98224cd 2026-12-25T09:54:36+01:00
Review: approve (.ah-out/review/kern-agent-43/T1.verdict.json)
Änderung: R-2470: die gemerkte Version trägt Zeit und Zähler; nach 24 h wird sie wieder angeboten, der Abstand
verdoppelt sich je Fehlschlag bis höchstens 30 Tage. Das alte Dateiformat bleibt lesbar.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/selfupdate/
Doku: → T13

### T2 — UrBackup: Antwort auf die Anmeldung strenger prüfen  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_backup.go, apps/agent/internal/probe/app_backup_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run UrBackup ./internal/probe/) @cb73b9573 2026-12-25T10:03:17+01:00
Review: approve (.ah-out/review/kern-agent-43/T2.verdict.json)
Änderung: R-2465: die Grenzen der Salt-Antwort entsprechen dem, was ein aktueller UrBackup-Server liefert.
Verify: bash scripts/dev/verify.sh agent --strict -- -run UrBackup ./internal/probe/
Doku: keine (keine dokumentierte Zusage geändert)

### T3 — lvm_thin zählt den Status Error als ausgefallen  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/host_storage.go, apps/agent/internal/probe/host_storage_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run Thin ./internal/probe/) @47e7727c9 2026-12-25T10:08:30+01:00
Review: approve (.ah-out/review/kern-agent-43/T3.verdict.json)
Änderung: R-2464: `Error` allein zählt wie `Fail`.
Beweis: R-2464; dm-thin.c `pool_status` endet mit `DMEMIT("Error")`; der Test ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Thin ./internal/probe/
Doku: keine (die Doku nennt ausgefallene Pools allgemein)

### T4 — CA-Kopie nach einem abgebrochenen Commit  [x]
Komponente: agent · Dateien: apps/agent/internal/enroll/enroll.go, apps/agent/internal/enroll/enroll_test.go, apps/agent/internal/enroll/renew.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/enroll/) @4b2ac8280 2026-12-25T10:14:15+01:00
Review: approve (.ah-out/review/kern-agent-43/T4.verdict.json)
Änderung: R-2469: der reguläre Lauf (`MaybeRenew`) und der Aufräumschritt unter dem Lock gleichen die Kopie für apt/dnf an das abgelegte CA-Bündel an, wenn sie
abweicht.
Beweis: R-2469; Test mit Abbruch vor und nach dem Umbenennen, vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/enroll/
Doku: keine (internes Verhalten)

### T5 — Paket-Upgrade: laufende, abgeschaltete Units und liegender Marker  [x]
Komponente: agent · Dateien: apps/agent/deb/DEBIAN/postinst, apps/agent/rpm/adminhelper-agent.spec, apps/agent/cmd/adminhelper-agent/packaging_deb_test.go, apps/agent/cmd/adminhelper-agent/packaging_rpm_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./cmd/adminhelper-agent/) @3dd59a6ae 2026-12-25T10:19:25+01:00
Review: approve (.ah-out/review/kern-agent-43/T5.verdict.json)
Änderung: R-2551: eine nicht eingeschaltete Unit bekommt `try-restart`; ein rpm-Upgrade entfernt den Marker einer
abgebrochenen Installation, statt sich wie eine Installation zu verhalten. Beim deb bleibt er wirksam (Entscheidungen).
Beweis: R-2551; die Skript-Tests sind vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/
Doku: → T13

### T6 — Allowlist: w32tm dazu, sc weg  [x]
Komponente: agent · Dateien: apps/agent/internal/allowlist/allowlist.go, apps/agent/internal/monitor/allowlist_test.go, apps/agent/internal/monitor/system_windows_test.go, tasks/kern-agent-43.md, apps/agent/internal/opnsense/parse_test.go, apps/agent/internal/selfupdate/apply_plan.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/allowlist/ ./internal/monitor/ ./internal/opnsense/) @25f363e73 2026-12-25T10:31:16+01:00
Review: approve (.ah-out/review/kern-agent-43/T6.verdict.json)
Änderung: R-2568: `w32tm /query /status` steht in der Allowlist, der Echtlauf-Test verlangt den Start des Aufrufs.
R-2484, R-2481: die `sc`-Einträge ohne Aufrufer und der tote Zweig in parse_test.go entfallen.
Beweis: R-2568, CI-Lauf 51375930422 (leerer Block); der Allowlist-Test ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/allowlist/ ./internal/monitor/ ./internal/opnsense/
Doku: → T13

### T7 — Platten: ein Mechanismus, eine Frist auch für die Laufwerksliste  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/disks_other.go, apps/agent/internal/monitor/disks_bounded.go, apps/agent/internal/monitor/disks_freebsd.go, apps/agent/internal/monitor/disks_other_test.go, apps/agent/internal/monitor/disks_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run Disk|Stats|Mount ./internal/monitor/) @602851ebd 2026-12-25T10:40:34+01:00
Review: approve (.ah-out/review/kern-agent-43/T7.verdict.json)
Änderung: R-2480: Warnungen zu einzelnen Laufwerken lassen die übrigen stehen, und die Laufwerksliste hat eine Frist.
R-2487: disks_other.go nutzt den Helfer aus disks_bounded.go.
Beweis: R-2480; Tests vor dem Fix rot. gopsutil v4.26.10 verliert die Warnungen einzelner Laufwerke unterwegs
(`disk_windows.go`, `warnings` als Wert); dieser Teil sichert nur ab, falls sie einmal ankommen.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Disk|Stats|Mount ./internal/monitor/
Doku: → T13

### T8 — Netzsumme: synthetische NIC und VF sind eine Karte  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/collector.go, apps/agent/internal/monitor/netphys.go, apps/agent/internal/monitor/netphys_test.go, apps/agent/internal/monitor/netphys_windows.go, apps/agent/internal/monitor/netphys_windows_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run Net ./internal/monitor/) @0b8c49154 2026-12-25T10:46:24+01:00
Review: approve (.ah-out/review/kern-agent-43/T8.verdict.json)
Änderung: R-2492: unter Linux zählt ein Gerät nicht, dessen `master` selbst ein Gerät ist; unter Windows zählt je
permanenter MAC ein Adapter. R-2493: Test und Kommentar beschreiben denselben Filter.
Beweis: R-2492, CI-Lauf 49326050501 (Ethernet 3 und Ethernet 4 mit fast gleichen Bytes); Tests vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Net ./internal/monitor/
Doku: → T13

### T9 — Absturz-Ereignis mit Anzeigenamen außerhalb ASCII  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/scmevents.go, apps/agent/internal/monitor/scmevents_test.go, apps/agent/internal/monitor/winevents.go, apps/agent/internal/monitor/winevents_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run Scm|WinLog|WinServiceLog|Crash ./internal/monitor/) @7358ad8b3 2026-12-25T10:48:06+01:00
Review: approve (.ah-out/review/kern-agent-43/T9.verdict.json)
Änderung: R-2474: ein Name mit U+FFFD findet den einzigen Dienst, auf den er passt.
Beweis: R-2474, merge_group 48605001804; Test vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Scm|WinLog|WinServiceLog|Crash ./internal/monitor/
Doku: keine (Fehlerkorrektur, Verhalten wie dokumentiert)

### T10 — Lizenztext von frp neben frpc.exe  [x]
Komponente: agent · Dateien: apps/agent/internal/service/service_windows.go, apps/agent/internal/service/service_windows_test.go, apps/agent/internal/service/frplicense.go, apps/agent/internal/service/frplicense_test.go, apps/agent/internal/service/LICENSE-frpc.txt, THIRD_PARTY_LICENSES.md, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/service/) @8347071fb 2026-12-25T10:49:26+01:00
Review: approve (.ah-out/review/kern-agent-43/T10.verdict.json)
Änderung: R-2541: der Agent trägt den Lizenztext eingebettet und legt ihn bei jeder Installation neben `frpc.exe`; ein Test
hält ihn gleich mit `third_party/frp/LICENSE`. Neue Go-Dateien mit SPDX-Header.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/service/
Doku: → T13

### T11 — Temperaturen: stabile Namen  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/temperatures.go, apps/agent/internal/monitor/temperatures_test.go, apps/monitoring/app/checkers/agent.py, tasks/kern-agent-43.md, apps/agent/internal/monitor/disks_other.go, apps/agent/internal/monitor/disks_other_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run Temperature ./internal/monitor/) @952fd5e41 2026-12-25T10:50:13+01:00
Review: approve (.ah-out/review/kern-agent-43/T11.verdict.json)
Änderung: R-2486: der Zähler gleichnamiger Sensoren zählt auch den ohne Messwert. R-2481: Zähler und Log in
temperatures.go, Docstring von `_evaluate_auto`. Dazu der Kommentar von `partitionsOf` (Nit aus T7).
Beweis: R-2486; Test vor dem Fix rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Temperature ./internal/monitor/
Doku: keine (die Doku nennt keine Zählweise)

### T12 — Discovery: ein hängender Mount betrifft nur seine Marker  [x]
Komponente: agent · Dateien: apps/agent/internal/discovery/discovery.go, apps/agent/internal/discovery/discovery_test.go, tasks/kern-agent-43.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/discovery/) @28a21a3c3 2026-12-25T11:05:18+01:00
Review: approve (.ah-out/review/kern-agent-43/T12.verdict.json)
Änderung: R-2485: private Bäume und Marker werden nebenläufig aufgelöst; ohne Antwort bleibt nur der betroffene Marker.
Beweis: R-2485; ein hängender Baum kostete vorher jeden Marker. Der Test ruft die neue Signatur auf und kompiliert nicht gegen den alten Stand; belegt durch Mutanten im neuen Code (nur ein Pfad-Arbeiter; Pfad vor offenem Baum entschieden): beide rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/discovery/
Doku: keine (internes Verhalten)

### T13 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/features/kern-agent-36.md, changelog.d/kern-agent-43.md, tasks/kern-agent-43.md, docs/developer/agent.html, docs/en/developer/agent.html, docs/features/kern-agent-43.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @b5760c7d5 2026-12-25T11:07:46+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: neuer Versuch des Windows-Updates, Paket-Upgrade, Zeitabgleich, Platten und Netzsumme, Lizenztext; Changelog.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T14 — Changelog: Zeitabgleich und Fristen  [x]
Komponente: scripts · Dateien: changelog.d/kern-agent-43.md, tasks/kern-agent-43.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @821689539 2026-12-25T11:28:28+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: R-2568: Eintrag zum Zeitabgleich unter Windows (Fund der Abschlussprüfung); die Frist gilt je Schritt.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T15 — Desktop-Test liest die Klasse der Windows-Dienstnamen am neuen Ort  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/ssh.rs, tasks/kern-agent-43.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- ssh) @bc164faca 2026-12-25T12:08:32+01:00
Review: approve (.ah-out/review/kern-agent-43/T15.verdict.json)
Änderung: T6 nahm die Klasse `winservice` aus der Allowlist; der Desktop-Test, der sie dort las, liest die Zeichenklasse jetzt in `services_windows.go`. Nur Test und Kommentar.
Beweis: PR-CI, `the_journal_unit_class_is_the_agents` FAILED (Linux und Windows).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- ssh
Doku: → T17

### T16 — CI-Scope kennt den neuen Leser  [x]
Komponente: server · Dateien: .github/scripts/ci_changes.py, apps/server/tests/test_ci_changes.py, tasks/kern-agent-43.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_changes.py) @57c69c226 2026-12-25T12:07:01+01:00
Review: approve (.ah-out/review/kern-agent-43/T16.verdict.json)
Änderung: `services_windows.go` gehört in den Scope `rust-windows`, weil der Desktop-Test sie ab T15 einbindet; sonst fällt `test_what_the_rust_sources_include_is_in_the_scope_of_rust_windows` (Fund der Prüfung zu T15). Wird vor T15 committet.
Beweis: derselbe Test, rot mit T15 ohne diesen Eintrag.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_changes.py
Doku: keine (CI-Zuordnung)

### T17 — Doku: Klasse der Windows-Dienstnamen  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, docs/developer/agent.html, docs/en/developer/agent.html, tasks/kern-agent-43.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @ddae7a1ec 2026-12-25T12:12:18+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Beide Seiten nennen den Ort der Klasse seit T6; die Agent-Seite führt den Windows-Dienst nicht mehr als variablen Teil der Allowlist.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- T5: Das deb behält den Marker beim Upgrade. Jedes durchgelaufene `postinst configure` entfernt ihn; liegt er bei
  `preinst upgrade`, ist eine Neuinstallation nach `dpkg -r` nie fertig geworden, und erst der Marker schaltet Timer und
  frpc ein. R-2551 nennt nur den Marker der rpm-Spec.
- Kevin 2026-12-25: alle Zeilen angenommen; R-2470: neuer Versuch nach 24 h mit wachsendem Abstand.
- T5: Beim rpm verwirft ein Upgrade den Marker einer abgebrochenen Erstinstallation; Timer und frpc schaltet dann erst
  `provision` oder `monitor init` ein. Das ist die gewollte Seite der Abwägung: nichts Abgeschaltetes geht von selbst an.
- T10: Die Kopie heißt `LICENSE-frpc.txt`: Dateien dieses Namens prüft REUSE nicht, `REUSE.toml` bleibt also, wie es
  ist. Scheitert ihr Schreiben, warnt die Installation nur.
- T7: Hängt schon die Laufwerksliste, kommt der Bericht ohne Platten, mit Warnung im Log; vorher kam gar keiner.
- T7: Die Frist von 5 s gilt für die Laufwerksliste und dann für alle Mounts zusammen, statt je Mount. Ein doppelt
  gelisteter Pfad (übereinander gemountet) kommt einmal, mit dem Dateisystem der obersten Schicht.
