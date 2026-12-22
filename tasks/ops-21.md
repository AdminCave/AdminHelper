<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-21 — Betriebsskripte härten — Task-Ledger
Status: erledigt · Branch: feature/ops-21 · Review: pro Task
Spec: docs/features/ops-21.md (Roadmap R-1979, R-1980, R-1981, R-2102, R-2104)
Heavy: linux-full — scripts/install.sh und scripts/update.sh (install und upgrade_path im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Archive mit festen Eigentümern entpacken; ohne --ref nur ein Release-Tag  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/update.sh, scripts/tests/install_test.sh, scripts/tests/update_test.sh, tasks/ops-21.md, docs/features/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @1a1531a76 2026-12-10T05:17:14+01:00
Review: approve (.ah-out/review/ops-21/T1.verdict.json)
Änderung: R-1979: `tar` in `fetch_bundle_into`, `fetch_repo_into` (install.sh) und im Bundle-Extrakt sowie
`update_agent_repo` (update.sh) mit `--no-same-owner`. R-1980: ein aus `releases/latest` ermittelter Tag muss ein
exakter Release-Tag sein, sonst Abbruch mit Hinweis auf `--ref`; Tests für beides (Eigentümer-Prüfung über den
tar-Aufruf, Tag außerhalb des Musters bricht ab, Branch-Ref per `--ref` bleibt).
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: → T5

### T2 — Diagnose maskiert alle Schlüssel aus .env.example  [x]
Komponente: scripts · Dateien: scripts/diagnostics.sh, scripts/tests/diagnostics_test.sh, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @0a7fe864e 2026-12-10T05:23:21+01:00
Review: approve (.ah-out/review/ops-21/T2.verdict.json)
Änderung: R-1981: fehlenden Schlüssel in `SECRET_KEYS` aufnehmen; Test, dass sein Wert im Bundle maskiert ist.
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: keine (Verhalten wie dokumentiert: Geheimnisse sind maskiert)

### T3 — uninstall: gepinntes Hilfs-Image ohne Netz  [x]
Komponente: scripts · Dateien: scripts/uninstall.sh, scripts/tests/uninstall_test.sh, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @92c9f3d84 2026-12-10T05:40:33+01:00
Review: approve (.ah-out/review/ops-21/T3.verdict.json)
Änderung: R-2102: `nuke_path` nutzt statt `alpine` das per Digest gepinnte postgres-Image der Installation (vor
`compose down` ermittelt) mit `--network none`; ist es nicht ermittelbar, entfällt der Container-Schritt und die
vorhandene Warnung greift. Test über den Docker-Stub.
Verify: bash scripts/dev/verify.sh scripts --strict -- uninstall_test
Doku: keine (internes Hilfsmittel)

### T4 — agent-install: --ca-fp mit zu altem Agent bricht ab  [x]
Komponente: scripts · Dateien: scripts/agent-install.sh, scripts/tests/agent_install_test.sh, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @9f698936a 2026-12-10T05:42:59+01:00
Review: approve (.ah-out/review/ops-21/T4.verdict.json)
Änderung: R-2104: kennt der installierte Agent `--ca-fp` nicht, obwohl ein Fingerprint angegeben ist, bricht das
Skript mit Hinweis auf das Server-Update ab, statt auf Trust-on-first-use zu fallen. Der Testfall
„capability fallback“ prüft künftig den Abbruch (gewollte Verhaltensänderung, gleichwertiger Ersatz).
Verify: bash scripts/dev/verify.sh scripts --strict -- agent_install_test
Doku: → T5

### T5 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/admin/installation.html, docs/en/admin/installation.html, changelog.d/ops-21.md, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @e074c0832 2026-12-10T05:51:04+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: agent-deployment (DE+EN): zu alter Agent mit `--ca-fp` bricht ab; installation (DE+EN): ohne `--ref` nur
ein Release-Tag; Changelog-Fragment (umlautfrei, Security neutral).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Dateien
Task-Review: am Ende
Abhängt von: T1, T4

### T6 — Doku-Korrektur aus der Abschlussprüfung  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/admin/installation.html, docs/en/admin/installation.html, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @0040cc7b7 2026-12-10T06:07:17+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Abbruch-Satz zu `--ca-fp` aus dem FreeBSD-Abschnitt in den Abschnitt zu agent-install.sh; uninstall: Digest-Pin
steht in der Compose-Konfiguration, nicht in der `.env` (Funde der Abschlussprüfung, DE+EN).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Dateien
Task-Review: am Ende

### T7 — Test 12c: fremde UID nie die eigene  [x]
Komponente: scripts · Dateien: scripts/tests/update_test.sh, tasks/ops-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @10378b330 2026-12-10T12:57:56+01:00
Review: approve (.ah-out/review/ops-21/T7.verdict.json)
Änderung: Der stat-Stub in update_test 12c meldete UID 1001 als fremd; auf dem GitHub-Runner ist das die eigene UID
(PR-CI #780 rot: „foreign owner not named: rc=0“). Die fremde UID wird aus `id -u` abgeleitet und ist nie die eigene.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Doku: keine (nur Test)

## Entscheidungen
- Kevin 2026-12-10: T3 bekommt eine dritte Prüfrunde desselben Prüfers, nur für das Delta (Duplikate in der Image-Liste, sort -u).
- T3: Die Stack-Images werden vor down ermittelt und nach den Host-Daten per docker image rm entfernt; ein zweites down --rmi all ohne Container lässt die Images stehen (lokale Probe 2026-12-10).
