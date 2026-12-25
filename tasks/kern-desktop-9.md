<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-9 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-9 · Review: pro Task
Spec: docs/features/kern-desktop-9.md (Roadmap R-1966, R-1967, R-1969, R-2040, R-2041, R-2044, R-2047, R-2048, R-2052, R-2070)
Heavy: linux-full — Desktop-Journeys (Login mit Vertrauensdialog, Tunnel-Abgleich, Export); Windows über die CI-Jobs rust-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Zeilenangaben `origin/main@970875b74`. Jede Task: erst der rote Test, dann der Fix; `security` je Task.

### T1 — Laufzeitdateien des Tunnels beim Prozessstart aufräumen (R-1966)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/Cargo.toml, apps/desktop/src-tauri/Cargo.lock, changelog.d/kern-desktop-9.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @59774561b 2026-12-09T18:24:11+01:00
Review: approve (.ah-out/review/kern-desktop-9/T1.verdict.json)
Änderung: Eine Funktion `clean_left_behind` (unter dem `RefreshLock`: `head_left_behind` → `stop_left_behind` →
`empty_run_dir` → `remove_legacy_runtime_files`) läuft im `setup` von `Plan::Workspace` (`main.rs:218`) ohne Sitzung;
`reconcile` (`frpc.rs:1338`) behält seinen Schutz für den ersten Lauf. Unter Unix rufen SIGTERM/SIGINT/SIGHUP
`stop_frpc` und beenden die App geordnet. Unter Windows liegt `run/` unter `app_local_data_dir`; das alte `run/` im
roamenden Verzeichnis wird beim Start entfernt. Test: Start-Aufräumen leert `run/` und stoppt einen hinterlassenen
Kopf ohne Sitzung (Fakes des `Sidecar`-Traits).
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T2 — Ansible-Run-Verzeichnisse aufräumen (R-2052)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/main.rs, changelog.d/kern-desktop-9.md, apps/desktop/src-tauri/Cargo.toml, apps/desktop/src-tauri/Cargo.lock
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @c3b490011 2026-12-09T18:34:52+01:00
Review: approve (.ah-out/review/kern-desktop-9/T2.verdict.json)
Änderung: Beim Workspace-Start gehen eigene Run-Verzeichnisse (`RUN_DIR_PREFIX`, `ansible.rs:182`), deren PID im
Namen nicht mehr lebt (Besitzer und 0700 geprüft, wie `sweep_stale_rdp_files`, `connection/rdp.rs:906`). Der
Windows-Zweig von `start_in_terminal` (`ansible.rs:887`) räumt das Verzeichnis nach dem Ende des Laufs. Test: der
Sweep löscht nur Verzeichnisse toter PIDs, das eigene bleibt.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md

### T3 — Speichern-Dialog der Exporte in Rust (R-1967)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/capabilities/default.json, apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/pages/Connections.svelte, apps/desktop/ui/src/components/settings/CertificateSection.svelte, apps/desktop/ui/src/components/monitoring/HistoryPanel.svelte, changelog.d/kern-desktop-9.md, apps/desktop/src-tauri/src/capabilities.rs, apps/desktop/ui/src/pages/Connections.test.ts, apps/desktop/ui/src/components/SettingsModal.export.test.ts, apps/desktop/ui/src/components/monitoring/HistoryPanel.test.ts, apps/desktop/ui/src/capabilities.test.ts (mehr als acht Dateien, weil Kommando, Aufrufer und ihre Tests nur zusammen grün sind)
Evidenz: run.sh[quick] desktop-rs desktop-ui: 2 passed, 0 failed, 16 skipped @6830a5b44 2026-12-09T19:03:23+01:00
Review: approve (.ah-out/review/kern-desktop-9/T3.verdict.json)
Änderung: `export_browser_p12(password)` und `write_export_csv(name, content)` öffnen den Speichern-Dialog im
`blocking`-Helfer wie die SFTP-Kommandos (`commands.rs:1184`) und geben `Option<String>` zurück; `dest_path` fällt
weg, die p12-Datei entsteht mit 0600 (nicht nachträglich gehärtet). `dialog:allow-save` geht aus
`capabilities/default.json`, wenn kein anderer Aufrufer `save()` braucht. Die drei UI-Aufrufer rufen nur noch das
Kommando. Tests: Kommando ohne Dialog-Ergebnis schreibt nichts; Datei mit 0600 (Unix); Capability ohne
`dialog:allow-save`.
Verify: bash scripts/dev/verify.sh desktop-rs desktop-ui --strict
Doku: changelog.d/kern-desktop-9.md

### T4 — Schlüsselpfad und Host strenger prüfen (R-1969, R-2047)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/ansible.rs, changelog.d/kern-desktop-9.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @521181b2e 2026-12-09T19:14:51+01:00
Review: approve (.ah-out/review/kern-desktop-9/T4.verdict.json)
Änderung: `validate_connection_input` (`validation.rs:112`) nimmt einen Schlüsselpfad nur als lokalen Pfad an: kein
Präfix `\\` oder `//`, kein führendes `-`, keine Steuerzeichen, kein `..`; `Z:\…`, `~/…`, `/home/…` bleiben (Kevin
2026-12-09). `validate_host` (`validation.rs:15`) nimmt eckige Klammern vor der Prüfung ab und prüft gegen das
Positivmuster `HOST` (`validation.rs:135`); `ssh -G` bekommt `--` vor dem Host (`ansible.rs:480`). Tests: die Fälle
aus der Spec abgelehnt bzw. angenommen; `sanitize_synced_connections` verwirft den Eintrag;
`generate_inventory_rejects_what_verbinden_would_not_open` um den Klammer-Fall.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T5 — Weiterleitungen nur auf denselben Ursprung (R-2040)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-9.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @388595bdd 2026-12-09T19:19:40+01:00
Review: approve (.ah-out/review/kern-desktop-9/T5.verdict.json)
Änderung: `with_timeouts` (`http_client.rs:74`) und die Clients aus `tofu.rs` und `enrollment.rs` setzen eine
Redirect-Politik, die nur demselben Ursprung (Schema, Host, Port) folgt. Test: Stub antwortet auf einen POST mit 307
auf einen anderen Ursprung bzw. `http://`; der zweite Listener bekommt nichts, der Aufruf scheitert.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T6 — Fingerabdruck im Vertrauensdialog, Pin aus der Bestätigung (R-2041)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/error.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/main.rs, apps/desktop/src-tauri/capabilities/default.json, apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/lib/bridge/index.ts, changelog.d/kern-desktop-9.md (dazu i18n DE/EN und der Login-Test; mehr als acht Dateien, weil Fehlerform, Kommando und Dialog nur zusammen prüfbar sind), apps/desktop/src-tauri/build.rs, apps/desktop/ui/src/components/Login.trust.test.ts, apps/desktop/ui/src/components/Login.mtls.test.ts, apps/desktop/ui/src/lib/utils/errors.ts, apps/desktop/ui/src/lib/utils/errors.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs desktop-ui: 2 passed, 0 failed, 16 skipped @96dc1b5d6 2026-12-09T19:57:51+01:00
Review: approve (.ah-out/review/kern-desktop-9/T6.verdict.json)
Änderung: Der Public-CA-Pfad hält beim Fehler „unbekannter Aussteller“ den SHA-256 des präsentierten Leafs fest und
gibt ihn mit `ERR_TLS_UNKNOWN_ISSUER` aus; der Dialog (`Login.svelte:449`) zeigt ihn. „Vertrauen“ pinnt genau diesen
Wert über ein neues Kommando (Name im Build, `capabilities.rs`/`build.rs` grün), danach Retry wie heute. Test: der
Fehler trägt den Fingerabdruck; nach Bestätigung scheitert ein anderes Zertifikat mit `ERR_TOFU_PIN_MISMATCH`; der
Dialog zeigt den Wert.
Verify: bash scripts/dev/verify.sh desktop-rs desktop-ui --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T7 — `trust_cert` merkt beim OS-RDP unter Linux das erste Zertifikat (R-2048)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, changelog.d/kern-desktop-9.md, apps/desktop/src-tauri/src/connection/rdp_logic.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @56a29499a 2026-12-09T20:05:24+01:00
Review: approve (.ah-out/review/kern-desktop-9/T7.verdict.json)
Änderung: `build_rdp_args` und `check_rdp_auth` (`connection/rdp.rs:313`, `782`) geben xfreerdp mit `trust_cert`
`/cert:tofu` statt `/cert:ignore` (Schalter für FreeRDP 2 und 3 vorher nachlesen); mstsc (`rdp.rs:993`) bleibt (Kevin
2026-12-09). Ein abgelehntes, geändertes Zertifikat ergibt eine eigene Meldung. Test: `cert_ignore_only_with_trust_cert`
wird zum Argumenttest auf `/cert:tofu`; Meldung bei Zertifikatswechsel.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T8 — Diagnosebericht ohne Pfade, Hosts und Adressen (R-2044)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, changelog.d/kern-desktop-9.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @f5281b2e0 2026-12-09T20:16:05+01:00
Review: approve (.ah-out/review/kern-desktop-9/T8.verdict.json)
Änderung: `generate`/`report` (`diagnostics.rs:22-68`) ersetzen das Home-Präfix durch `~`, maskieren Hostnamen
(`TERMSRV/<host>`, frpc-Zeilen) sowie IPv4- und IPv6-Adressen und schreiben die Datei mit 0600. Test: Bericht aus
einem Log mit Hostname, IPv4, IPv6 und Home-Pfad enthält keinen davon; Fehlerzeilen bleiben lesbar.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-9.md · → T10

### T9 — Web-URLs ohne Zugangsdaten anzeigen (R-2070)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/components/connections/ConnectionInspector.svelte, apps/desktop/ui/src/components/connections/ConnectionTable.svelte, apps/desktop/ui/src/components/connections/QuickAccess.svelte, apps/desktop/ui/src/components/infra/tabs/ConnectionsTab.svelte, changelog.d/kern-desktop-9.md (dazu die Tests der Komponenten), apps/desktop/ui/src/lib/models/connection.test.ts, apps/desktop/ui/src/lib/models/connectionList.ts, apps/desktop/ui/src/lib/models/connectionList.test.ts, apps/desktop/ui/src/components/connections/ConnectionInspector.test.ts, apps/desktop/ui/src/pages/Dashboard.svelte, apps/desktop/ui/src/lib/palette.ts, apps/desktop/ui/src/lib/palette.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @010d194ea 2026-12-09T20:40:32+01:00
Review: approve (.ah-out/review/kern-desktop-9/T9.verdict.json)
Änderung: `displayUrl()` in `lib/models/connection.ts` entfernt Benutzer und Passwort; alle Anzeigestellen nutzen
sie, die lokale Funktion im Inspektor (`ConnectionInspector.svelte:106`) entfällt. Suche und Filter treffen weiter die
gespeicherte URL. Test: eine URL mit Userinfo erscheint in keinem `textContent` mit Passwort.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: changelog.d/kern-desktop-9.md

### T10 — Doku Desktop DE+EN  [x]
Komponente: desktop-rs · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @603351c44 2026-12-09T20:41:20+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Laufzeitdateien und Aufräumen beim Start, Vertrauensdialog mit Fingerabdruck, Weiterleitungen,
Schlüsselpfad- und Host-Regeln, Bedeutung von `trust_cert` beim OS-RDP-Client, Diagnosebericht; nur geänderte
Abschnitte, beide Sprachen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html
Task-Review: am Ende

### T11 — Abschlussprüfung: Schlüsselpfad, Pin-Bindung, Doku Sweep  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/commands.rs, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @00177995b 2026-12-09T21:01:09+01:00
Review: approve (.ah-out/review/kern-desktop-9/T11.verdict.json)
Änderung: Funde der Branch-Prüfung: `validate_key_path` lehnt weitere Nicht-Datei-Pfade ab (R-1969, Einzelheiten privat),
Test für die Bindung von `pin_server_cert_in` an die URL des Workspace (R-2041), Doku nennt die Mindestfrist des
Ansible-Sweeps für alle Plattformen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html

### T12 — Merge-Queue: Diagnose-Test mit Windows-Pfadtrennern  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @1f805e09e 2026-12-10T03:29:59+01:00
Review: approve (.ah-out/review/kern-desktop-9/T12.verdict.json)
Änderung: Der Test `the_report_names_no_home_host_or_address_and_keeps_its_error_lines` erwartete die
anonymisierten Pfade mit `/`; unter Windows schreibt der Bericht `~\.local\…` (rust-windows im `merge_group`-Lauf
von #769 rot). Die erwarteten Pfade nutzen den Trenner der Plattform (R-2044).
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics::tests
Doku: keine (nur Test)

## Entscheidungen
- Kevin 2026-12-09 R-1969: UNC-Schlüsselpfade ablehnen, gemappte Laufwerke bleiben; die Server-Hälfte (wer
  `keyPath` setzen darf) wird eine eigene Roadmap-Zeile.
- Kevin 2026-12-09 R-2048: `trust_cert` unter Linux als TOFU (`/cert:tofu`), mstsc unverändert.
- Kevin 2026-12-09 R-2041: Fingerabdruck im Vertrauensdialog, kein neues Token-Format in diesem Zug.
- T1: Aufräumen beim Start und in `reconcile` teilen sich ein Flag je Prozess (`FrpcProcess.run_dir`); was der Start
  schon geräumt hat, räumt `reconcile` nicht noch einmal. Unter Windows beendet das Job-Objekt frpc mit der App, dort
  zählt das ins lokale Datenverzeichnis verlegte `run/`; das alte roamende `run/` entfernt der Start.
- T1: `launcher::purge` entfernt das lokale `workspaces/<id>/` unter Windows nicht (ein leeres `run/` bleibt); kein
  Geheimnis darin, als Roadmap-Zeile nachgetragen statt in diesem Zug.
- T2: Unter Windows kehrt der Start des Terminals (`wt`) sofort zurück, das Ende des Laufs ist nicht erkennbar; die
  Verzeichnisse dieser Läufe räumt der Sweep beim nächsten Start eines Arbeitsbereichs (die PID im Namen ist die des
  App-Prozesses) frühestens einen Tag nach dem Anlegen (Zeit im Namen): ein Lauf im externen Terminal überlebt die App,
  sein Verzeichnis (unter Linux mit dem Socket des ssh-agent) ist dann noch in Gebrauch. Unter Linux räumt das bash-Skript selbst, der Sweep fängt hart beendete Läufe. `libc` ist neue
  direkte Abhängigkeit unter Unix (`kill(pid, 0)`, `getuid`), im Lockfile schon über tokio.
- T3: Der Dialog selbst (`save_dialog` in `commands.rs`) ist Plattform-I/O ohne Unit-Test; getestet sind der
  Abbruch in den drei Aufrufern (null → keine Meldung), der Dateimodus der .p12 (neu und ersetzt) und dass das
  Hauptfenster kein `dialog:*` mehr hat. Die Abfolge ist Dialog vor Enrollment, ein Abbruch stellt kein Zertifikat
  aus. `@tauri-apps/plugin-dialog` bleibt im `package.json`: `capabilities.test.ts` fängt damit einen künftigen
  Import ohne Capability; die Rust-Seite des Plugins braucht der Dialog ohnehin.
- T4: `validate_host` prüft positiv (`NAMED_HOST` oder ein IPv6-Literal ohne Klammern) statt einer Verbotsliste;
  Hostnamen mit Nicht-ASCII-Zeichen gehen damit nicht mehr (wie im Server-Schema der Optionen). Das `--` steht in
  `ssh_config_jump` vor dem letzten Argument, nicht in `target_args`/`hop_args`: die Lookup-Fixtures der Tests
  bleiben so unverändert. Die Probe dafür ist der Host `-V` (als Schalter Exit 0, als Host Fehler).
- T5: Die Politik sitzt in `with_timeouts`, durch das jeder Client läuft (auch TOFU, mTLS, Sync, Proxy);
  `tofu.rs` und `enrollment.rs` brauchen deshalb keine eigene Änderung. Verglichen wird mit dem Ursprung der
  ursprünglichen Anfrage (`Url::origin`), höchstens zehn Weiterleitungen wie reqwests Standard; eine andere
  Weiterleitung ist ein Fehler, nicht die 3xx-Antwort. Folge: eine Sync-URL, die auf einen anderen Host umleitet,
  geht nicht mehr (Changelog). Der OpenH264-Download behält seine eigene Politik `none`.
- T6: Den Fingerabdruck hält ein eigener Verifier im Public-CA-Pfad fest (`tofu::PublicCaVerifier`), der an webpki
  delegiert und nur „unbekannter Aussteller“ in `CertificateError::Other(tofu::UnknownIssuer)` mit dem SHA-256 des
  Leafs umschreibt; `error.rs` erkennt beide Formen weiter als `ERR_TLS_UNKNOWN_ISSUER`. Gepinnt wird über
  `load_or_store`: ein schon anderer Pin bleibt und lehnt ab (Reset in den Einstellungen), ein falsch geformter
  Fingerabdruck ist ein Validierungsfehler. Ohne Fingerabdruck im Fehler öffnet die UI keinen Dialog, sondern zeigt
  den Fehler. Der Test des Public-CA-Pfads nutzt ein rcgen-Leaf, weil die Fixtures CA-Zertifikate sind, die webpki
  als `CaUsedAsEndEntity` ablehnt, bevor es nach dem Aussteller fragt.
- T7: `/cert:tofu` (FreeRDP 2 und 3, `client/common/cmdline.c` und `libfreerdp/crypto/tls.c` nachgelesen): das erste
  Zertifikat speichert FreeRDP ohne Rückfrage; ein geändertes geht in `VerifyChangedCertificateEx`, das bei
  geschlossenem stdin (Passwortpfad, Auth-Check) ablehnt. Der interaktive Pfad erbt stdin der App (aus dem Desktop
  gestartet ohne Terminal) und bleibt unverändert, um die Passwortabfrage dort nicht zu ändern. Die Meldung erkennt
  die Zeilen „host key … has changed“, „REMOTE HOST IDENTIFICATION HAS CHANGED“ und „Certificate for … has changed“
  vor der Connect-Regel; alle drei Pfade (Monitor, Auth-Check, interaktives Ende) nutzen `parse_freerdp_error`.
  Exit-Code von xfreerdp dabei nicht verifiziert, die Meldung hängt nur an der Ausgabe.
- T8: Hostnamen maskiert der Bericht nur im `TERMSRV/`-Eintrag und in den Zeilen von frpc (`[frpc`), dort liegen
  Gateway und Tunnel; überall sonst blieben FreeRDP-Tags (`com.freerdp.core`) und Rust-Pfade sonst unlesbar.
  Dateinamen (`.go`, `.toml`, `.ini`, `.log`, `.json`, `.exe`) bleiben. IPv6 wird nur ersetzt, was als `Ipv6Addr`
  parst (Läufe aus Hex, `:`, `.`, `%`), damit `adminhelper::frpc` und Uhrzeiten bleiben; IPv4 ebenso nur, was als
  `Ipv4Addr` parst. Die Datei schreibt `write_report` mit 0600 und engt eine ersetzte Datei derselben Sekunde ein;
  unter Windows `storage::harden_permissions` wie bei den Exporten.
- T9: `displayUrl()` lässt eine URL ohne Benutzer und Passwort unverändert und gibt sonst `URL.href` ohne beides
  zurück; eine URL ohne Schema verliert ihr `user:pw@` per Text. `toCardMeta` nutzt sie für Web, Liste und
  Schnellzugriff rufen nur noch `toCardMeta`. Die Befehlsvorschau zeigt die URL ebenfalls ohne Zugangsdaten,
  dazu das Dashboard (`Dashboard.svelte`) und die Befehlspalette (`palette.ts`), beide nicht im Plan: Anzeigestellen
  derselben URL. Die Textform schneidet bis zum letzten `@` vor `/?#`, wie der URL-Parser nach `webUrl()` liest.
