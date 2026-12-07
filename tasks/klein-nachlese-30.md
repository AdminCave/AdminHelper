<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-30 — Nachlese arch-monitoring-neu-p2/-p2b (R-1906, R-1893, R-1895) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-30 · Review: pro Task
Spec: docs/features/klein-nachlese-30.md (Roadmap R-1906, R-1893, R-1895)
Heavy: none — Kommentare, Tests, Doku und UI-Zustandslogik ohne Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Monitoring: Kommentare, Docstrings, zwei Testlücken (R-1906, R-1893)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/tag_sync.py, apps/monitoring/app/exception_scope.py, apps/monitoring/tests/test_alerter.py, apps/monitoring/tests/test_objects_api.py, apps/monitoring/tests/test_smart_checker.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @c10b5bc2f 2026-12-07T11:40:23+01:00
Review: approve (.ah-out/review/klein-nachlese-30/T1.verdict.json)
Änderung: Kommentar in `tag_sync.py:187` auf das beschränken, was gilt; Docstring-Zeilen `objects.py:116` und `exception_scope.py:232` auf ≤ 100 Zeichen umbrechen, Umbruch im Docstring `test_alerter.py:1366` vereinheitlichen; `test_objects_api.py:629` deckt die NULL-Spalte direkt ab (eigener Fall statt parametrize-ID `no-values`); `test_smart_checker.py:970` bekommt einen Fall mit gebrochener Schwelle bei der Temperatur.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_objects_api.py tests/test_smart_checker.py tests/test_alerter.py
Doku: keine (Kommentare und Tests)

### T2 — Desktop-UI: Modell, Store, Test (R-1906, R-1893)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/monitorObjects.ts, apps/desktop/ui/src/lib/models/monitorObjects.test.ts, apps/desktop/ui/src/lib/stores/monitorObjects.ts, apps/desktop/ui/src/lib/stores/monitorObjects.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a9754fe5e 2026-12-07T11:50:42+01:00
Review: approve (.ah-out/review/klein-nachlese-30/T2.verdict.json)
Änderung: `ruleKey` nimmt `||` wie der Server (Test mit Schlüssel `''`); `load()` ohne Session lässt `loading` nicht stehen; die Datumserwartung in `monitorObjects.test.ts:460` hängt nicht an der lokalen Zeitzone.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/monitorObjects.test.ts src/lib/stores
Doku: keine (interne UI-Logik)

### T3 — Desktop-UI: veraltete Antworten von loadExceptions (R-1906)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonitoringHidden.svelte, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.svelte, apps/desktop/ui/src/components/monitoring/MonitoringHidden.test.ts, apps/desktop/ui/src/components/monitoring/objects/ObjectDrawer.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @ec9861f50 2026-12-07T12:02:32+01:00
Review: approve (.ah-out/review/klein-nachlese-30/T3.verdict.json)
Änderung: `loadExceptions` verwirft die Antwort einer früheren Anfrage, wenn eine spätere schon gestartet ist (Zähler); je ein Test mit zwei überholenden Antworten (rot zuerst).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring/MonitoringHidden.test.ts src/components/monitoring/objects/ObjectDrawer.test.ts
Doku: keine (interne UI-Logik)

### T4 — Desktop-UI: selected, navOpen, Escape-Reihenfolge (R-1893)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.svelte, apps/desktop/ui/src/components/monitoring/MonitoringOverview.svelte, apps/desktop/ui/src/components/monitoring/MonitoringOverview.test.ts, apps/desktop/ui/src/components/monitoring/objects/ServerObjectsPage.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @a8c72e7f3 2026-12-07T12:23:05+01:00
Review: approve (.ah-out/review/klein-nachlese-30/T4.verdict.json)
Änderung: `selected` wird gelöscht, wenn das Objekt verschwindet (kehrt es zurück, öffnet die Schublade nicht von selbst); `navOpen` schließt beim Verbreitern über 760 px; neuer Test für Escape (Liste vor Schublade).
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/monitoring
Doku: keine (interne UI-Logik)

### T5 — Doku: Spec p2b und Entwickler-Doku Monitoring (R-1906, R-1895)  [x]
Komponente: scripts · Dateien: docs/features/arch-monitoring-neu-p2b.md, docs/developer/monitoring.html, docs/en/developer/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @a9e0e4952 2026-12-07T12:27:51+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Spec nennt `cond_check_id` (Spalte, Downgrade entfernt sie mit den übrigen) und `condition {checkId, objectKey, field, value}`; der Satz zur nicht bewerteten Kennzahl wird DE+EN auf den Fall `free` bei `mount` (trägt `warn`, `below`, ohne Status) berichtigt.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html
Task-Review: am Ende

### T6 — Doku: Downgrade-Folgen in der Spec, Changelog-Fragment (R-1906, R-1893)  [x]
Komponente: scripts · Dateien: docs/features/arch-monitoring-neu-p2b.md, changelog.d/klein-nachlese-30.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @e8bd69aa8 2026-12-07T12:45:31+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Aus der Abschlussprüfung: die Spec sagt bei Datenmodell und Risiken, dass der Downgrade die Ausnahmen löscht, die die Fassung davor falsch läse (Verweis auf die Entwickler-Doku); `changelog.d/klein-nachlese-30.md` nennt die drei sichtbaren UI-Fixes.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/klein-nachlese-30.md
Task-Review: am Ende

## Entscheidungen
- T1: Das Nit `objects.py:116` (Docstring-Zeile 111 Zeichen) trifft auf main keine Zeile über 100 Zeichen mehr; die Datei bleibt unverändert und ist aus `Dateien:` genommen.
