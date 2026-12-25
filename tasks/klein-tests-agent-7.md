<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-7 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-agent-7 · Review: pro Task
Spec: docs/features/klein-tests-agent-7.md (Roadmap R-2525, R-2440, R-2441, R-2339, R-2340)
Heavy: linux-full — apps/agent
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Guard-Test wartet mit Frist auf den Accept (R-2525)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/guard_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @85fe74efd 2026-12-25T10:27:57+01:00
Review: approve (.ah-out/review/klein-tests-agent-7/T1.verdict.json)
Beweis: PR #812 CI run 50259338219 job 155017282462 (Go Agent test, Windows) 2026-12-18, Timeout nach 10 min
Änderung: `srv := <-accepted` wird ein `select` mit 30 s. Bleibt der Accept aus, ist das nur auf Windows und FreeBSD erlaubt (Reset vor dem Accept, wie ab3a39d45), sonst Fehler.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Test)

### T2 — Fristen für positive Bedingungen (R-2440)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/plugins_test.go, apps/agent/internal/monitor/updates_linux_test.go, apps/agent/internal/probe/sensor_net_test.go, apps/agent/internal/probe/sensor_proto_test.go, apps/agent/internal/probe/probe_test.go, apps/agent/internal/monitor/push_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @6a4320ee7 2026-12-25T10:55:14+01:00
Review: approve (.ah-out/review/klein-tests-agent-7/T2.verdict.json)
Änderung: Feste Fristen unter 30 s, die auf eine erwartete Antwort warten, werden 30 s. Fristen, deren Ablauf der Test prüft, bleiben.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T3 — Test-PKIs über testpki (R-2441)  [x]
Komponente: agent · Dateien: apps/agent/internal/enroll/renew_test.go, apps/agent/internal/httpclient/cafp_test.go, apps/agent/internal/httpclient/httpclient_test.go, apps/agent/internal/provision/provision_test.go, apps/agent/internal/testpki/testpki.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @80f64e41c 2026-12-25T11:03:04+01:00
Review: approve (.ah-out/review/klein-tests-agent-7/T3.verdict.json)
Änderung: Die eigenen CA-/Leaf-Generatoren weichen `testpki`. Wo ein Test etwas braucht, das `testpki` nicht kann (Ablaufzeit, fremde CA), bekommt `testpki` die Option oder der Test behält seinen Generator mit Grund im Kommentar.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T4 — Herkunft der Fixtures (R-2339)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/smart_test.go, apps/agent/internal/monitor/plugins_test.go, apps/agent/internal/monitor/system_windows_test.go, apps/agent/internal/probe/app_pve_test.go, apps/agent/internal/probe/winviews_test.go, apps/agent/internal/monitor/w32tm_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @30143233e 2026-12-25T11:16:21+01:00
Review: approve (.ah-out/review/klein-tests-agent-7/T4.verdict.json)
Änderung: Jede dieser Fixtures bekommt eine Zeile `Fixture:` mit Herkunft (Mitschnitt mit Werkzeugversion, oder von Hand nach welcher Doku). Nichts wird als Mitschnitt bezeichnet, was keiner ist.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Kommentare)

### T5 — Naht und Test für `winUpdates` (R-2340)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/winviews_windows.go, apps/agent/internal/probe/winupdates_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @89189a2d8 2026-12-25T11:32:36+01:00
Review: approve (.ah-out/review/klein-tests-agent-7/T5.verdict.json)
Änderung: `winUpdates` liest über die Paket-Variable `wuaReader = wuaRead`. Neue Windows-Testdatei (SPDX-Header): Werte aus dem Leser, verpackter Fehler, aufgefangene Panik, ein hängender Leser endet am Kontext und wird nicht doppelt gestartet, sein spätes Ergebnis beantwortet die nächste Sonde. Der Test läuft im Windows-Job der PR-CI.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (interne Naht)

## Entscheidungen
- 2026-12-25: T2 — Fristen, deren Ende der Test prüft, bleiben unter 30 s und sagen es im Kommentar (orphan 5 s, TLS-Stille 1,8 s); der Puffer liegt in den Schranken danach.
