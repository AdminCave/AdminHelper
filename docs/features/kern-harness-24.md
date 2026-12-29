<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-24 — Lücken in den Prüf- und Laufskripten (14 Zeilen)

Roadmap: R-1805, R-1806, R-1807, R-1808, R-1809, R-1810, R-1814, R-1856, R-1860, R-1934, R-2420, R-2517, R-2518,
R-2530.

## Problem / Motivation

Funde aus Reviews und Läufen, von Kevin am 2026-12-29 angenommen, Harness-Pfade eingeschlossen.

- **Wochenlauf:** `heavy.sh` kürzt REG-Namen auf 40 Zeichen; zwei Schritte mit gleichem Anfang bekommen am selben Tag
  denselben Namen, das zweite Ledger überschreibt das erste (R-1805). `seen.md` sperrt einen Fund nach Schritt und
  Marker 30 Tage; ein generischer Marker verdeckt so auch eine neue Regression (R-1934).
- **Test-Löschung unter einem Risikopfad:** `ledger.sh lint` vergleicht den Dateinamen als Teilstring, wertet ein `[?]`
  irgendwo im Titel, liest die Risikoliste nur aus dem Arbeitsbaum, und weder `task-close.sh` noch `mark-done` prüft
  die Entscheidung (R-1808, R-1809, R-1810).
- **Urteils-Baum:** `task-close.sh` zieht ihn aus dem Arbeitsbaum und mit Pathspec-Magie statt aus dem Index (R-2518);
  die Texte dazu hinken nach (R-2517).
- **Freigabe:** `roadmap.py` zählt jedes `Kevin JJJJ-MM-TT` als Annahme (R-1807), und `status` setzt `freigegeben` ohne
  die Prüfung von `approve` (R-1814).
- **Wächter und Boxen:** `queue-wait.sh` endet nicht, wenn GitHub den Merge nur in der Timeline zeigt (R-1856).
  `warm.sh` übernimmt eine abgelaufene Box; `vm.py` meldet eine fehlende VMID als Rechtefehler (R-1860).
- **run.sh:** `desktop-cargo` ohne `--locked` (R-2530); `gofmt` und `desktop-e2e-lint` fehlen im Pflichtsatz, ein
  scheiterndes `gofmt` ist grün (R-2420).
- **`sec --range`** (R-1806): liest `A..B` als Historie.

## Ziel und Nicht-Ziele

- Ein gekürzter REG-Name endet auf eine Prüfsumme des vollen Schritts; ein vorhandenes Ledger wird nie überschrieben.
- `seen.md` merkt zum Fund den PASS-Commit, gegen den er bestätigt ist. Gesperrt ist nur derselbe Fund auf derselben
  Basis: ein grüner Lauf dazwischen macht jeden weiteren zum neuen Fund. Solange die Zeile offen ist, sperrt der
  Dedup-Key wie bisher.
- Eine Test-Löschung unter einem Risikopfad schließt nur mit Kevins committeter Entscheidung, die genau diese Datei
  nennt. `[?]` lässt nur den Plan durch, nicht den Haken.
- `freigegeben` und der Start (`aktiv`) aus `geplant` oder `blockiert` verlangen, was `approve` verlangt.
- Als Annahme zählt ein Abschnitt der Notiz, der mit `Kevin JJJJ-MM-TT:` beginnt und `angenommen` oder `diktiert`
  sagt, oder der Dauerauftrag `Dauerauftrag Kevin JJJJ-MM-TT`.
- Nicht: `sec --range` umbauen. Zweipunktig als Historie gelesen, sind es genau die Commits des Branches, auch wenn
  `main` weiterging; `risk` brauchte die Merge-Base, weil es einen Diff liest. Ein Test hält das fest.
- Nicht: die `.devenv.sh` der Dev-Box; sie ist gitignored und setzt ihren Pflichtsatz selbst.

## Trade-offs

- Prüfsumme statt Zähler im REG-Namen: der Name hängt nur am Schritt, nicht an der Reihenfolge der Funde.
- Die Basis in `seen.md` statt einer kürzeren Frist: eine Frist verdeckt weiter oder meldet doppelt.
- `queue-wait.sh` meldet den Merge aus der Timeline, warnt aber, solange der Status noch `OPEN` ist: ein Löschen des
  Branches schlösse den Pull Request dann.

## Risiken und Rollback

Strengere Prüfungen können eine alte Roadmap-Notiz oder ein altes Ledger abweisen; die Meldung nennt, was fehlt.
Rollback per Revert, keine Daten betroffen.

## Doku-Impact

`DEVELOPMENT.md`, `docs/developer/cicd.html` (DE und EN), `tasks/README.md`, `CLAUDE.md` §7, die Skill- und
Prüfertexte. Kein Changelog-Fragment: nichts davon wirkt auf Nutzer.
