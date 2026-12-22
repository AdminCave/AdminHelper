<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-40 — Agent-Units nach /usr/lib/systemd/system — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-40 · Review: am Ende
Spec: docs/features/kern-agent-40.md (Roadmap R-2152)
Heavy: scenario --rpm — build-deb.sh/build-rpm.sh und Maintainer-Skripte (Install-Pfad); dazu Upgrade-Probe alt→neu deb+rpm auf Lane-VMs (Kevin 2026-12-22)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Units unter /usr/lib/systemd/system, Upgrade mit reenable (R-2152)  [x]
Komponente: agent · Dateien: apps/agent/build-deb.sh, apps/agent/build-rpm.sh, apps/agent/rpm/adminhelper-agent.spec, apps/agent/deb/DEBIAN/postinst, apps/agent/cmd/adminhelper-agent/packaging_deb_test.go, apps/agent/cmd/adminhelper-agent/packaging_rpm_test.go, changelog.d/kern-agent-40.md, tasks/kern-agent-40.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips (-- -run TestDEB|TestRPM|TestPackag ./cmd/adminhelper-agent/) @6c12ab204 2026-12-22T07:41:57+01:00
Review: am Ende (Branch-Review)
Änderung: `copy_units` und `%install`/`%files` legen die drei Units nach `/usr/lib/systemd/system` (`build-deb.sh:16,37`, `build-rpm.sh:26,40`, `adminhelper-agent.spec:36,43-45,50-52`); die `srm-*`-Aufräumschleifen unter `/etc` bleiben. deb `postinst configure` und rpm `%posttrans` aktivieren mit `systemctl reenable` und starten getrennt (Timer immer, frpc nur mit `frpc.toml`; rpm weiter mit `restart`). Tests: der systemctl-Stub kennt `reenable`; Install und Upgrade rufen für jede aktivierte Unit `reenable`, ohne `frpc.toml` nicht für frpc; ein Test liest `%files` und `build-deb.sh`/`build-rpm.sh` und verlangt jede Unit aus `apps/agent/systemd/` unter `/usr/lib/systemd/system` und keine unter `/etc/systemd/system` (Gegenprobe gegen den alten Stand).
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestDEB|TestRPM|TestPackag ./cmd/adminhelper-agent/
Doku: changelog.d/kern-agent-40.md (keine Seite nennt den Ort, Spec „Doku-Impact“)

## Entscheidungen
- T1: Der systemctl-Stub bildet die alte `.wants`-Verknüpfung als `<unit>.stale` ab: `enable` lehnt sie ab, `reenable` und `disable` räumen sie. Dass echtes `systemctl enable` an der Verknüpfung ins Leere scheitert, ist nicht verifiziert; die Upgrade-Probe im Heavy-Lauf prüft das Ergebnis auf echten Hosts.
- T1: Gestartet wird nach `reenable` getrennt mit `start` (deb) bzw. weiter `restart` für frpc (rpm), weil `reenable` laut `systemctl(1)` kein `--now` kennt.
