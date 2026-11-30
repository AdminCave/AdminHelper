# kern-agent-33 — service install nur noch für Windows und FreeBSD — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-33 · Review: am Ende
Spec: docs/features/kern-agent-33.md (Roadmap R-0707)
Heavy: linux-full — apps/agent (Agent-CLI unter Linux)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — service install unter Linux lehnt ab und verweist auf Pakete und agent-install.sh (R-0707)  [x]
Komponente: agent · Dateien: apps/agent/internal/service/service_linux.go, apps/agent/internal/service/service_linux_test.go, apps/agent/cmd/adminhelper-agent/main.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @6c4c63b7d 2026-11-30T02:13:59+01:00
Review: am Ende (Branch-Review)
Änderung: `Install` unter Linux gibt einen Fehler zurück, der die Pakete (deb/rpm) und `scripts/agent-install.sh` nennt, ohne Datei oder systemctl anzufassen; `serviceUnitText` und der Kommentar in `EnableTimer` gehen mit. Test: Ablehnung mit Hinweis, kein systemctl-Aufruf (erst rot).
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/service/
Doku: → T2
Test-Löschung: apps/agent/internal/service/service_linux_test.go::TestServiceUnitMatchesPackagedUnit — der Zwilling serviceUnitText entfällt, die Units liegen nur noch in apps/agent/systemd/

### T2 — Doku: service install unter Linux, Changelog (R-0707)  [x]
Komponente: scripts · Dateien: README.md, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-33.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @c664a3488 2026-11-30T02:21:24+01:00
Review: am Ende (Branch-Review)
Änderung: README ohne `service install` im Linux-Schnellstart, Befehlstabellen nennen „Windows und FreeBSD; unter Linux richten Paket bzw. agent-install.sh die Units ein“, Entwickler-Doku ohne `serviceUnitText`. Changelog ohne Umlaute.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

### T3 — Doku aus der Branch-Prüfung: Linux-Spalte von service.Install(), FreeBSD in Befehlstabelle und README (R-0707)  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html, README.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @a89a65bda 2026-11-30T02:29:53+01:00
Review: am Ende (Branch-Review)
Änderung: Die Linux-Spalte der Zeile `service.Install()` beschreibt die Ablehnung statt Kopieren und Units; die Befehlstabelle und README nennen FreeBSD (Cron-Eintrag) neben Windows.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

### T4 — Hilfetext von service install nennt FreeBSD (R-0707, aus der Branch-Prüfung)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/main.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @2754b7630 2026-11-30T02:34:36+01:00
Review: am Ende (Branch-Review)
Änderung: `Short` nennt Windows und FreeBSD, Linux mit dem Hinweis auf Paket und agent-install.sh.
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/
Doku: → T3

### T5 — Doku: ExecStart-Pfad der ausgelieferten Unit in der Linux-Spalte von service.Install() (R-0707, Branch-Prüfung Runde 2)  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @992977a0f 2026-11-30T02:41:10+01:00
Review: am Ende (Branch-Review)
Änderung: Die Linux-Spalte nennt `ExecStart=/usr/bin/adminhelper-agent run --once` wie `apps/agent/systemd/adminhelper-agent.service`, nicht den Pfad des entfernten Wegs.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-11-30: dritte Runde der Branch-Prüfung nur für den ExecStart-Pfad (T5) erlaubt.
- Kevin 2026-11-30: R-0707 angenommen, `service install` unter Linux entfernen und auf Pakete/agent-install.sh verweisen; Windows bleibt.
