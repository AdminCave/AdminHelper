<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-4 — Testcode-Audit Agent, Teil D — Task-Ledger
Status: bereit · Branch: feature/klein-tests-agent-4 · Review: am Ende
Spec: docs/features/klein-tests-agent-4.md (Roadmap R-2338, R-2403)
Heavy: none — nur Go-Testcode unter apps/agent/internal, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2338 — Fristen positiver Bedingungen im Sammler-Test: Kontext endet an der Bedingung  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/services_linux_test.go, apps/agent/internal/monitor/system_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @039c2b8ba 2026-12-10T01:34:44+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TGB-09 · apps/agent/internal/monitor/services_linux_test.go:1362-1376 · Dedup-Key: ref:agent:services_linux_test.go:testaudit-2026-12-09-tgb-09
Änderung: Der Fallback-Test wartet nicht mehr 300 ms auf zwei Prozess-Starts: der Kontext endet, sobald das Log den zweiten Aufruf zeigt (Obergrenze 30 s). Die Rückkehr-Frist von `endsWithin` ist 30 s, die Fake-Prozesse schlafen länger (120 s), damit ein Produktfehler (Kontext nicht beachtet) an der Frist rot wird. Gegenprobe: Kontextende im Produkt entfernt ⇒ rot; danach unverändert grün.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/...
Doku: keine (nur Tests)

### T2 — R-2403 — selfupdate-Test nutzt die gemeinsame Test-PKI  [x]
Komponente: agent · Dateien: apps/agent/internal/testpki/testpki.go, apps/agent/internal/selfupdate/client_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @a390fa1aa 2026-12-10T01:36:36+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TGB-14 · apps/agent/internal/selfupdate/client_test.go:39 · Dedup-Key: ref:agent:client_test.go:testaudit-2026-12-09-tgb-14
Änderung: `testpki` bekommt ein Server-Leaf mit IP (Gateway :8445) und ein Client-Leaf; `newPKIOf` in `client_test.go` baut darauf statt eine eigene CA. Die Zertifikatsprüfungen der Tests bleiben unverändert. Gegenprobe: die Prüfung der Kette im Produkt entfernt ⇒ dieselben Tests rot wie vorher.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/selfupdate/... ./internal/testpki/... ./internal/enroll/... ./internal/provision/...
Doku: keine (nur Tests)
Abhängt von: T1 (nur Reihenfolge, derselbe Lauf)

## Entscheidungen
