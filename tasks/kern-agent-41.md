# kern-agent-41 — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-41 · Review: am Ende
Spec: docs/features/kern-agent-41.md (Roadmap R-2021, R-2468, R-2154)
Heavy: scenario --rpm — Maintainer-Skripte und build-deb.sh (Install-Pfad); lokale Upgrade-Probe unter echtem systemd (Docker, deb debian:13, rpm rockylinux:8/9) wie kern-agent-40; Windows-Teil über die Windows-Jobs der PR-CI
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Upgrade stoppt nichts und schaltet nichts ein (R-2021, R-2468)  [x]
Komponente: agent · Dateien: apps/agent/deb/DEBIAN/preinst, apps/agent/deb/DEBIAN/prerm, apps/agent/deb/DEBIAN/postinst, apps/agent/build-deb.sh, apps/agent/rpm/adminhelper-agent.spec, apps/agent/cmd/adminhelper-agent/packaging_deb_test.go, apps/agent/cmd/adminhelper-agent/packaging_rpm_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run TestDEB|TestRPM|TestPackag ./cmd/adminhelper-agent/) @8555d0814 2026-12-23T10:11:51+01:00
Review: am Ende (Branch-Review)
Beweis: R-2021 main@970875b74 apps/agent/deb/DEBIAN/prerm:13; R-2468 apps/agent/rpm/adminhelper-agent.spec:83 (`reenable` bei jedem Upgrade), ebenso deb postinst:26
Änderung: `prerm upgrade|failed-upgrade` stoppt nichts mehr. Neues `preinst` legt bei `install` den Marker `/etc/adminhelper/.fresh-install` an, rpm `%post` bei `$1 = 1`. `postinst configure` und `%posttrans`: mit Marker oder ohne Vorversion wie heute (Timer `reenable`+`start`, frpc nur mit `frpc.toml`), sonst je Unit `reenable`+`restart` nur, wenn `systemctl is-enabled --quiet` oder ihr `.wants`-Link (`timers.target.wants`, `multi-user.target.wants`) da ist; Marker danach weg. `build-deb.sh` kopiert `preinst`. Tests (erst rot): Upgrade mit abgeschalteten Units lässt sie aus (deb und rpm); `prerm upgrade` allein lässt beide laufen; `rc`-Neuinstallation (`prerm remove`, `postrm remove`, `preinst install 1.0`, `postinst configure 1.0`) schaltet ein; Stub kennt `is-enabled` (verwaister Link: nicht eingeschaltet, der `-L`-Test greift); bestehende Upgrade-, Stale- und Alt-Paket-Tests bleiben grün.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestDEB|TestRPM|TestPackag ./cmd/adminhelper-agent/
Doku: → T3

### T2 — Liste gepinnter Release-Schlüssel (R-2154)  [x]
Komponente: agent · Dateien: apps/agent/internal/selfupdate/minisign.go, apps/agent/internal/selfupdate/fetch.go, apps/agent/internal/selfupdate/apply_windows.go, apps/agent/internal/selfupdate/minisign_test.go, apps/agent/internal/selfupdate/fetch_test.go, apps/agent/internal/selfupdate/verify_fuzz_test.go, apps/agent/internal/selfupdate/client_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- ./internal/selfupdate/) @cf177419e 2026-12-23T10:13:13+01:00
Review: am Ende (Branch-Review)
Änderung: `ReleasePublicKeys` (Slice, heute ein Eintrag) statt `ReleasePublicKey`; `Verify` nimmt die Liste und prüft mit dem Schlüssel, dessen Key-ID die Signatur trägt (fremde ID: Fehler wie heute); `Options.PublicKeys`. Tests: Signatur des zweiten Listen-Schlüssels gilt, fremder Schlüssel nicht, leere Liste nicht; der Lockstep-Test verlangt `MINISIGN_PUBKEY` aus `scripts/update.sh` in der Liste.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/selfupdate/
Doku: → T3

### T3 — Doku und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-41.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @305d33f02 2026-12-23T10:16:25+01:00
Review: am Ende (Branch-Review)
Änderung: Upgrade-Verhalten der Pakete (nichts gestoppt, abgeschaltete Units bleiben aus, eingeschaltete starten neu; Erst- und Neuinstallation wie bisher); Self-Update mit Liste gepinnter Schlüssel; Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T4 — Fork-Anleitung und Upgrade-Hinweis (Abschlussprüfung)  [x]
Komponente: scripts · Dateien: docs/developer/cicd.html, docs/en/developer/cicd.html, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/kern-agent-41.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a9bc5fe4c 2026-12-23T10:27:03+01:00
Review: am Ende (Branch-Review)
Änderung: Fork-Anleitung nennt ReleasePublicKeys und verlangt Ersetzen statt Anhängen; Hinweis, dass das neue Upgrade-Verhalten erst ab Paketen dieses Stands gilt.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-23: R-2154 Liste gepinnter Release-Schlüssel (aktuell + nächster), Signierpfade unverändert; R-2021 mit R-2468 zusammen.
- Heavy wie kern-agent-40 als lokale Docker-Probe (Kevin 2026-12-22 dort angenommen, 2026-12-23 „du darfst alles entscheiden“).
- Heavy: lokale Upgrade-Probe unter echtem systemd statt scenario --rpm, wie bei kern-agent-40 (Kevin 2026-12-23: Empfehlungen der Session gelten). Pakete v0.48.3 (0.0.1), origin/main (0.0.2), HEAD (0.0.3) gebaut; je Distro vier Boxen. deb debian:13, rpm rockylinux:8 und rockylinux:9: `upgrade-keeps-running`, `upgrade-leaves-disabled-off`, `upgrade-from-0.48.3` (verwaiste Links unter /etc, danach beide enabled+active, keine dangling Links), `reinstall-after-remove` (dpkg -r bzw. rpm -e, danach not-found, Neuinstallation enabled+active): 12/12 PROBE ok. Der erste Lauf war im Reinstall-Fall rot, weil die Probe nach dem Entfernen `disabled` statt `not-found` erwartete (Erwartung korrigiert, Produkt unverändert). Gegenprobe: Upgrade 0.0.1 → origin/main-Paket mit abgeschalteten Units (deb): PROBE FAIL (beide wieder enabled+active), die Probe kann also fallen. Damit ist auch belegt, dass `is-enabled`/`-L` an den verwaisten Links von ≤0.48.3 echt funktioniert.
