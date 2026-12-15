<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-20 — Harness: `iter.sh` sagt bei `AH_NO_SYNC=1`, dass der alte Stand der Box lief

Roadmap: R-2426 (REF). Die übrigen Zeilen des Zugs (R-2276, R-2277, R-2384, R-2424, R-2425, R-2429, R-2430)
überlappen offene Branches (`feature/ci-31`: `scripts/tests/run.sh`; `feature/klein-tests-skripte-2`:
`scripts/tests/vm_wrappers_test.sh`, `scripts/tests/ledger_test.sh`) und fahren in `kern-harness-21`.

## Problem / Motivation
`scripts/vm/iter.sh` lässt unter `AH_NO_SYNC=1` das `--sync` weg (`iter.sh:94`): die Box fährt den zuletzt
synchronisierten Baum, nicht den Checkout. Die Erfolgszeilen (`iter.sh:149`, `:168`, `:240`) melden trotzdem nur
„green“. Wer `AH_NO_SYNC=1` für eine Wiederholung setzt und vergisst, dass seither etwas geändert wurde, liest ein
Grün für Code, der nie lief. Evidenz bekommt der Lauf schon heute keine (`iter.sh:77-81`), die Konsolenzeile aber
sagt es nicht.

## Ziel & Nicht-Ziele
- Ziel: jede Erfolgszeile von `iter.sh` trägt unter `AH_NO_SYNC=1` den Zusatz, dass der Stand der Box lief, nicht
  der Checkout.
- Nicht-Ziele: `AH_NO_SYNC` abschaffen oder den Stand der Box mit dem Checkout vergleichen (der Hash des Box-Baums
  ist ohne Sync nicht bekannt; `heavy.sh` nutzt die Wiederholung bewusst für Wackler).

## Betroffene Komponenten & Dateien
`scripts/vm/iter.sh`, `scripts/tests/iter_flags_test.sh`. Komponente `scripts`.

## Datenmodell / API / Migrationen
Keine. `heavy.sh` wertet die Erfolgszeilen nicht aus (nur Exit-Code und `last.out.log`).

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
Ein Zusatz in derselben Zeile statt einer eigenen Warnzeile: Die Warnung steht dort, wo man das Grün liest.

## Risiken & Rollback
Gering; Revert.

## Doku-Impact
Keine (Konsolenausgabe eines Entwicklerwerkzeugs; `AH_NO_SYNC` ist in `DEVELOPMENT.md` und `cicd.html` mit seiner
Wirkung beschrieben, die sich nicht ändert).

## Offene Fragen
Keine.
