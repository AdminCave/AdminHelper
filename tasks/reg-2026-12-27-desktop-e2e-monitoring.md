<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Regression desktop_e2e_monitoring (2026-12-27) — Task-Ledger
Status: erledigt · Branch: feature/reg-2026-12-27-desktop-e2e-monitoring · Review: am Ende
Spec: Roadmap R-2640 (Quelle: Sammellauf 2026-12-27-0130)
Heavy: linux-full — der Schritt ist im Sammellauf rot; der Fix beweist sich vor dem Merge auf einer Box (`bash scripts/tests/run.sh all --strict --step "desktop_e2e_monitoring"`)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Semantik: apps/monitoring/app/routers/checks.py:382 — „the values of a probe stay in its details; only the status timeline is drawn.“ (`CHECK_TYPE_METRICS["probe"] = []`, seit 682f8b2ec). docs/admin/monitoring.html:373 sagt dagegen für jeden Check „die Kennzahlen des Checks über die Zeit“: die Doku ist an der Stelle ungenau und wird in T1 richtiggestellt.

## Befund
- Verursacher: 69e9fe049 (klein-nachlese-38 T4, PR #893). Die Live-Spec wartet seither im Diagramm des übernommenen Port-Funds auf `.mon-chart-container .uplot`. Der Fund wird ein Check der Art `probe`; für ihn liefert `GET /checks/{id}/metrics` nie Messreihen, `MonChart` zeigt also „No data“ statt einer Kurve. Der Screenshot des Fehlschlags zeigt genau das, darunter den Statusbalken mit dem grünen Abschnitt der letzten Minute.
- Die übrigen roten Specs des Schritts (objects, exceptions, cross) sind Folgen: die Spec bricht vor dem Teil ab, der die Checks und den Bericht des Fixture-Servers anlegt, dessen 66 Mounts sie erwarten.
- Kein Produktfehler; am Produktcode ändert sich nichts.

## Entscheidungen
- Kevin 2026-12-29 R-2640: Regression bestätigt, angenommen, fährt einzeln und zuerst.
- 2026-12-29: Die Spec prüft weiter ein Ergebnis im Diagramm, nicht nur `aria-expanded`: sie wartet auf einen gemessenen Abschnitt des Statusbalkens (`.mon-timeline-seg` ohne `.mon-timeline-gap`), das Einzige, was das Diagramm eines Probe-Checks zeichnet.
- 2026-12-29 Beweislauf auf einer Box der Lane, Stand dieses Branches: `run.sh all --strict --step desktop_e2e_monitoring` → `desktop_e2e_monitoring: 19 passed, 0 failed`; `run.sh[all]: 1 passed, 0 failed, 0 skipped, 0 test-skips, 0 reruns`.

## Tasks

### T1 — Live-Spec wartet auf das, was das Diagramm eines Probe-Checks zeichnet  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-server-page.live.js, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @80f0a1377 2026-12-29T11:43:40+01:00
Review: am Ende (Branch-Review)
Änderung: Die Spec wartet nach dem Aufklappen auf einen gemessenen Abschnitt des Statusbalkens statt auf eine Kurve. Die Doku sagt, dass ein Modul-Check im Diagramm nur den Statusbalken hat und seine Werte unter Kennzahlen stehen.
Beweis: main@91e4c38b3370f49a4a57e22621aa053b6f438ecf · `bash scripts/tests/run.sh all --strict --step "desktop_e2e_monitoring"` → rot mit `Error: the chart of the module has no values` (erste Box 3x, frische Zweit-VM), grün auf `386c4accde9721c6466af4a7d4c1562f79f909de`
Dedup-Key: reg:desktop-e2e-monitoring
HEAD: 91e4c38b3370f49a4a57e22621aa053b6f438ecf
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: docs/admin/monitoring.html DE+EN
