<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-8 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-8 · Review: am Ende
Spec: Roadmap R-1921
Heavy: none — nur Doku
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-07: Gegenprobe gemacht, nach `rm ~/.cache/icon-cache.kcache` und `kbuildsycoca6` zeigt die
  Taskleiste das neue Icon. Die Ursache ist der Icon-Cache von KDE Plasma, nicht Paket oder Fenster-Icon; die Zeile
  schließt mit einem Hinweis unter Fehlerbehebung.

## Tasks

### T1 — R-1921: Fehlerbehebung „altes Icon nach dem Update“ (KDE-Icon-Cache)  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @ffbe08da3 2026-12-07T13:04:54+01:00
Review: am Ende (Branch-Review)
Änderung: Neuer Abschnitt nach „Desktop-Client: Workspaces“: zeigt die Taskleiste unter KDE Plasma nach einem
Update weiter das alte Logo, hält der Icon-Cache des Benutzers es fest; `rm ~/.cache/icon-cache.kcache`,
`kbuildsycoca6`, ab- und wieder anmelden.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Task-Review: am Ende

### T2 — R-1921: Plasma 5 und Form des Abschnitts (Nits der Branch-Prüfung)  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @a2b2b1dbb 2026-12-07T13:12:40+01:00
Review: am Ende (Branch-Review)
Änderung: Unter Plasma 5 (Debian 12, Ubuntu 22.04/24.04) heißt der Befehl `kbuildsycoca5`; Codeblock mit
`code-header` wie die übrigen bash-Blöcke, Umlaute in UTF-8, EN-Abschnitt hinter „Desktop client: workspaces“ wie DE.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Task-Review: am Ende
