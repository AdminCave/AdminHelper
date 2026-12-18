<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-19 — Root-Passphrase nach der Installation — Task-Ledger
Status: bereit · Branch: feature/kern-ca-19 · Review: am Ende
Spec: docs/features/kern-ca-19.md (Roadmap R-2014)
Heavy: none — nur Text in der Zusammenfassung nach dem Stack-Start; Ablauf und Dateien der Installation bleiben, install_test deckt die Ausgabe
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — install.sh: Zusammenfassung nennt die Schritte für die Root-Passphrase  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/tests/install_test.sh, tasks/kern-ca-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test) @b742cd129 2026-12-18T11:03:37+01:00
Review: am Ende (Branch-Review)
Änderung: R-2014: Steht nach `init-secrets.sh` ein Wert für `CA_ROOT_PASSPHRASE` in `.env`, nennt die Zusammenfassung:
getrennt sichern, in `.env` leeren (Zeile bleibt), `docker compose up -d`; ohne Wert fehlt der Block. Test: Fall 1 mit
gesetztem Wert zeigt den Block, ohne Wert nicht; der Wert selbst steht nie in der Ausgabe.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test
Doku: → T2

### T2 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, changelog.d/kern-ca-19.md, tasks/kern-ca-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @eb58db80b 2026-12-18T11:06:14+01:00
Review: am Ende (Branch-Review)
Änderung: R-2014: Die Installationsanleitung (DE + EN) nennt den Schritt nach der Installation; Changelog-Fragment.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/installation.html, docs/en/admin/installation.html, changelog.d/kern-ca-19.md
Task-Review: am Ende
Abhängt von: T1

## Entscheidungen
