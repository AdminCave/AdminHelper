<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-3 — Testcode-Audit Agent, Teil 1 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-agent-3 · Review: pro Task
Spec: docs/features/klein-tests-agent-3.md (Roadmap R-2258, R-2326, R-2327, R-2329, R-2330, R-2401, R-2404, R-2405)
Heavy: none — nur Go-Testcode in apps/agent, kein Stack-, Gateway-, PKI-Produkt- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — enroll-Tests: echte Issuer-Antworten über `testpki` (R-2258)  [x]
Komponente: agent · Dateien: apps/agent/internal/testpki/testpki.go, apps/agent/internal/enroll/enroll_test.go, apps/agent/internal/enroll/renew_test.go, apps/agent/internal/enroll/enroll_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @f92cf2186 2026-12-09T19:17:06+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-01 · apps/agent/internal/enroll/renew_test.go:204 · Dedup-Key: bug:agent:renew_test.go:testaudit-2026-12-09-tga-01
Änderung: Neues Test-Paket `internal/testpki` (SPDX; importiert `enroll` nicht): CA, Zwischen-CA und `Issue(t, csrOrPublicKey)` liefern Blatt, Fullchain und Chain als echtes PEM zum Schlüssel der Anfrage. Alle Issuer-Fakes und von Hand gebauten `IssueResponse` in `enroll` nutzen es; die Positivtests prüfen die Eigenschaft statt des Texts (`tls.LoadX509KeyPair(CertPath, KeyPath)` gelingt, `Renew`/`Store` tauschen die Identität, unterscheidbare Antworten über zwei Aufrufe). Keine Prüfung, die nur mit einem Produktfix grün würde. `enroll_windows_test.go` baut nur unter Windows und wird in `agent-windows` verifiziert.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/enroll/... ./internal/testpki/...
Doku: keine (nur Tests)

### T2 — provision-Tests: echte Issuer-Antworten (R-2258)  [x]
Komponente: agent · Dateien: apps/agent/internal/provision/provision_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @adbf90aa4 2026-12-09T19:19:25+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-01 · apps/agent/internal/provision/provision_test.go:420,475,503,611,737,787
Änderung: Die sechs Issuer-Fakes antworten mit `testpki`-PEM; der von Hand geschriebene Blatt-Ersatz über „fullchain“ (`provisionedOnce`) entfällt, die Zusicherung an Zeile 787 prüft die Eigenschaft (Identität lädt) statt des Platzhaltertexts.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/provision/...
Doku: keine (nur Tests)
Abhängt von: T1

### T3 — selfupdate: `Fetch`-Ablehnungstests mit Ursache (R-2326)  [x]
Komponente: agent · Dateien: apps/agent/internal/selfupdate/fetch_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4ebc7ccc3 2026-12-09T19:21:02+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-04 · apps/agent/internal/selfupdate/fetch_test.go:128 · Dedup-Key: ref:agent:fetch_test.go:testaudit-2026-12-09-tga-04
Änderung: Der Repo-Helfer kann ein einzelnes 404 ausdrücken, damit `TestFetchMissingSignature` nur die Signatur vermisst; die Ablehnungsfälle prüfen ihre Ursache (Fehlertext oder Sentinel); „oversized file“ hält die Größengrenze fest (an einer gültig gehashten Datei); `SHA256SUMS.othercomment.minisig` wird einmal positiv gegen den erwarteten Kommentar geprüft; `VERSION` über 64 Bytes hat einen Fall. Gegenprobe: ein Revert der Größenprüfung in `fetch.go` macht den Fall rot (Probe-Worktree, nicht im Commit).
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/selfupdate/...
Doku: keine (nur Tests)

### T4 — Fristen auf 30 s, Rückgabevertrag von `runOnce` (R-2329, R-2330)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/run_test.go, apps/agent/internal/enroll/renew_test.go, apps/agent/internal/enroll/lock_test.go, apps/agent/internal/frpc/sync_flow_test.go, apps/agent/internal/frpc/lock_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @a5b9fdd68 2026-12-09T19:49:15+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-08/TGA-09 · apps/agent/cmd/adminhelper-agent/run_test.go:180,192 · Dedup-Key: ref:agent:run_test.go:testaudit-2026-12-09-tga-08, ref:agent:run_test.go:testaudit-2026-12-09-tga-09
Änderung: Wartestellen mit 1–10 s Obergrenze auf mindestens 30 s (R-2329: `run_test.go:183, 201, 230, 232, 275, 277, 279`, `renew_test.go:312, 690`, `lock_test.go:143` (enroll), `sync_flow_test.go:335`, `lock_test.go:112` (frpc)); der 100-ms-Zeitvergleich (`run_test.go:192`) rechnet gegen einen in der Goroutine genommenen Zeitpunkt; Tests, die die Frist selbst prüfen, behalten sie mit Kommentar. Die zwölf Stellen aus R-2027 bleiben bei `kern-agent-36`. R-2330: Tabelle über `setRunPhases` für den Rückgabewert von `runOnce` (Sync dauerhaft, Push dauerhaft, beide vorübergehend, Sync dauerhaft und Push läuft trotzdem). Zeilen vor dem Edit frisch greppen. Dauerlauf nach `.claude/rules/testing.md` (`-count=50`) für die geänderten Tests.
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/... ./internal/enroll/... ./internal/frpc/...
Doku: keine (nur Tests)
Abhängt von: T1

### T5 — deb-Skripte: Zustandstests und Pfadwächter (R-2327, R-2401)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/packaging_deb_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @db04d2a79 2026-12-09T19:51:30+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-05/TGA-06 · apps/agent/cmd/adminhelper-agent/packaging_deb_test.go:21,40 · Dedup-Key: ref:agent:packaging_deb_test.go:testaudit-2026-12-09-tga-05, ref:agent:packaging_deb_test.go:testaudit-2026-12-09-tga-06
Änderung: Dieselben Schritte laufen zusätzlich im Zustandsmodus (systemd „oben“, Host mit laufendem Timer und `frpc`): nach Installation mit und ohne `frpc.toml` stehen Timer (und `frpc`) aktiv und enabled bzw. nur der Timer; nach `remove` beide gestoppt und disabled; `purge` räumt die Verzeichnisse. Ein Wächter wie in `packaging_pkg_test.go` bricht ab, wenn eine Skriptzeile einen absoluten Pfad nennt, den der Test nicht umlenkt (Ausnahmen `#!/bin/sh`, `/dev/null`), mit Selbsttest an einer Zeile `rm -rf /var/lib/x`. Der Aufruftest zu AGT-02 (`prerm upgrade` stoppt `frpc.service` nicht) bleibt bei R-2021 in `kern-agent-36`.
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/... -run DEB
Doku: keine (nur Tests)

### T6 — frpc-Tests: RFC-5737-Adresse statt `1.2.3.4` (R-2404)  [x]
Komponente: agent · Dateien: apps/agent/internal/frpc/sync_flow_test.go, apps/agent/internal/frpc/apply_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @420a8268a 2026-12-09T19:53:06+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-15 · apps/agent/internal/frpc/sync_flow_test.go:109 · Dedup-Key: ref:agent:sync_flow_test.go:testaudit-2026-12-09-tga-15
Änderung: Alle 15 Treffer von `1.2.3.4` in den zwei Dateien werden `192.0.2.4`; die Hashes im Test werden berechnet, nichts Festes zieht nach.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/frpc/...
Doku: keine (nur Tests)
Abhängt von: T4

### T7 — Fuzz-Tests für drei Parser (R-2405)  [x]
Komponente: agent · Dateien: apps/agent/internal/frpc/servertoml_fuzz_test.go, apps/agent/internal/selfupdate/verify_fuzz_test.go, apps/agent/internal/frpspolicy/handler_fuzz_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @0d845e825 2026-12-09T20:00:41+01:00
Review: approve (.ah-out/review/klein-tests-agent-3/T7.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TGA-16 · apps/agent/internal/frpc/servertoml.go:86 · Dedup-Key: ref:agent:servertoml.go:testaudit-2026-12-09-tga-16
Änderung: Drei neue Dateien (SPDX) mit `Fuzz…`-Funktionen und den vorhandenen Fixtures als Seed: `checkServerConfig`/`withFrpsTLSName` (keine Panik; angenommen ⇒ jede Zeile hat die Generatorform; die Umschreibung ändert nur die TLS-Zeile), `Verify`/`parseSums`/`ParseVersion` (keine Panik, nie `nil` bei fremden Daten), Login-Handler und `Parse` des frps-Plugins (keine Panik, Schlüssel nie in der Antwort). In der PR-CI laufen sie als normale Tests über den Seed-Korpus; ein Fuzz-Fund wird eine Roadmap-Zeile, kein Fix hier. Nach dem Bau einmal `go test -fuzz=… -fuzztime=30s` je Ziel lokal, Ergebnis in den Commit-Body.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/frpc/... ./internal/selfupdate/... ./internal/frpspolicy/...
Doku: keine (nur Tests)
Abhängt von: T3, T6

## Entscheidungen
- T4: Die 2-s-Obergrenzen in `renew_test.go` (Renew endet mit ctx) und `sync_flow_test.go` (Sync endet mit ctx) bleiben bei 2 s mit Kommentar: sie unterscheiden das ctx-Ende vom 30-s-Client-Timeout (`testing.md`, Tests der Frist selbst).
- T5: Das `Verify:` nannte `-run 'DEB'`; task-close reicht die Anführungszeichen wörtlich an go weiter (Filter ohne Treffer, rot), daher `-run DEB`.
