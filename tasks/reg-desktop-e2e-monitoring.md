# REG desktop_e2e_monitoring — Task-Ledger
Status: erledigt · Branch: feature/reg-desktop-e2e-monitoring · Review: am Ende
Spec: docs/features/reg-desktop-e2e-monitoring.md (Roadmap R-2520)
Heavy: linux-full — Desktop-Journey; Beweis vor dem Merge mit `--step desktop_e2e_monitoring` (REG aus dem Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Monitoring-Spec bestätigt die Rückfrage beim Entfernen der Vorlage  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-check.live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @3ddcba0c0 2026-12-15T08:21:22+01:00
Review: am Ende (Branch-Review)
Änderung: R-2520: nach dem Klick auf `.tpl-remove` auf die Frage in `.confirm-layer` warten, ihren Text mit dem Vorlagennamen prüfen und mit `.btn.danger` bestätigen; danach wie bisher das Verschwinden der Checks abwarten.
Beweis: weekly 2026-12-15 retry-desktop_e2e_monitoring-1.log: Error: row "Agent Heartbeat" never disappeared (monitoring-check.live.js:159) · Dedup-Key: REG:desktop:e2e:desktop_e2e_monitoring · HEAD: 7d9ad4f6a
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (Test-Spec)

### T2 — Fristen der neuen Wartestellen auf 30 s, Spec ohne Lab-Kennung  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/monitoring-check.live.js, docs/features/reg-desktop-e2e-monitoring.md
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @23a8ce7f5 2026-12-15T08:56:21+01:00
Review: am Ende (Branch-Review)
Änderung: Aus der Abschlussprüfung: die beiden Wartestellen aus T1 auf die Konstante `WAIT = 30000` (Untergrenze aus testing.md) samt `timeoutMsg`; die Spec nennt keine Box-Kennung mehr.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (Test-Spec)

## Entscheidungen
- Beweis vor dem Merge (Heavy, REG): `iter.sh --step desktop_e2e_monitoring` auf einer Box der Lane über ed2fd6d8f, 2026-12-15: `desktop_e2e_monitoring: 18 passed, 0 failed`, `run.sh[all]: 1 passed, 0 failed, 0 skipped, 0 test-skips, 0 reruns`.
- T2 (Abschlussprüfung): nur längere Fristen und Meldetexte, die Ablauflogik bleibt; der `--step`-Beweis über ed2fd6d8f gilt daher weiter, kein zweiter VM-Lauf.
