<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-30 — Agent: ein systemctl-Weg mit Ausgabe und Timeout — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-30 · Review: am Ende
Spec: docs/features/kern-agent-30.md (Roadmap R-0705)
Heavy: linux-full — apps/agent (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-29 R-0705: angenommen, eigener Zug kern-agent-30 nach kern-agent-29.

### T1 — R-0705: internal/systemd.Run für jeden systemctl-Aufruf des Agents  [x]
Komponente: agent · Dateien: apps/agent/internal/systemd/systemd.go, apps/agent/internal/systemd/systemd_test.go, apps/agent/internal/frpc/platform_linux.go, apps/agent/internal/frpc/platform_linux_test.go, apps/agent/internal/service/service_linux.go, apps/agent/internal/service/service_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @8b67edd44 2026-11-29T13:29:12+01:00
Review: am Ende (Branch-Review)
Änderung: Neues Paket `systemd` (`//go:build linux`, SPDX-Header) mit `Run(ctx, timeout, args...) error` auf `execx.Run`: der Fehler hängt die gekürzte stderr-Meldung an, `errors.As` findet weiter `*exec.ExitError`, ein Timeout bleibt `context.DeadlineExceeded`. `frpc.systemctl`, `EnableTimer`, `Install` (daemon-reload) und `Uninstall` (stop/disable/daemon-reload) laufen darüber, jeder mit Timeout. Tests mit einem systemctl-Skript auf PATH: Meldung im Fehler (masked), Exit-Code bleibt lesbar, Timeout.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: → T2

### T2 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/kern-agent-30.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @680479aa3 2026-11-29T13:34:29+01:00
Review: am Ende (Branch-Review)
Änderung: Beim Notaus `systemctl mask frpc` steht, dass das Agent-Log die Meldung von systemctl nennt; ein Fragment unter `### Changed`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/agent-deployment.html DE+EN · changelog.d/kern-agent-30.md
Task-Review: am Ende
Abhängt von: T1

### T3 — Branch-Review: Fristen der systemd-Tests  [x]
Komponente: agent · Dateien: apps/agent/internal/systemd/systemd_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @d88508291 2026-11-29T13:43:53+01:00
Review: am Ende (Branch-Review)
Änderung: Die drei Tests, die die Frist nicht selbst prüfen, geben `Run` 30 s statt 1 s (Fund der Abschlussprüfung, wichtig: Wackler auf belasteter CI).
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Test)

### T4 — Branch-Review: Doku-Beispiel der Meldung  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/kern-agent-30.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @eb797f748 2026-11-29T13:51:36+01:00
Review: am Ende (Branch-Review)
Änderung: Das Beispiel nennt die Meldung von `enable --now` (`Failed to enable unit: Unit /etc/systemd/system/frpc.service is masked`), den häufigeren Fall nach `systemctl mask frpc` (Nit der Abschlussprüfung).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/agent-deployment.html DE+EN · changelog.d/kern-agent-30.md
Task-Review: am Ende
