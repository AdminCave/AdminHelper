<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-24 — Betriebsskripte: Sperre, Grenzfälle, Ablauf des Agent-Repos — Task-Ledger
Status: erledigt · Branch: feature/ops-24 · Review: pro Task
Spec: docs/features/ops-24.md (Roadmap R-1982, R-2099, R-2103, R-2221, R-2222, R-2223, R-2224, R-2226, R-2228, R-2433)
Heavy: linux-full — scripts/install.sh und scripts/update.sh (install und upgrade_path im Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — install.sh: --yes fragt keine Domain ab; Skript-Tests mit Zeitlimit  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/tests/install_test.sh, scripts/tests/run.sh, tasks/ops-24.md, scripts/tests/run_flags_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test run_flags_test) @6efe167f6 2026-12-18T12:15:42+01:00
Review: approve (.ah-out/review/ops-24/T1.verdict.json)
Änderung: R-2433: mit `--yes` und ohne `--domain` gilt die Domain aus `.env` (sonst `localhost`) ohne Abfrage;
`install_test.sh` fährt den Installer in Abschnitt 12 ohne kontrollierendes Terminal (`setsid`) und prüft mit einem
Fall über ein Pseudo-Terminal, dass `--yes` nicht fragt; `run.sh` begrenzt jeden Skript-Test mit `timeout` und
meldet die Überschreitung als rot.
Beweis: Roadmap R-2433 (verify in tmux stand 3 h in Fall 12a; ohne Terminal grün)
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test run_flags_test
Doku: → T10

### T2 — install.sh: Checkout nur mit init-secrets.sh und .env.example  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/tests/install_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test) @e81e06e04 2026-12-18T12:26:26+01:00
Review: approve (.ah-out/review/ops-24/T2.verdict.json)
Änderung: R-2221: der Checkout-Modus gilt nur, wenn neben `docker-compose.yml` auch `scripts/init-secrets.sh` und
`.env.example` liegen; sonst Abbruch mit Meldung, bevor etwas geändert wird (auch vor dem `chmod` des
Verzeichnisses). Test: Verzeichnis mit fremder `docker-compose.yml` bricht ab, nichts geändert.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test
Doku: keine (Fehlerfall, Meldung erklärt sich)

### T3 — main()-Hülle für die curl|bash-Skripte  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/agent-install.sh, scripts/agent-install-bsd.sh, scripts/tests/install_test.sh, scripts/tests/agent_install_test.sh, scripts/tests/agent_install_bsd_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test agent_install_test agent_install_bsd_test) @ed1d3c5b0 2026-12-18T12:37:23+01:00
Review: approve (.ah-out/review/ops-24/T3.verdict.json)
Änderung: R-2226: der Rumpf der drei Skripte steht in `main() { … }`, letzte Zeile `main "$@"`; ein abgeschnittenes
Skript führt nichts aus. Test je Skript: ein auf die Hälfte gekürztes Skript endet ohne Seiteneffekt, und die letzte
Anweisung ist `main "$@"`.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test agent_install_test agent_install_bsd_test
Doku: → T10

### T4 — agent-install.sh: Architektur und abgelaufenes Repo  [x]
Komponente: scripts · Dateien: scripts/agent-install.sh, scripts/tests/agent_install_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- agent_install_test) @509a3ca95 2026-12-18T12:45:45+01:00
Review: approve (.ah-out/review/ops-24/T4.verdict.json)
Abhängt von: T3
Änderung: R-2228: vor jeder Änderung `uname -m` prüfen (nur `x86_64`), sonst Abbruch mit Meldung. R-1982 (Teil
Agent): scheitert `apt-get update` und nennt die Ausgabe das Repo als abgelaufen, meldet der Abbruch das
Ablaufdatum und den Weg (Server aktualisieren) statt Netz/TLS/GPG. Tests über die Stubs.
Verify: bash scripts/dev/verify.sh scripts --strict -- agent_install_test
Doku: → T10

### T5 — update.sh: Downgrade über die PostgreSQL-Grenze, BACKUP_ARGS  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/tests/update_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- update_test) @c53eb9f11 2026-12-18T13:16:06+01:00
Review: approve (.ah-out/review/ops-24/T5.verdict.json)
Änderung: R-2099: nennt die installierte `docker-compose.yml` `postgres18-data`, die des Ziels aber nicht, bricht
`update.sh` vor Backup und Swap ab und nennt den Weg (Restore des Backups vom alten Stand). R-2223:
`${BACKUP_ARGS[@]+"${BACKUP_ARGS[@]}"}` an beiden ungeschützten Stellen. Tests: Ziel ohne `postgres18-data` bricht
ab, nichts geändert; leeres `BACKUP_ARGS` läuft durch.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Doku: → T10

### T6 — Swap löscht nur, was der alte Stand ausgeliefert hat  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/update.sh, scripts/tests/install_test.sh, scripts/tests/update_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- install_test update_test) @1d994de01 2026-12-18T13:40:42+01:00
Review: approve (.ah-out/review/ops-24/T6.verdict.json)
Abhängt von: T5
Änderung: R-2224: `install.sh` und `update.sh` schreiben nach Erfolg die Liste der ausgelieferten Pfade ins
Installationsverzeichnis; der Swap entfernt nur `scripts/*.sh`, die in der alten Liste stehen und im neuen Manifest
fehlen. Ohne alte Liste gilt das heutige Verhalten. Tests: eigenes Skript unter `scripts/` bleibt, ein nicht mehr
ausgeliefertes verschwindet, Lauf ohne Liste wie bisher.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: → T10

### T7 — uninstall.sh: working_dir wie install.sh --reset  [x]
Komponente: scripts · Dateien: scripts/uninstall.sh, scripts/tests/uninstall_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- uninstall_test) @063f9467f 2026-12-18T13:55:21+01:00
Review: approve (.ah-out/review/ops-24/T7.verdict.json)
Änderung: R-2103: gehören Container des Projekts laut Label `com.docker.compose.project.working_dir` zu einem
anderen Verzeichnis (oder tragen kein Label), bricht `uninstall.sh` vor der ersten Frage ab und nennt das
Verzeichnis. Test über den Docker-Stub.
Verify: bash scripts/dev/verify.sh scripts --strict -- uninstall_test
Doku: → T10

### T8 — diagnostics.sh: Version aus den Pins, Frist des Agent-Repos  [x]
Komponente: scripts · Dateien: scripts/diagnostics.sh, scripts/tests/diagnostics_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- diagnostics_test) @0a994b6f1 2026-12-18T14:04:45+01:00
Review: approve (.ah-out/review/ops-24/T8.verdict.json)
Änderung: R-2222: die Version kommt wie `installed_version` in `update.sh` aus `SERVER_IMAGE` in `.env`, `VERSION`
nur im Checkout. R-1982 (Teil Diagnose): `Valid-Until` aus `repo/apt/dists/stable/Release` erscheint im Bundle,
mit Warnung ab 30 Tagen vor dem Ablauf. Tests.
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: → T10

### T9 — update.sh --check: Frist des Agent-Repos  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/tests/update_test.sh, tasks/ops-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- update_test) @970e4accf 2026-12-18T14:22:56+01:00
Review: approve (.ah-out/review/ops-24/T9.verdict.json)
Abhängt von: T6
Änderung: R-1982 (Teil Update): `update.sh --check` und jeder Lauf ohne Update nennen `Valid-Until` des
installierten Agent-Repos und warnen ab 30 Tagen vor dem Ablauf. Tests mit Release-Datei in und außerhalb der Frist.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Doku: → T10

### T10 — Doku DE + EN und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/installation.html, docs/en/admin/installation.html, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, changelog.d/ops-24.md, tasks/ops-24.md, docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @ba6e1ee92 2026-12-18T14:30:24+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Zwei-Schritt-Installation mit Signaturprüfung (R-2226), `--yes` ohne Domain-Abfrage (R-2433), Frist des
Agent-Repos und was zu tun ist (R-1982), Downgrade über die PG-Grenze (R-2099), eigene Skripte
unter `scripts/` (R-2224), `uninstall.sh` und fremdes Verzeichnis (R-2103), nur amd64 (R-2228).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Dateien
Task-Review: am Ende

## Entscheidungen
- R-2229 fährt nicht mit (nächster Zug ops-25): automatisches Löschen von Backups ist Kevins Entscheidung.
- R-2098 fährt nicht mit (nächster Zug ops-25): die Sperre ändert `backup.sh` und `restore.sh`, die das offene
  feature/ops-22 umbaut.
- T3: der Abschneide-Test aller drei Skripte steht als Abschnitt 15 in `install_test.sh` (eine Schleife, `dash` für
  die BSD-Fassung); die Hülle ist nicht eingerückt, damit die Blockvergleiche mit `update.sh` byte-gleich bleiben.
- T4: „Ablaufdatum“ ist apts eigene Angabe `is expired (invalid since …)`, wörtlich in der Meldung; kein zweiter
  Abruf von `InRelease`. `apt-get update` läuft mit `LC_ALL=C`, sonst wäre die Meldung übersetzt. Nur ein Ablauf
  unseres Repos (`${REPO_BASE}/apt`) bricht ohne Wiederholung ab; die Architekturprüfung steht nach der
  Argumentprüfung, `-h` läuft also auf jeder Architektur.
- T6: Die Liste heißt `.shipped-paths` im Installationsverzeichnis (alle Pfade des Manifests ohne `./`).
  `install.sh` schreibt sie beim Entpacken des Bundles, `update.sh` erst nach dem gesunden Stack, damit ein
  Rollback die Liste des alten Stands behält. Ein eigenes Skript bleibt mit einer Log-Zeile stehen; ohne Liste
  gilt die alte Regel. Scheitert das Schreiben, ist das nur eine WARN-Zeile, das Update steht schon.
- T5: Die Sperre für den Weg zurück auf 17 (R-2099) steht vor der Übergabe an das `update.sh` des Ziels, denn
  jedes Release auf 17 bringt ein anderes mit, das sie nicht kennt (Fund security). Sie greift nur, wenn
  `postgres18-data` besteht und postgres nicht auf `postgres-data` läuft: nach einem halben Update bleibt `--ref`
  zurück der Ausweg, den die Meldung von `pg18_detect` nennt (Fund reviewer).
- T5: R-2223 prüft der Test an den Aufrufstellen (jede geschützt oder hinter einer Längenprüfung), weil die bash der
  Dev-Box und der CI neuer als 4.4 ist; ein leeres `BACKUP_ARGS` fährt jeder übrige Fall in `update_test` ohne
  `--with-victoria`.
