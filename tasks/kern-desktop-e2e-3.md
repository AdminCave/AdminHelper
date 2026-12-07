# kern-desktop-e2e-3 — Desktop-E2E: Objektzeile in ihrer Gruppe suchen — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-e2e-3 · Review: am Ende
Spec: Roadmap R-1936
Heavy: linux-full — Desktop-Journey; Beweis per --step desktop_e2e_monitoring vor dem Merge (Fix des roten Sammellauf-Schritts)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — findRow sucht die Zeile innerhalb der Gruppe (R-1936)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-exceptions.live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped @25975a0af 2026-12-07T15:13:50+01:00
Review: am Ende (Branch-Review)
Änderung: rowOf/findRow fragen `button.row[data-key]` unter `details.group[data-kind]` ab statt seitenweit; ein Objekt mit Problem steht auch unter Probleme, dann trifft der seitenweite Selektor zwei Zeilen und strictSelectors bricht ab.
Beweis: Sammellauf 2026-12-07-0130 (fail, 3x rot), retry-desktop_e2e_monitoring-1.log: strict mode violation resolved to 2 elements, monitoring-exceptions.live.js:126 findRow
Dedup-Key: bug:desktop-e2e:monitoring-exceptions.live.js:findRow
HEAD: 3048f2758
Semantik: docs/admin/monitoring.html, Abschnitt Server-Seite: „Probleme: die Objekte mit warning, critical oder unknown, das schlimmste oben“ und „Objekte: alle Objekte nach Art gruppiert“ — ein Objekt mit Problem steht in beiden Listen.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (nur Testcode)

## Entscheidungen
