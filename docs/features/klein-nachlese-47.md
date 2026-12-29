# klein-nachlese-47: Nits aus vier Abschlussprüfungen

Roadmap R-2646, R-2647, R-2657, R-2658.

## Problem je Zeile
- R-2646/R-2647: `TestResourcesNameTheTopProcessesUnderLoad` liest Platten und Sensoren des Testrechners; drei
  Kommentare in Agent-Tests sind schlecht umbrochen.
- R-2657: `diagnostics_test.sh` sucht in `docker-compose.yml` nur `${NAME…}`. Ein Geheimnis, das nur über
  `secrets: … environment: NAME` genannt wird, fällt durch.
- R-2658: Nach dem Löschen der Mockups nennen ein Docstring und zwei Sätze in ADR 0004 sie noch als vorhanden.

## Doku-Impact
Nur ADR 0004 (zwei Sätze ins Präteritum). Kein Verhalten ändert sich, kein CHANGELOG-Eintrag.

## Risiken
Keine für Nutzer: Tests, Kommentare und ADR.
