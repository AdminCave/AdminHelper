<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-intermediate-pin — Task-Ledger
Status: erledigt · Branch: feature/arch-intermediate-pin · Review: am Ende
Spec: docs/features/arch-intermediate-pin.md (Roadmap R-1055)
Heavy: none — bei der Empfehlung nur Doku (ADR 0001), kein Code-, Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — ADR 0001: Intermediate-Anker verworfen (R-1055), Blast-Radius-Aussage ans Runbook angleichen  [x]
Komponente: scripts · Dateien: docs/adr/0001-unified-pki-and-secure-deployment.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @288c0020e 2026-11-30T12:53:56+01:00
Review: am Ende (Branch-Review)
Änderung: Neuer Abschnitt in §3.3 „Intermediate-Anker (R-1055, 2026-11-30) — verworfen“: Kurzfassung der Bewertung aus der Spec (kein kürzeres Fenster als die Root-Erneuerung am selben Tag, Browser/apt/`--ca-fp` hängen an der Root, B/D machen jede Rotation zweiphasig, B bricht apt 3.0, C nur als eigene Zeile). D1 (Tabelle) und der Blast-Radius-Satz in §4 so, wie es das Runbook beschreibt: für die Server folgt das Vertrauen dem Scope, Agent, Desktop, apt und Browser verankern an der Root, ganz geschlossen ist ein Leck erst mit der Root-Erneuerung.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende

## Entscheidungen
- 2026-11-30 (Session): Bewertung von R-1055 gegen den Stand mit R-1021 und R-1054, unabhängig gegengeprüft vom `advisor` (Opus, xhigh; Go-, webpki-, frp- und apt-Verhalten aus Quelle und lokaler Probe). Empfehlung A, nicht bauen; Begründung und Varianten in der Spec, „Bewertung“ und „Trade-offs & Alternativen“.
- Kevin 2026-11-30: R-1055 nicht bauen, die Bewertung in ADR 0001 festhalten (Design-Gate, Option „Nicht bauen + ADR“). Das Restrisiko bleibt das mit R-1021 hingenommene.
