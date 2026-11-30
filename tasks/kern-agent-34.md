# kern-agent-34 — Fehlertexte des Agents aus Server-Antworten — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-34 · Review: pro Task
Spec: docs/features/kern-agent-34.md (Roadmap R-1868, R-1869)
Heavy: linux-full — apps/agent (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — ErrorBody ohne das Feld input einer 422-Liste (R-1868)  [x]
Komponente: agent · Dateien: apps/agent/internal/httpclient/httpclient.go, apps/agent/internal/httpclient/transport_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @5ce1ef8d8 2026-11-30T16:49:39+01:00
Review: approve (.ah-out/review/kern-agent-34/T1.verdict.json)
Änderung: `ErrorBody` parst einen JSON-Body mit `detail`-Liste und gibt ihn ohne `input` je Eintrag wieder (Reihenfolge der übrigen Felder egal), dann gekappt wie heute; jeder andere Body unverändert. Tests: 422-Body mit `input` → Text ohne den Wert, mit `msg`/`loc`; Nicht-JSON und `detail` als String unverändert; langer Body gekappt (rot vor dem Fix).
Verify: bash scripts/dev/verify.sh agent --strict
Doku: → T3

### T2 — Kappung an enroll und provision getestet (R-1869)  [x]
Komponente: agent · Dateien: apps/agent/internal/enroll/trust_test.go, apps/agent/internal/provision/provision_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @d3f47eb99 2026-11-30T16:57:54+01:00
Review: approve (.ah-out/review/kern-agent-34/T2.verdict.json)
Änderung: Je ein Test an `trust.go` (Abruf der Trust-Generation) und `callActivate`: eine lange Fehlerantwort ergibt einen gekappten Text mit Marker, eine 422 mit `input` keinen Wert daraus.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Tests)
Abhängt von: T1

### T3 — Doku und Changelog (R-1868)  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-34.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @7ffb7d802 2026-11-30T17:08:35+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Satz zu `ErrorBody` DE+EN nennt das weggelassene Feld `input`; Changelog-Fragment neutral, umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-34.md
Task-Review: am Ende

## Entscheidungen
