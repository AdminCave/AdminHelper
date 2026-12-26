# klein-nachlese-40 — CI- und Test-Nits (Roadmap R-2627, R-2621, R-2623, R-2625)

## Problem
- R-2627: ein einzelnes 502 der Image-Registry macht einen `ci.yml`-Lauf rot (Lauf 51886062742, Job `ca-issuer image`).
- R-2621: `nightly.yml` hat keine `concurrency`-Gruppe; `pg-*.sh` verspricht mehr, als der Job fährt (nur
  `pg-backup.sh`); ein Job-Kommentar und zwei Skript-Tests sind ungenau.
- R-2623: eine Zeitschranke im Hook-Test misst den Worker-Start mit und kann unter Last rot werden.
- R-2625: `update_check` liest `running` erst nach dem Commit.

## Ziel & Nicht-Ziele
Die vier Zeilen beheben. Keine Wiederholung für Tests selbst, nur für das Holen und Bauen von Images.

## Trade-off
Der Image-Build wird als zweiter Schritt wiederholt, wenn der erste scheitert. Ein echter Dockerfile-Fehler
scheitert dann zweimal und bleibt rot; das kostet Laufzeit nur im roten Fall.

## Doku
`docs/developer/cicd.html` und `docs/en/developer/cicd.html` (Auslöser von `nightly.yml`).

## Risiken & Rollback
Ein Commit je Task, einzeln zurücknehmbar. Workflow-Änderungen beweist erst die PR-CI.
