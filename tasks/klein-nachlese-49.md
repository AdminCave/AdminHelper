# Nachlese 49 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-49 · Review: pro Task
Spec: docs/features/klein-nachlese-49.md (Roadmap R-2666, R-2655, R-2654, R-2667)
Heavy: linux-full — Desktop-UI (Ausnahme-Dialog), Kommentar in docker-compose.yml; Journeys im Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server-Test: Mute-Zeitpunkte erst beim Lauf bilden (R-2666)  [x]
Komponente: server · Dateien: apps/server/tests/test_notification_incident_api.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_notification_incident_api.py) @dbf69bb55 2026-12-30T11:45:35+01:00
Review: approve (.ah-out/review/klein-nachlese-49/T1.verdict.json)
Änderung: `test_a_mute_lies_in_the_next_seven_days` parametrisiert Abstände statt fertiger Zeitpunkte und bildet `until` im Test.
Beweis: volle Server-Suite kern-server-26 2026-12-30: 1 failed (beyond-7-days), 5162 passed, 2 skipped in 3758 s; Datei einzeln 35 passed.
Dedup-Key: bug:server:test_notification_incident_api.py:test_a_mute_lies_in_the_next_seven_days
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_notification_incident_api.py
Doku: keine (nur Test)

### T2 — Ausnahme-Dialog: enge Geltungen zählen aus den Objekten des Servers (R-2655)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, changelog.d/klein-nachlese-49.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/monitoring/ExceptionDialog.test.ts) @77f1982c9 2026-12-30T11:57:01+01:00
Review: approve (.ah-out/review/klein-nachlese-49/T2.verdict.json)
Änderung: `nearObjects` nimmt die Objekte des Servers vor der Gesamtliste; was eine weite Geltung betrifft (auch „entfällt“ beim Ändern), zählt weiter aus der Gesamtliste. Test: Gesamtliste ohne Objekte des Servers, enge Geltungen behalten ihre Zahl.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/ExceptionDialog.test.ts
Doku: changelog.d/klein-nachlese-49.md

### T3 — Kommentare: neuer Ort der frps-Funktionen (R-2654)  [x]
Komponente: scripts · Dateien: docker-compose.yml, scripts/tests/box_serverbox.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @e9e03bad2 2026-12-30T12:07:46+01:00
Review: approve (.ah-out/review/klein-nachlese-49/T3.verdict.json)
Änderung: `TOP_KEYS` steht in `frps-supervisor.sh` (geprüft in `frps-supervisor/copy.sh`), `start_frps`/`check_frps` in `frps-supervisor/process.sh`. Nur Kommentare.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: keine (nur Kommentare)

### T4 — Zwei Spec-Sätze berichtigen (R-2655, R-2667)  [x]
Komponente: scripts · Dateien: docs/features/kern-desktopui-9.md, docs/features/kern-deps-14.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @5268abea6 2026-12-30T12:13:03+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Nachfiltern macht nur der Verbindungs-Tab (die Tunnel-Route kennt den Parameter schon länger); „nur Linux betroffen“ gilt für die Schwachstellen, nicht für das Lockfile.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Task-Review: am Ende
Doku: keine (nur Specs)
