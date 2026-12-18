<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-19 — Root-Passphrase nach der Installation — Task-Ledger
Status: erledigt · Branch: feature/kern-ca-19 · Review: am Ende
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

### T3 — install_test: leere und gequotete Zeile ohne Hinweis  [x]
Komponente: scripts · Dateien: scripts/tests/install_test.sh, tasks/kern-ca-19.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test) @abe3bd176 2026-12-18T11:22:33+01:00
Review: am Ende (Branch-Review)
Änderung: R-2014, aus der Abschlussprüfung: die Stub-`.env.example` trägt wie die echte die leere Zeile
`CA_ROOT_PASSPHRASE=`, Fall 1a prüft damit „die letzte Zeile gilt“; ein Fall mit `CA_ROOT_PASSPHRASE=""` zeigt keinen
Hinweis.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test
Doku: keine (nur Test)

## Entscheidungen
- Der Hinweis in der Zusammenfassung bleibt deutsch (ae/oe/ue) wie der ganze Block, in den er sich einreiht; ein
  englischer Absatz mitten im deutschen Summary wäre uneinheitlich (Nit der Abschlussprüfung).
