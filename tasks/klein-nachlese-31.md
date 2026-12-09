<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-31 — Nachlese kern-monitoring-60/-61/-62 (R-1938, R-1939, R-1943, R-1945) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-31 · Review: pro Task
Spec: docs/features/klein-nachlese-31.md (Roadmap R-1938, R-1939, R-1943, R-1945)
Heavy: none — Kommentare, UI-Text, Doku und ein Rennfall im Monitoring-Router ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Desktop-UI: Doc-Kommentare und Text der Regel-Ausnahme (R-1938, R-1943)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @ffc65300b 2026-12-09T18:15:32+01:00
Review: approve (.ah-out/review/klein-nachlese-31/T1.verdict.json)
Änderung: Doc-Kommentar von `MonitorExceptionReviewReason` nennt `condition_gone`; der doppelte JSDoc vor `MonitorCheckRule` wird einer; `monitoring.objects.drawer.ruleExceptions` (DE+EN) ohne „eine Ausnahme nimmt“ („{count} Regel(n) dieses Checks sind per Ausnahme aus der Bewertung genommen“); Test `ObjectDrawer.test.ts:590` zieht nach.
Beweis: reviewer kern-monitoring-60 T5 / kern-monitoring-61 (Zeilen R-1938, R-1943)
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/objects/ObjectDrawer.test.ts src/lib/i18n
Doku: keine (UI-Text und Kommentar)

### T2 — Monitoring: end_exception nur für noch offene Ausnahme (R-1945)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/exceptions.py, apps/monitoring/tests/test_exceptions_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @dc058df1f 2026-12-09T18:17:18+01:00
Review: approve (.ah-out/review/klein-nachlese-31/T2.verdict.json)
Änderung: Das Ende schreibt nur, wenn `ended_at` noch leer ist (bedingtes UPDATE bzw. Prüfung nach dem Sperren der Zeile); sonst 409 wie `_open`. Test zuerst rot: eine Ausnahme, die zwischen `_open` und dem Schreiben vom System beendet wird, behält ihren `ended_reason` und `ended_by`.
Beweis: security kern-monitoring-62 T1 · apps/monitoring/app/routers/exceptions.py:410 · Dedup-Key: REF:monitoring:kern-monitoring-62:nachlese-nits
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py
Doku: keine (Rennfall ohne dokumentierten Einfluss)

### T3 — Doku: review_reason und Dämpfung bei denied/no_credential (R-1939, R-1943)  [x]
Komponente: scripts · Dateien: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/klein-nachlese-31.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @e1723a3b5 2026-12-09T18:24:26+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `review_reason` nennt in der Aufzählung `condition_gone` (Bedingungs-Objekt fehlt, wie `_described` es setzt); die Dämpfung bei Probe-Checks sagt, dass `denied` und `no_credential` keine Messung sind und je Bericht zählen. Fragment umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/klein-nachlese-31.md
Task-Review: am Ende
