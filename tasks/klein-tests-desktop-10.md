# klein-tests-desktop-10 — Task-Ledger
Status: bereit · Branch: feature/klein-tests-desktop-10 · Review: pro Task
Spec: docs/features/klein-tests-desktop-10.md (Roadmap R-2346, R-2349, R-2350, R-2412, R-2413, R-2414, R-2436)
Heavy: none — Testcode, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2436: pid-Datei des Stubs unter Last  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @86ead4a9f 2026-12-31T13:23:32+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T1.verdict.json)
Änderung: Frist von check_rdp_auth im Test so lang, dass der Stub sicher gestartet ist (3 s), der Stub schläft 60 s, die Obergrenze 30 s. Dauerlauf 50x.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)
Beweis: kern-desktop-9 T6 verify 2026-12-09, rdp-Test rot bei Last 13,6 (os error NotFound auf der pid-Datei)
Dedup-Key: bug:desktop:apps/desktop/src-tauri/src/connection/rdp.rs:check_rdp_auth_gives_up_at_its_deadline_and_reaps_the_child

### T2 — R-2414: Platzhalter-Adressen nach RFC 5737  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/connection/rdp_logic.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @86a22502f 2026-12-31T13:25:39+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T2.verdict.json)
Änderung: 192.168.x in Testdaten durch 192.0.2.x ersetzen; der Fall „private LAN IP“ bleibt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)

### T3 — R-2346: Test des Lese-Timeouts  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/Cargo.toml
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @942eb9823 2026-12-31T13:32:35+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T3.verdict.json)
Änderung: Ein Server, der annimmt und nie antwortet, mit pausierter tokio-Uhr (dev-Feature test-util): der Client aus with_timeouts endet mit is_timeout nach READ_TIMEOUT.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)

### T4 — R-2349: Fensterprüfung aus der Quelle ableiten  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands/tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @3c14cd508 2026-12-31T13:34:56+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T4.verdict.json)
Änderung: Jeder terminal_*/sftp_*-Befehl mit window-Parameter muss eine Prüfung tragen oder namentlich ausgenommen sein; terminal_open_ansible kommt dazu.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)

### T5 — R-2413: sftp-server suchen und Voraussetzungen nennen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, DEVELOPMENT.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @11ab2215e 2026-12-31T13:38:02+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T5.verdict.json)
Änderung: Kandidatenliste für den sftp-server (Debian, Fedora, Arch) mit klarer Meldung; DEVELOPMENT.md nennt sftp-server, zweite Gruppe, ssh.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: DEVELOPMENT.md

### T6 — R-2412: Testverzeichnisse aufräumen  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp/tests.rs, apps/desktop/src-tauri/src/connection/rdp/rdp_file_tests.rs, apps/desktop/src-tauri/src/connection/rdp/windows.rs, apps/desktop/src-tauri/src/commands/tests.rs, apps/desktop/src-tauri/src/storage/tests.rs, apps/desktop/src-tauri/src/storage/export_csv_tests.rs, apps/desktop/src-tauri/src/storage/migration_tests.rs, apps/desktop/src-tauri/src/connection/rdp/args_tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @cb8fbfdba 2026-12-31T13:48:55+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T6.verdict.json)
Änderung: Verzeichnisse, die nur im Erfolgsfall oder gar nicht gelöscht werden, bekommen einen Drop-Aufräumer; write_rdp_file bekommt für den Test ein Zielverzeichnis, damit er nicht im echten Temp fegt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests und ein interner Parameter)

### T7 — R-2350: Wartegrenzen und Negativnachweise  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/rdp_embedded/frame_ws.rs, apps/desktop/src-tauri/src/rdp_embedded/session.rs, apps/desktop/src-tauri/src/frpc/tests.rs, apps/desktop/src-tauri/src/connection/rdp/tests.rs, apps/desktop/src-tauri/src/launcher/tests.rs, apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/pty.rs, apps/desktop/src-tauri/src/storage/settings_tests.rs, apps/desktop/src-tauri/src/migration/tests.rs, apps/desktop/src-tauri/src/port_registry.rs, apps/desktop/src-tauri/src/workspace/tests.rs, apps/desktop/src-tauri/src/enrollment/tests.rs, apps/desktop/src-tauri/src/sftp.rs, apps/desktop/src-tauri/src/rdp_embedded/clipboard_win.rs, apps/desktop/src-tauri/src/test_tls.rs, apps/desktop/src-tauri/src/renewal.rs, apps/desktop/src-tauri/src/session.rs, apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/commands/tests.rs, apps/desktop/src-tauri/src/http_client.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @518ee6e88 2026-12-31T13:58:41+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T7.verdict.json)
Änderung: Positive Test-Wartegrenzen auf 30 s (Fristen, die der Test selbst prüft, bleiben); Negativnachweise warten erst, bis der blockierende Thread „gestartet“ gemeldet hat. Mehr als acht Dateien: dieselbe mechanische Änderung.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)

### T8 — R-2412: übrige Testverzeichnisse mit Drop-Aufräumer  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/test_dir.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/port_registry.rs, apps/desktop/src-tauri/src/frpc/tests.rs, apps/desktop/src-tauri/src/pty.rs, apps/desktop/src-tauri/src/sftp.rs, apps/desktop/src-tauri/src/terminal.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs, apps/desktop/src-tauri/src/rdp_embedded/session.rs, apps/desktop/src-tauri/src/rdp_embedded/tofu.rs, apps/desktop/src-tauri/src/connection/rdp/args_tests.rs, apps/desktop/src-tauri/src/connection/rdp/rdp_file_tests.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @17828fb26 2026-12-31T14:06:17+01:00
Review: approve (.ah-out/review/klein-tests-desktop-10/T8.verdict.json)
Änderung: Die Testverzeichnisse, die T6 nicht erfasst hat (nach PID oder Zufallsname, nur im Erfolgsfall gelöscht), hängen an einem gemeinsamen Drop-Aufräumer (test_dir.rs, SPDX). Mehr als acht Dateien: dieselbe mechanische Änderung.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (nur Tests)

## Entscheidungen

- R-2412, „echter Credential Manager“: password/tests.rs raeumt seinen Probeeintrag schon ueber einen Drop-Aufraeumer weg; nichts geaendert.
