# ops-20 — Dump-Ordner, behaltene restore-Datei, Upgrade-Pfad-Test — Task-Ledger
Status: erledigt · Branch: feature/ops-20 · Review: pro Task
Spec: docs/features/ops-20.md (Roadmap R-1876, R-1877, R-1878, R-1879)
Heavy: linux-full — install/update, die Ebene all fährt upgrade-path (v0.47.0 → HEAD) auf der VM
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Dump-Ordner: Rechte als Dump-Benutzer, Ordner statt Link (R-1876, R-1877)  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/update.sh, scripts/tests/install_test.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @794ff43b7 2026-11-30T16:16:44+01:00
Review: approve (.ah-out/review/ops-20/T1.verdict.json)
Änderung: In `PG_DIR_SH` (beide Skripte, gleicher Text) läuft das `chmod go=` über `backups/pg/` als uid/gid aus `$ids` (`gosu`; `setpriv` ist im Image das BusyBox-Applet ohne `--reuid`), das über `backups/` bleibt root. Ein Link an Stelle von `backups/pg` wird entfernt (nicht sein Ziel) und durch den Ordner ersetzt, mit Meldung; eine Datei dort wird weiter verweigert. Tests: 7g neu (Link ersetzt, Ziel unberührt, Meldung), `chmod` in pg/ läuft nicht als root (Stub-Log), Blockvergleich install/update.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: → T4

### T2 — update.sh: Name der behaltenen restore-Datei nur aus geprüfter Version (R-1878)  [x]
Komponente: scripts · Dateien: scripts/update.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @b1191be33 2026-11-30T16:38:25+01:00
Review: approve (.ah-out/review/ops-20/T2.verdict.json)
Änderung: `keep` wird `scripts/restore-<ver>.sh` nur, wenn `TARGET_VER` die Form `X.Y.Z[-suffix]` hat (Klassen ausgeschrieben, de_DE); sonst `scripts/restore-target.sh`. Test: Rollback nach Migration mit einer Ref außerhalb der Form legt keinen Pfad außerhalb von `scripts/` an und nennt den festen Namen.
Verify: bash scripts/dev/verify.sh scripts --strict -- update_test
Doku: keine (Rollback-Meldung nennt den Pfad selbst)

### T3 — upgrade_path_test: frps auf die Vorversion pinnen (R-1879)  [x]
Komponente: scripts · Dateien: scripts/tests/upgrade_path_test.sh, scripts/tests/lib_e2e_stack.sh, scripts/tests/lib_e2e_stack_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @2df3a599a 2026-11-30T16:25:27+01:00
Review: approve (.ah-out/review/ops-20/T3.verdict.json)
Beweis: v0.47.0 `docker-compose.yml:446` `${FRPS_IMAGE:-ghcr.io/admincave/adminhelper/frps:latest}`, `compose.prev.yml` pinnt frps nicht (reviewer ops-19 T4)
Änderung: `compose.prev.yml` setzt `frps` auf `$GHCR/frps:$PREV_VER`; `e2e_release_pins_off` zählt `frps` zu unseren Images. Test in `lib_e2e_stack_test.sh`: ein `frps:latest` wird genannt (rot vor dem Fix).
Verify: bash scripts/dev/verify.sh scripts --strict -- lib_e2e_stack_test
Doku: keine (Testwerkzeug)

### T4 — Doku: Link an Stelle von backups/pg, Changelog (R-1877)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-20.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @262182e2b 2026-11-30T16:40:43+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Ein Satz DE+EN im pg-backup-Absatz: ein Link an Stelle von `backups/pg` wird durch den Ordner ersetzt, das Ziel bleibt. Changelog-Fragment neutral, umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-20.md
Task-Review: am Ende

### T5 — Dump-Ordner: der Dump-Benutzer arbeitet relativ in backups/pg (R-1876, Fund Abschlussprüfung)  [x]
Komponente: scripts · Dateien: scripts/install.sh, scripts/update.sh, scripts/tests/install_test.sh, scripts/tests/update_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @842588be9 2026-11-30T17:11:15+01:00
Review: approve (.ah-out/review/ops-20/T5.verdict.json)
Beweis: reviewer + security branch @10ca7250d: im gepinnten Postgres-Image mit `backups/` 0700 `chmod: /b/pg: Permission denied`, rc=1; `backups/pg` bleibt 0755, alte Dumps bleiben in `backups/` lesbar (Rückschritt gegen main)
Änderung: In `PG_DIR_SH` (beide Skripte, gleicher Text) wechselt root nach den Prüfungen in `backups/pg`, `as_ids` bekommt nur relative Pfade (`.`), denn uid 70 darf `backups/` (0700) nicht durchsuchen. Der gosu-Stub beider Tests lehnt absolute Pfade ab wie der echte Dump-Benutzer; 7k erwartet die relativen Aufrufe (rot vor dem Fix). Dazu Probe am gepinnten Image.
Verify: bash scripts/dev/verify.sh scripts --strict -- install_test update_test
Doku: keine (Verhalten wie in T4 beschrieben)

## Entscheidungen
- Session 2026-11-30: Link an Stelle von `backups/pg` wird ersetzt statt verweigert (Doku sagt „sieht nur diesen Ordner“; Nachlese ops-19 empfiehlt es); Kevin hat R-1877 angenommen.
