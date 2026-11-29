# klein-nachlese-28 — Nachlese klein-doku-12 (R-1844)

## Problem
Zwei Pruefer-Hinweise (Stellen am Stand von origin/main frisch geprueft):
- `apps/server/tests/test_ci_workflow.py:955` (`_curl_calls`): der Download-Test verbindet nur Zeilenfortsetzungen. Zwei curl-Aufrufe in einer Zeile (`curl a && curl b`, `;`, `|`) zaehlen als ein Aufruf, der zweite erbt die Flags des ersten und kann ohne `--retry` durchrutschen.
- `apps/server/app/core/config.py:164`: eine Kommentarzeile ist 115 Zeichen lang, die Nachbarzeilen brechen bei etwa 80.

## Ziel & Nicht-Ziele
`_curl_calls` trennt eine Zeile an `&&`, `||`, `;` und `|` und prueft jeden curl-Aufruf einzeln; der Selbsttest bekommt einen Fall mit zweitem, nacktem curl hinter `&&`. Der Kommentar in `config.py` wird umbrochen. Kein Laufzeitverhalten aendert sich; die echten Workflows muessen den strengeren Test weiter bestehen.

## Betroffene Dateien
`apps/server/tests/test_ci_workflow.py`, `apps/server/app/core/config.py`, `changelog.d/klein-nachlese-28.md`.

## Doku-Impact
Keine ausser dem Changelog-Fragment.

## Risiken & Rollback
Test und Kommentar. Findet der strengere Test einen echten Aufruf ohne Flags in `ci.yml` oder `release.yml`, ist das ein Fund fuer eine eigene Zeile (Workflows aendert die Klein-Session nicht). Revert je Task.

## Offene Fragen
Keine.
