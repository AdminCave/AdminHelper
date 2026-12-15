# kern-harness-18 — Haken und Urteile an den geprüften Stand binden

Roadmap: R-2381, R-2382, R-2383, R-2384, R-2385, R-2424 (Testcode-Audit 2026-12-09, THX-03 bis THX-08).
R-2276 und R-2277 (THX-01, THX-02) fahren im Zug `kern-harness-19`: sie ändern `scripts/tests/run.sh`, das
`feature/ci-31` (#819) offen ändert.

## Problem

- **R-2381:** Die Evidenz-Zeile, die `task-close.sh` schreibt (`run.sh[quick] server: 3 passed, 0 failed, 15 skipped`),
  zählt Schritte. Sie nennt weder die Argumente eines engen Laufs (`-- tests/test_x.py`) noch die Test-Skips aus dem
  Artefakt. Ein enger und ein voller Lauf lesen sich gleich.
- **R-2382:** `task-close.sh` datiert das Reviewer-Urteil nur über die mtime: jünger als jede gestagte Datei. Es gibt
  keinen Bezug zum geprüften Inhalt, und der Test deckt nur den Fall „60 s älter“ ab.
- **R-2383:** Eine `Verify:`-Zeile in der dokumentierten `run.sh`-Form (`bash scripts/tests/run.sh <layer> --strict
  --only …`) läuft als `verify.sh`, also als quick, nicht in der genannten Ebene. Ein zweites Kommando nach einer
  Leerzeichenfolge fällt still weg, ebenso Prosa. Beides ist ungetestet.
- **R-2384:** `warm_server` in `scripts/vm/warm.sh` liest den Exit-Code des Box-Laufs (`vm_py run … box_serverbox.sh`)
  nicht. Marker, die vor dem Skriptende stehen, reichen für einen warmen Slot.
- **R-2385:** Kein Test belegt, dass `vm.py run --sync` nach gescheitertem rsync keinen Remote-Lauf startet.
- **R-2424:** Ein `[x]` ist an keine Evidenz aus `task-close.sh` gebunden: `ledger.sh mark-done --evidence` nimmt freien
  Text, `ledger.sh lint` meldet ein `[x]` ohne Evidenz nur als WARN, `review.sh final` prüft die Evidenz nicht.

## Ziel und Nicht-Ziele

Ziele:
- Die Evidenz-Zeile nennt Argumente und Test-Skips.
- Das Task-Urteil trägt den Stand, den der Prüfer gesehen hat. `task-close.sh` vergleicht ihn mit dem Stand, den es
  committet.
- Eine `Verify:`-Zeile, die `task-close.sh` nicht so fahren kann, wie sie dasteht, ist ein Eingabefehler oder steht
  sichtbar in der Ausgabe.
- `warm_server` verlangt Exit 0 des Box-Laufs.
- `review.sh final` lässt nur `[x]` mit einer Evidenz in der Form von `task-close.sh` durch, mit 0 failed.

Nicht-Ziele:
- Keine andere Ebene als quick in `task-close.sh`. Schwere Läufe bleiben `Heavy:`.
- Kein Umbau von `mark-done`, `task-close.sh` bleibt sein einziger Aufrufer im Ablauf.
- CLAUDE.md bleibt unverändert: Die mtime-Prüfung bleibt, die Stand-Prüfung kommt dazu, also stimmt §7 weiter.

## Betroffene Dateien

`scripts/dev/task-close.sh`, `scripts/tests/task_close_test.sh`, `.claude/agents/reviewer.md`, `scripts/dev/ledger.sh`,
`scripts/tests/ledger_test.sh`, `scripts/dev/review.sh`, `scripts/tests/review_scripts_test.sh`, `scripts/vm/warm.sh`,
`scripts/tests/vm_wrappers_test.sh`, `scripts/vm/tests/test_vm.py`, `tasks/README.md`.

## Entwurf

- **Stand im Urteil (R-2382):**
  - Das Task-Urteil bekommt ein Feld `"tree"`: die Ausgabe von `review-snap.sh WT <pfade>`, die der Prüfer ohnehin
    als `<scratch>/<id>.snap` festhält, beim Schreiben des Urteils neu gezogen.
  - `task-close.sh` berechnet denselben Baum über die gestagten Dateien ohne das Ledger und verlangt Gleichheit.
    Fehlt das Feld oder weicht der Baum ab, endet es mit Exit 3, wie bei einem veralteten Urteil.
  - Die Gleichheit hält, solange der Prüfer jede geänderte Datei der Task in seinen Pfaden hatte. Eine unveränderte
    Datei in `Dateien:` ändert den Baum nicht.
- **Evidenz (R-2381):** Aus dem Artefakt kommen `test_skips` als Zahl und die Argumente in Klammern:
  `run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_x.py) @sha datum`.
- **Verify-Form (R-2383):**
  - `run.sh` mit einer anderen Ebene als quick: `die` mit Verweis auf `Heavy:`.
  - Ein Rest nach der ersten Leerzeichenfolge erscheint in der Ausgabe als `(not run: …)`.
- **Evidenz-Pflicht (R-2424):**
  - `lint`: `[x]` ohne `Evidenz:` ist ein Fehler. Keiner der 486 Ledger auf main hat einen solchen Fall.
  - `final`: Jede `[x]`-Evidenz hat die Form von `task-close.sh`, mit `0 failed`.

## Risiken und Rollback

- **Übergang beim Prüfer:** Die Agent-Datei des Prüfers lädt die Session aus dem Haupt-Checkout. Ein veralteter
  Haupt-Checkout liefert Urteile ohne `"tree"`, und `task-close.sh` endet dann mit Exit 3. Die Meldung nennt den Grund.
  Abhilfe: den Haupt-Checkout per fast-forward nachziehen.
- **Rollback:** jeweils der Revert einer Task.

## Doku-Impact

Doku und Prüfer-Text ändern die Tasks jeweils mit:
- `tasks/README.md`: Evidenz-Form und die Prüfung in `final`.
- `.claude/agents/reviewer.md`: das Feld `tree`.

Produkt-Doku ist nicht betroffen.

## Offene Fragen

Keine.
