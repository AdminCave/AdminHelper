<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-10 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-10 · Review: pro Task
Spec: docs/features/kern-desktop-10.md (Roadmap R-1948, R-2039, R-2042, R-2163, R-2164, R-2165, R-2166, R-2167, R-2168, R-2174)
Heavy: linux-full — Desktop-Journeys (Login, Enrollment, TOFU-Handshake, Tunnel); Windows über die CI-Jobs rust-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

Zeilenangaben `origin/main@e5ecaada7`, Pfade unter `apps/desktop/src-tauri/src/`. Jede Task: erst der rote Test, dann
der Fix; `security` je Task (Enrollment, Keyring, TLS).

### T1 — Große Keyring-Werte unter Windows in Teilen ablegen (R-1948)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-10.md, apps/desktop/src-tauri/src/password.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @b0de3c476 2026-12-14T13:32:53+01:00
Review: approve (.ah-out/review/kern-desktop-10/T1.verdict.json)
Änderung: Eine plattformunabhängige Teilungslogik in `keyring_store` (über Lese-, Schreib- und Löschfunktionen
parametrisiert) legt Werte über 1280 UTF-16-Einheiten in `<key>|part|<i>` ab. Der Haupteintrag trägt einen Kopf mit
Teilezahl und wird zuletzt geschrieben; überzählige alte Teile gehen danach. Lesen setzt zusammen, ein fehlender Teil
ist ein Lesefehler; Löschen räumt die Teile ab. Nur der Windows-Zweig (`os_set`/`os_get`/`os_try_get`/`os_delete`)
nutzt sie. Kommentar `enrollment.rs:33` berichtigen. Tests: ein Doppel mit 2560-Byte-Grenze lehnt eine echte
Zwei-Zertifikat-Kette ohne Teilung ab (rot) und speichert, liest und löscht sie mit Teilung; ein fehlender Teil ergibt
`Err`; Überschreiben mit kürzerem Wert lässt keine Teile zurück; ein kleiner Wert bleibt ein Eintrag.
Beweis: Audit 2026-12-09 DSA-01, main@970875b74 password.rs:1213-1226 (ein `CredWriteW` ohne Längenprüfung)
Dedup-Key: bug:desktop:enrollment.rs:audit-2026-12-09-dsa-01
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-10.md · → T10

### T2 — Keyring vor dem Einlösen des Tokens prüfen (R-2039)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-10.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @07959eaed 2026-12-14T13:40:32+01:00
Review: approve (.ah-out/review/kern-desktop-10/T2.verdict.json)
Änderung: `enroll_with_token` schreibt vor `redeem` einen Probe-Eintrag in Kettenlänge unter dem Workspace-Präfix,
liest ihn zurück und löscht ihn. Scheitert ein Schritt, endet die Funktion mit dem Keyring-Fehler, ohne den
Endpunkt zu kontaktieren. Test: ein Keyring, der Schreiben verweigert, lässt den Enroll-Endpunkt (Testserver)
unberührt und die alte Identität stehen.
Beweis: Audit 2026-12-09 DSA-03, main@970875b74 enrollment.rs:716-734
Dedup-Key: bug:desktop:enrollment.rs:audit-2026-12-09-dsa-03
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-10.md
Abhängt von: T1

### T3 — Keyring-Aufrufe nicht auf async-Workern (R-2042)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/tofu.rs, apps/desktop/src-tauri/src/enrollment.rs, changelog.d/kern-desktop-10.md, apps/desktop/src-tauri/Cargo.toml
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @2da58aced 2026-12-14T13:47:58+01:00
Review: approve (.ah-out/review/kern-desktop-10/T3.verdict.json)
Änderung: Ein Helfer `keyring_store::blocking` ruft auf einer Multi-Thread-Laufzeit über `block_in_place`, sonst
direkt. Ihn nutzen `KeyringPinStore` (Lesen und Schreiben im Handshake) und `held_identity`. `enroll_with_token` und
`renew` schreiben über `off_worker`. Test: Der Helfer läuft auf `current_thread` und auf `multi_thread` ohne Panik,
und ein blockierender Lesevorgang hält auf `multi_thread` einen parallelen Task nicht auf.
Beweis: Audit 2026-12-09 DSA-06, main@970875b74 tofu.rs:243-263
Dedup-Key: bug:desktop:tofu.rs:audit-2026-12-09-dsa-06
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-10.md

### T4 — Lesefehler der Identität nicht als „nicht registriert“ (R-2163)  [~] (verschoben in kern-desktop-11: wartet auf Kevins Entscheidung fail-closed ohne Secret Service)
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs, changelog.d/kern-desktop-10.md
Änderung: Es gibt eine Lesefunktion, die den Keyring-Fehler weitergibt. `client_for` mit Identität bricht damit ab
(`AppError::Keyring`), statt den Client ohne Zertifikat und Pin zu bauen. `is_enrolled` und `load_identity` bleiben bei
`None`. Test: Liefert die Lesefunktion `Err`, bricht `client_for` mit dem Keyring-Fehler ab; ohne Eintrag baut es wie
bisher.
Dedup-Key: ref:desktop:enrollment.rs:audit-2026-12-09-dsa-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T5 — Antwortkörper begrenzt lesen (R-2164)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/proxy.rs, apps/desktop/src-tauri/src/auth.rs, apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs, changelog.d/kern-desktop-10.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @813b829fb 2026-12-14T14:00:03+01:00
Review: approve (.ah-out/review/kern-desktop-10/T5.verdict.json)
Änderung: Login-, `/me`-, Refresh-, Enrollment- und Renew-Antworten (Fehler- und Erfolgskörper) gehen über
`read_bounded` (64 KiB), Proxy-Antworten auch (16 MiB). JSON wird aus den gelesenen Bytes geparst, die Fehlerformen
bleiben gleich. Test: Je Pfad ein Testserver mit zu großem Körper führt zur Größenmeldung statt zum vollen Lesen.
Dedup-Key: ref:desktop:proxy.rs:audit-2026-12-09-dsa-09
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (interne Grenze, gleiche Fehlerform)

### T6 — Geheimnisse nullen, Identität nicht klonen, Token aus Debug (R-2165, R-2167)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/session.rs, apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/src/notifications.rs, apps/desktop/src-tauri/src/proxy.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @64865cb62 2026-12-14T14:10:53+01:00
Review: approve (.ah-out/review/kern-desktop-10/T6.verdict.json)
Änderung: Die gehaltene Identität wird als `Arc` geteilt, der Schlüssel liegt als `Zeroizing<String>`; `KeyAndCsr`,
die Tokens der Sitzung und das frpc-Admin-Passwort kommen in `Zeroizing`. `EnrollGrant` und `EnrollRequest` bekommen
ein eigenes `Debug` ohne Token. Tests: `format!("{:?}")` beider Strukturen enthält das Token nicht; zwei Aufrufe von
`held_identity` teilen denselben `Arc` (`Arc::ptr_eq`).
Dedup-Key: ref:desktop:enrollment.rs:audit-2026-12-09-dsa-10
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (Speicherhygiene ohne sichtbares Verhalten)

### T7 — write_secret: kein Symlink, Rechte auch auf bestehender Datei, Windows-ACL (R-2166)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/frpc.rs, apps/desktop/src-tauri/Cargo.toml, apps/desktop/src-tauri/Cargo.lock
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @72a83cd0c 2026-12-14T14:17:11+01:00
Review: approve (.ah-out/review/kern-desktop-10/T7.verdict.json)
Änderung: Unter Unix wird mit `O_NOFOLLOW` geöffnet, danach `set_permissions(0600)` auf der offenen Datei. Unter
Windows: Ein Symlink an der Stelle ist ein Fehler, danach bekommt die Datei eine geschützte DACL nur für den aktuellen
Benutzer (`SetNamedSecurityInfoW`, nötige windows-Features in `Cargo.toml`). Tests (Unix): Eine bestehende 0644-Datei
ist danach 0600, ein Symlink an der Stelle ist ein Fehler, und das Ziel bleibt unverändert. Windows: Die DACL hat genau
einen ACE für den aktuellen Benutzer (CI `rust-windows`).
Dedup-Key: ref:desktop:frpc.rs:audit-2026-12-09-dsa-11
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T10

### T8 — Login meldet Tokens ab, wenn /me scheitert (R-2168)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/auth.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @58a4d2534 2026-12-14T14:21:00+01:00
Review: approve (.ah-out/review/kern-desktop-10/T8.verdict.json)
Änderung: Scheitert `fetch_me` nach erfolgreichem Login, ruft `login` `notify_server_logout` mit den frischen Tokens
(best effort) und gibt den Fehler von `/me` zurück. Test: Testserver mit 500 auf `/me` sieht danach
`POST /api/auth/logout`.
Dedup-Key: ref:desktop:auth.rs:audit-2026-12-09-dsa-14
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (Server-Abmeldung ohne sichtbare Änderung)

### T9 — Programme über den gefundenen Pfad starten (R-2174)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/connection/sessions.rs, apps/desktop/src-tauri/src/terminal.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @00e19a2d3 2026-12-14T14:25:25+01:00
Review: approve (.ah-out/review/kern-desktop-10/T9.verdict.json)
Änderung: `detect_rdp_binary` gibt den `PathBuf` aus `which()` zurück; die Starts in `rdp.rs` nutzen ihn,
`freerdp_major` prüft den Dateinamen. `mstsc`, `ssh -G` und `hostname` starten über `which()`; fehlt das Programm,
bleibt das heutige Verhalten (Fehler bzw. kein Name). Test: Liegt im relativen PATH-Eintrag `xfreerdp3`, im
absoluten nur `xfreerdp`, liefert `detect_rdp_binary` den absoluten Pfad, und `freerdp_major` erkennt 3 an einem Pfad.
Dedup-Key: ref:desktop:rdp.rs:audit-2026-12-09-dsc-09
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (gleiches Verhalten, anderer Startpfad)

### T10 — Doku: ADR 0001 und Entwickler-Doku Desktop (DE+EN)  [x]
Komponente: desktop-rs · Dateien: docs/adr/0001-unified-pki-and-secure-deployment.md, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-10.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @a6d75b339 2026-12-14T14:27:59+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: ADR 0001 D10/V4-Folgerung: echte Größen (Ketten in UTF-16 über dem Limit) und die Teilung unter Windows.
Desktop-Doku Abschnitt Keyring: Teilung großer Werte unter Windows, Lesefehler der Identität bricht den Aufbau des
Clients ab, die Schlüsseldatei des Tunnels liegt mit Benutzer-ACL bzw. 0600 ab.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/adr/0001-unified-pki-and-secure-deployment.md · docs/developer/desktop.html · docs/en/developer/desktop.html
Task-Review: am Ende

### T11 — Abschlussprüfung: Teilung im echten Credential Manager testen, Nits (R-1948)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/keyring_store.rs, apps/desktop/src-tauri/src/frpc.rs, docs/developer/desktop.html, docs/en/developer/desktop.html, docs/features/kern-desktop-10.md, changelog.d/kern-desktop-10.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @f6591ac09 2026-12-14T14:45:37+01:00
Review: approve (.ah-out/review/kern-desktop-10/T11.verdict.json)
Änderung: Ein Windows-Test schreibt einen Wert in Kettenlänge über `os_set` in den echten Credential Manager, liest ihn
über `os_try_get` zurück und prüft nach `os_delete`, dass kein Teil bleibt (Fund der Abschlussprüfung). Dazu die Nits:
Doc-Kommentar von `scratch_dir` wieder an die Funktion, Doku ohne „unpassender Teil“, Spec nennt T4 als verschoben,
Changelog-Zeile umbrechen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: docs/developer/desktop.html · docs/en/developer/desktop.html · changelog.d/kern-desktop-10.md
