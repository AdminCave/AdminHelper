# REG: desktop_e2e_monitoring rot seit der Rückfrage beim Entfernen einer Vorlage

Roadmap: R-2520 (Wochenlauf 2026-12-15, `desktop_e2e_monitoring` 3x rot, Kandidat unbestätigt).

## Problem

- **Spec:** `apps/desktop/e2e/test/specs/monitoring-check.live.js:153` klickt `.tpl-remove` und wartet danach, dass
  die Zeilen „Agent Heartbeat“ und „System Resources“ verschwinden. Seit #806 (kern-desktopui-1, Merge 6c426ac11)
  fragt `infra/tabs/MonitoringTab.svelte:151` vorher per `confirmDialog` nach. Die Spec bestätigt die Frage nicht,
  die Zuweisung bleibt, und `waitForRow(…, false)` läuft ab („row "Agent Heartbeat" never disappeared“).
- **Beleg:** Der Wochenlauf 2026-12-14 (main@e5ecaada7, ohne #806) war grün, der vom 2026-12-15 (main@7d9ad4f6a,
  mit #806) ist rot; die Retry-Logs zeigen denselben Fehler in Zeile 159 der Spec.
- **Zweite Box:** Die Bestätigung auf einer zweiten Box der Lane scheiterte vor dem Test am Build: `tauri-build` fand
  `binaries/frpc-x86_64-unknown-linux-gnu` nicht (build.rs:91). Das ist ein Fehler der Bestätigungs-Stufe des
  Wochenlaufs (Sidecar auf einer wiederverwendeten Box), nicht des Produkts; er wird eine eigene Roadmap-Zeile
  (Harness-Pfad, Kevins Wort).

## Ziel und Nicht-Ziele

- Die Spec bestätigt die Rückfrage wie `monitoring-exceptions.live.js:336` (`.confirm-layer .modal-panel
  .btn.danger`) und prüft dabei, dass die Frage kommt.
- Kein Eingriff in die Rückfrage selbst (gewolltes Verhalten aus R-2061/kern-desktopui-1).
- Keine Änderung an der Bestätigungs-Stufe von `heavy.sh`.

## Betroffene Komponenten und Dateien

Nur `apps/desktop/e2e/test/specs/monitoring-check.live.js`.

## Risiken und Rollback

Revert der einen Task. Der Beweis ist ein `--step desktop_e2e_monitoring`-Lauf über den Branch.

## Doku-Impact

Keiner (Test-Spec).
