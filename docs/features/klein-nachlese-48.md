# klein-nachlese-48 — Redaktionsregel und Test-Reste

Roadmap R-0760, R-2681, R-2683.

## Problem
- **R-0760:** Die Diagnose-Berichte von Agent und Desktop maskieren `ah_…`. Kein Token dieses Projekts beginnt so
  (API-Schlüssel sind `token_urlsafe(32)` ohne Präfix). Das einzige Präfix-Format ist `adminhelper_prov_…`
  (Provisioning), das `scripts/diagnostics.sh` schon maskiert.
- **R-2681:** Reste in den Desktop-Tests: ein zu enger Kommentar und eine zu enge Ableitung im Fenster-Test,
  doppelte Aufräum-Typen, überflüssige `remove_dir_all`.
- **R-2683:** Der Doku-Satz zu neuen lokalen Ports nennt nur die übrigen Workspaces; der `thread_local`-Test zählt
  Makroaufrufe, nicht Zustände.

## Ziel & Nicht-Ziele
Die tote Regel wird durch die für `adminhelper_prov_` ersetzt. Kein neues Redaktionsverfahren.
`port_registry.rs` bleibt liegen (ein offener Branch ändert die Datei). Die Spec eines gemergten Zugs wird nicht
nachträglich geändert.

## Doku-Impact
`docs/developer/desktop.html` (DE+EN), ein Satz. `changelog.d/klein-nachlese-48.md`.

## Risiken & Rollback
Redaktion nur ergänzt, was zuvor durchging; je Task ein Commit, einzeln revertierbar.
