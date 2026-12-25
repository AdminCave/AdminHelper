# Desktop: Fehleranzeige, Aufräumen, Diagnosebericht, Nachlese — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-16 · Review: pro Task
Spec: docs/features/kern-desktop-16.md (Roadmap R-2489, R-2435, R-2438, R-2453, R-2490, R-2491, R-2494, R-2522, R-2534)
Heavy: none — alles über Unit-Tests der Rust-Module und der UI belegt; kein Journey-, Stack-, Gateway- oder Install-Pfad ändert sich
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — CA-Fingerabdruck: ein Lesefehler ist ein Fehler  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/commands.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- enroll) @efb6a68f8 2026-12-25T11:36:43+01:00
Review: approve (.ah-out/review/kern-desktop-16/T1.verdict.json)
Änderung: R-2489: `pinned_ca_fingerprint` gibt `Result<Option<String>, AppError>` zurück wie `is_enrolled`; das Kommando reicht den Fehler durch, sein Kommentar nennt die Root. Test mit einem Keyring, der beim Lesen scheitert.
Beweis: der neue Test ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enroll
Doku: → T13

### T2 — Provisionierungsdialog zeigt den Lesefehler  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/provisioning/ProvisioningDialog.svelte, apps/desktop/ui/src/components/infra/provisioning/ProvisioningDialog.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- ProvisioningDialog) @74e57e61f 2026-12-25T11:52:26+01:00
Review: approve (.ah-out/review/kern-desktop-16/T2.verdict.json)
Änderung: R-2489: Scheitert das Kommando, zeigt der Dialog den Fehler statt „kein Zertifikat“ und keinen Befehl. Text DE+EN.
Beweis: der neue Test ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- ProvisioningDialog
Doku: → T13
Abhängt von: T1

### T3 — Löschen eines Workspaces räumt auch das lokale Verzeichnis  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/main.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- launcher) @5087af75a 2026-12-25T12:00:59+01:00
Review: approve (.ah-out/review/kern-desktop-16/T3.verdict.json)
Änderung: R-2435: `purge` bekommt das lokale Basisverzeichnis und entfernt `workspaces/<id>` auch dort; gleiche Verzeichnisse werden nur einmal gelöscht, ein Link nicht verfolgt. R-2494: `drop_orphan_ports` umbenennen, Fristen für `Deleting::take` im Test und den zweiten `delete_within`.
Beweis: Test mit zwei Basisverzeichnissen ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- launcher
Doku: → T13

### T4 — Diagnosebericht: Hosts, Datei, Pfade  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, tasks/kern-desktop-16.md, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/frpc.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- diagnostics) @0639d195e 2026-12-25T12:27:35+01:00
Review: approve (.ah-out/review/kern-desktop-16/T4.verdict.json)
Änderung: R-2438: Hosts des Workspaces (Server, Verbindungen, Tunnel) werden überall ersetzt; der Bericht entsteht in einer neuen Datei und wird umbenannt; ältere Berichte bekommen 0600; App-Kennung in Pfaden bleibt, Home am Satzende wird ersetzt. Tests je Punkt.
Beweis: die neuen Fälle sind vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics
Doku: → T13

### T5 — RDP: kein Terminal als Eingabe, Host-Form getestet  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/connection/rdp_logic.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- rdp) @9d7985355 2026-12-25T12:53:34+01:00
Review: approve (.ah-out/review/kern-desktop-16/T5.verdict.json)
Änderung: R-2438: der interaktive Start setzt stdin auf null; die Meldung zum geänderten Zertifikat nennt den Eintrag mit Host und Port. R-2522: Test, dass `open_rdp` den Host über `address_host` formt.
Beweis: Test mit einem Stub, der stdin liest, ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- rdp
Doku: → T13

### T6 — Testlücken in http_client und tofu  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/tofu.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- tofu) @1a727d982 2026-12-25T13:05:38+01:00
Review: approve (.ah-out/review/kern-desktop-16/T6.verdict.json)
Änderung: R-2438: der Redirect-Test prüft die Ursache statt nur einen Fehler, der Abbau von https nach http geht über einen Listener, `confirm_pin_with` hat einen Test für einen nicht erreichbaren Speicher.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- tofu
Doku: keine (nur Tests)

### T7 — displayUrl zeigt keine Zugangsdaten bei unkodierten Zeichen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/lib/models/connection.test.ts, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- connection) @289400c5c 2026-12-25T12:06:33+01:00
Review: approve (.ah-out/review/kern-desktop-16/T7.verdict.json)
Änderung: R-2438: eine URL, die der Parser nicht liest und die ein `@` enthält, wird ohne den Teil davor gezeigt, auch mit `/`, `#`, `?` oder Leerzeichen darin.
Beweis: die neuen Fälle sind vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- connection
Doku: keine (Anzeige unverändert für gültige URLs)

### T8 — Bild-WebSocket: Anmeldeplätze und Log  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/rdp_embedded/frame_ws.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- frame_ws) @6da3e8766 2026-12-25T13:16:06+01:00
Review: approve (.ah-out/review/kern-desktop-16/T8.verdict.json)
Änderung: R-2453: sind alle Plätze belegt, endet die älteste offene Anmeldung und die neue kommt zum Zug; abgelehnte Handshakes schreiben eine Warnung je Sitzung, weitere auf debug.
Beweis: Test mit acht stillen Verbindungen und kurzer Wartezeit ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- frame_ws
Doku: → T13
Test-Löschung: apps/desktop/src-tauri/src/rdp_embedded/frame_ws.rs::frame_ws_closes_a_connection_beyond_the_pending_logins_at_once — gewolltes Verhalten geändert, Ersatz frame_ws_a_connection_beyond_the_pending_logins_ends_the_oldest_silent_one

### T9 — Geteilte Keyring-Werte  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/keyring_store.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- keyring_store) @68bf0846d 2026-12-25T13:40:34+01:00
Review: approve (.ah-out/review/kern-desktop-16/T9.verdict.json)
Änderung: R-2490: Deckel für die Teilezahl eines Kopfs; nach einem Lesefehler des alten Kopfs eine Generation, die keine lebenden Teile überschreibt; ein Fehler beim Löschen alter Teile lässt `set` nicht scheitern (Logzeile). Tests je Fall.
Beweis: die neuen Fälle sind vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- keyring_store
Doku: keine (inneres Verhalten)

### T10 — Enrollment: Probe-Rest, Testlücken, Kopien  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/session.rs, apps/desktop/src-tauri/src/frpc.rs, tasks/kern-desktop-16.md, apps/desktop/src-tauri/src/auth.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @8bffa69de 2026-12-25T14:15:31+01:00
Review: approve (.ah-out/review/kern-desktop-16/T10.verdict.json)
Änderung: R-2490: der Probe-Eintrag eines abgestürzten Laufs verschwindet mit der Identität; Tests für den Weg über `spawn_blocking`, die Grenze ohne content-length, einen zu großen Renew-Körper und die alte Identität nach einer Ablehnung; vermeidbare Klartext-Kopien weg.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (inneres Verhalten)
Abhängt von: T1

### T11 — SFTP-Abbruch, Migrationsmeldung, app_origin  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/sftp.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/migration.rs, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- sftp) @d5598404c 2026-12-25T13:49:41+01:00
Review: approve (.ah-out/review/kern-desktop-16/T11.verdict.json)
Änderung: R-2491: der Abbruch-Sender einer Sitzung geht mit ihrer letzten Übertragung; der Testhelfer wartet nicht mehr auf eine Frist; die Migrationsmeldung nennt eine beiseitegelegte `settings.json`; `tauri.localhost` gilt nur unter Windows und Android.
Beweis: Test, dass nach dem Ende kein Eintrag bleibt, ist vor dem Fix rot.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- sftp
Doku: → T13
Abhängt von: T3

### T12 — Ansible-PTY-Test wackelt  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs, tasks/kern-desktop-16.md, apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/test_script.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- ansible) @b6c2df98b 2026-12-25T14:40:36+01:00
Review: approve (.ah-out/review/kern-desktop-16/T12.verdict.json)
Änderung: R-2534: Ursache unter Parallel-Last belegen, dann beheben; Dauerlauf 50/50.
Beweis: Lauf 2026-12-18 im Gesamtlauf mit Exit 1 statt 0.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- ansible
Doku: keine (nur Test)

### T13 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, docs/features/kern-desktop-10.md, docs/features/kern-desktop-11.md, changelog.d/kern-desktop-16.md, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @66ca5fc18 2026-12-25T14:44:46+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Entwicklerseite DE+EN zu T1 bis T11, `shown_url` ohne Benutzer und Passwort; je eine Zeile in den Specs von kern-desktop-10 und kern-desktop-11; Changelog.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task

### T14 — Form der gezeigten URL in der Doku  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-16.md, tasks/kern-desktop-16.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @46314336c 2026-12-25T15:11:13+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: `shown_url` zeigt Benutzer und Passwort zusammen als `***@`; der Changelog-Satz zu den Web-Adressen nennt den Fall genau.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Task-Review: am Ende
Doku: diese Task
Task-Review: am Ende

## Entscheidungen

- T4: Gegenprobe statt Rot-zuerst, weil die neuen Tests neue Signaturen aufrufen: mit zurückgenommenen Einzelpunkten
  (Hosts, Satzende, App-Kennung, Umbenennen, Rechte alter Berichte, nicht gelesene Einträge) fallen die Tests je Punkt.
- T4: Lädt eine Datei des Workspaces nicht oder nur teilweise, entsteht der Bericht trotzdem und sagt das in einer Zeile.
- T5: stdin auf null, nicht auf ein Pseudoterminal: FreeRDP (Quelle 2.11.7 und 3.10.3) lehnt eine Zertifikatsfrage am
  Ende von stdin ab und öffnet für die Passwortabfrage das Terminal selbst. FreeRDP 3 fragt davor nach einer fehlenden
  Domäne, und zwar über stdin; ein Benutzer ohne Domäne bekommt deshalb ein leeres `/d:` (vom Prüfer an 3.15.0
  gemessen), `DOMAIN\user` nicht. Ohne Benutzer endet der Start ohne Passwortabfrage. Ein geändertes oder unbekanntes Zertifikat
  beendet den Start also mit der Meldung, statt still auf eine Antwort zu warten.
- T5: Die Meldung nennt den Eintrag aus der Zeile von FreeRDP; steht dort keiner, bleibt „this host and port“.
- T6: Gegenproben statt Rot-zuerst (nur Tests): mit einem Vergleich nur von Host und Port in `follows` und mit
  `Unavailable` als Erfolg in `confirm_pin_with` fallen die neuen Tests.
- T8: Sind alle acht Plätze belegt, endet die älteste Anmeldung ohne angenommenen Handshake, sonst die älteste; die neue
  Verbindung kommt immer zum Zug. Der Test, der das sofortige Schließen der neunten Verbindung verlangte, ist durch den
  für das neue Verhalten ersetzt. Nur der erste abgelehnte Handshake einer Sitzung steht als Warnung im Log.
- T9: Höchstens 64 Teile je Wert (rund 80.000 Zeichen). Liest sich der alte Kopf nicht, beginnt der neue Wert bei einer
  Generation aus der Uhrzeit; alte Teile bleiben dann liegen und kosten nur Platz.
- T10: Vermeidbare Klartext-Kopien des Refresh-Tokens, der Antworten mit Tokens und des Passworts der frpc-Admin-API
  sind weg. Unvermeidbar bleiben die Puffer von serde_json und reqwest beim Senden einer Anfrage. Den Weg über
  `spawn_blocking` prüfen schon die Tests `on_blocking_thread_*` auf `main`. Das `Verify:` fährt die ganze Suite, weil
  der Filter `enroll` die Tests von `http_client`, `session`, `frpc` und `auth` ausließ.
- T11: Der Abbruch-Sender einer Sitzung verschwindet mit ihrer letzten Übertragung; der Empfänger wird unter derselben
  Sperre abgegeben, damit zwei gleichzeitig endende Übertragungen nichts zurücklassen. `migration.rs` und `main.rs`
  liegen außerhalb des Filters `sftp`; ihre Tests fahren die Probe-Kopie und die PR-CI.
- T12: Ursache: Ein Test schreibt sein Stub-Programm, während ein anderer Test gerade einen Prozess startet; dessen Kind
  hält bis zu seinem `exec` den Schreib-Deskriptor, und das Stub-Programm startet nicht (ETXTBSY). Eine Probe zeigte das
  bei direktem Schreiben 1-mal in 1000 Starts, beim Schreiben über eine Shell 0-mal. Dauerlauf der Ansible-Tests 50/50.
- T12: `ssh_g_reads_the_host_as_a_host` hing an der OpenSSH-Version (erst ab 9.6 lehnt `ssh -G` einen solchen Host ab)
  und prüft jetzt die Wirkung des `--` selbst; ein Nachtrag aus kern-desktop-9 in derselben Datei.
