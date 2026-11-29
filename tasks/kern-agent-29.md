<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-29 — Agent: Paket securefs, ein atomarer Schreibweg — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-29 · Review: pro Task
Spec: docs/features/kern-agent-29.md (Roadmap R-0704)
Heavy: linux-full, windows — apps/agent (Sammellauf); Windows-ACL- und Ersetzungscode, Beweis über die Windows-Jobs der PR-CI (agent-windows)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-28 R-0704: angenommen, eigener Zug nach kern-agent-26 (Heavy linux-full + windows).
- Kevin 2026-11-28: angenommen, die Testdateien apps/agent/internal/config/securedir_unix_test.go und apps/agent/internal/config/securedir_windows_test.go ziehen per git mv nach internal/securefs (Test-Löschung-Zeile in T1).
- T2: frpc bekommt die Naht `writeFrpcToml`, damit `TestReprovisionFailsWhenWritingTheConfigFails` den Schreibfehler ohne festen Temp-Namen erzwingt; der Fall „alte Datei bleibt“ steht in `securefs` (Naht `replaceFile`). Der optionale Verdrahtungstest in `config` (security-Nit T1) entfällt: ein vertauschtes Wurzel/Verzeichnis-Paar sichert beide Ordner ebenso, nur die Reihenfolge unterscheidet es, und die prüfen `logging_windows_test.go` und `frpc/sync_windows_test.go` über `config.EnsureLogDir`/`EnsureDataDir`.
- Ein Paket `securefs` ohne Unterpaket `winacl`; `EnsureDataDir`/`EnsureLogDir` bleiben in `config` (Pfad-Politik, kein Import-Zyklus); `enroll.stageIdentity` bleibt (gemeinsame Aktivierung von drei Dateien).

### T1 — R-0704: ACL-Engine nach internal/securefs, ein TrustedOwner  [x]
Komponente: agent · Dateien: apps/agent/internal/securefs/securefs.go, apps/agent/internal/securefs/securefs_unix.go, apps/agent/internal/securefs/securefs_windows.go, apps/agent/internal/securefs/securefs_unix_test.go, apps/agent/internal/securefs/securefs_windows_test.go, apps/agent/internal/config/securedir.go, apps/agent/internal/config/securedir_unix.go, apps/agent/internal/config/securedir_windows.go, apps/agent/internal/config/securedir_unix_test.go, apps/agent/internal/config/securedir_windows_test.go, apps/agent/internal/config/datadir.go, apps/agent/internal/config/config.go, apps/agent/internal/enroll/lock.go, apps/agent/internal/enroll/lock_windows.go, apps/agent/internal/enroll/lock_test.go, apps/agent/internal/enroll/enroll.go, apps/agent/internal/credentials/store.go, apps/agent/internal/service/service_windows.go, apps/agent/internal/selfupdate/apply_windows.go, apps/agent/internal/enroll/enroll_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @1b8674396 2026-11-29T10:32:56+01:00
Review: approve (.ah-out/review/kern-agent-29/T1.verdict.json)
Änderung: `securedir*.go` samt Tests per `git mv` nach `internal/securefs`. Dort stehen `EnsureSecureDir`, `OwnByAdministrators`, `WriteFileOwnedByAdministrators` und das exportierte `TrustedOwner`; `enroll.lockOwnerAllowed` entfällt, `TestLockOwnerAllowed` bleibt und prüft `securefs.TrustedOwner`. `EnsureDataDir`/`EnsureLogDir` bleiben als Aufrufe in `config` (`datadir.go`, mit `MonitorDir`/`LogDir`); in `securefs` nehmen sie die Datenwurzel als Parameter, damit ihr Windows-Test bei der Engine bleibt. `TestWriteFileHandsTheFileToTheAdministrators` prüft bis T2 `os.WriteFile` plus `OwnByAdministrators` (was `config.WriteFile` tut). Mehr als acht Dateien: reine Verschiebung plus Importe.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: → T3
Test-Löschung: apps/agent/internal/config/securedir_unix_test.go::* — verschoben nach apps/agent/internal/securefs/securefs_unix_test.go, alle Tests bleiben; apps/agent/internal/config/securedir_windows_test.go::* — verschoben nach apps/agent/internal/securefs/securefs_windows_test.go, alle Tests bleiben

### T2 — R-0704: securefs.WriteFileAtomic als einziger Einzeldatei-Schreibweg  [x]
Komponente: agent · Dateien: apps/agent/internal/securefs/atomic.go, apps/agent/internal/securefs/replace_unix.go, apps/agent/internal/securefs/replace_windows.go, apps/agent/internal/securefs/atomic_test.go, apps/agent/internal/config/config.go, apps/agent/internal/frpc/sync.go, apps/agent/internal/frpc/apply_test.go, apps/agent/internal/credentials/store.go, apps/agent/internal/credentials/store_unix.go, apps/agent/internal/credentials/store_windows.go, apps/agent/internal/credentials/store_windows_test.go, apps/agent/internal/securefs/securefs_windows_test.go, apps/agent/internal/frpc/sync_windows_test.go, apps/agent/internal/credentials/store_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4669c62fc 2026-11-29T11:05:22+01:00
Review: approve (.ah-out/review/kern-agent-29/T2.verdict.json)
Änderung: `WriteFileAtomic`: eigene Temp-Datei im Zielordner anlegen, schreiben, fsync, chmod, `OwnByAdministrators`, ersetzen, Ordner fsyncen (tolerant). Das Ersetzen (`replace` mit Windows-Retry) zieht aus `credentials` um. `config.WriteFile` delegiert dorthin; `applyConfig`, das Leeren der Tunnel und `credentials.write` verlieren ihren eigenen Temp-Weg. Tests: Rechte, Ersetzen, kein Rest nach einem Fehler, die alte Datei bleibt bei einem Fehler; `TestReprovisionFailsWhenWritingTheConfigFails` provoziert den Schreibfehler ohne festen `.tmp`-Namen.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: → T3
Abhängt von: T1

### T3 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-29.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @7f94f84b9 2026-11-29T11:12:21+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Der Abschnitt zu den geschützten Verzeichnissen nennt `securefs.EnsureSecureDir` und den atomaren Schreibweg; ein Fragment unter `### Changed`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/agent.html DE+EN · changelog.d/kern-agent-29.md
Task-Review: am Ende

### T4 — Branch-Review: config.WriteFile-Delegation im Test, Doku-Drift  [x]
Komponente: agent · Dateien: apps/agent/internal/config/config_test.go, docs/developer/agent.html, docs/en/developer/agent.html
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @455cfcfd3 2026-11-29T11:25:52+01:00
Review: approve (.ah-out/review/kern-agent-29/T4.verdict.json)
Änderung: Ein Test in `config` hält fest, dass `WriteFile` ersetzt statt überschreibt (ein Hardlink auf die alte Datei behält den alten Inhalt); die FreeBSD-Zeile nennt `internal/securefs/securefs_unix.go`, der neue DE-Absatz nutzt HTML-Entities wie der Rest der Seite.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: docs/developer/agent.html DE+EN
Abhängt von: T2
