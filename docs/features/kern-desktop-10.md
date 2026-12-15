<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-10 — Desktop: Keyring, Enrollment-Ablauf, Antwortkörper und Programmstart

Roadmap: R-1948, R-2039, R-2042, R-2163, R-2164, R-2165, R-2166, R-2167, R-2168, R-2174 (aus dem Projekt-Audit
2026-12-09; Einzelheiten privat). Zeilenangaben `origin/main@e5ecaada7`, alle Pfade unter `apps/desktop/src-tauri/src/`.

## Problem / Motivation
- **R-1948:** Unter Windows schreibt `keyring_store::set` jeden Wert als UTF-16 in einen einzigen Credential-Manager-
  Eintrag (`keyring_store.rs:164-167`, `password.rs:1213-1226`). Das Limit liegt bei 2560 Bytes (1280 UTF-16-Einheiten).
  `enroll|cert` (Leaf + Intermediate) und `enroll|ca` (Intermediate + Root, bei einer Root-Erneuerung zwei Roots) sind
  größer. Das Enrollment scheitert deshalb nach dem Einlösen des Tokens (`enrollment.rs:350-352`). Kommentar
  `enrollment.rs:33` und ADR 0001 (D10, Zeile 378) haben nur Schlüssel plus ein Leaf in ASCII gemessen.
- **R-2039:** `enroll_with_token` löst das Token ein (`redeem`, `enrollment.rs:720`) und löscht danach die alte Identität
  (`replace_identity`, `enrollment.rs:729`). Ein gesperrter oder fehlender Keyring fällt erst dann auf. Das Token ist
  dann verbraucht, und das Gerät hat keine Identität mehr.
- **R-2042:** Keyring-Aufrufe blockieren den Thread (unter Linux D-Bus). Sie laufen trotzdem auf Workern der
  async-Laufzeit: im TLS-Handshake (`tofu.rs:239-263`), beim ersten Lesen der Identität (`enrollment.rs:258-275`), bei
  der Erneuerung (`store_identity`, `enrollment.rs:867`) und beim Enrollment (`enrollment.rs:729-734`). Nur
  `reset_identity` nutzt `off_worker` (`enrollment.rs:557`).
- **R-2163:** Scheitert das Lesen der Identität, liefert `held_identity_with` (`enrollment.rs:284-292`) `None`, und
  `client_for` baut einen Client ohne Client-Zertifikat und CA-Pin. Der Nutzer sieht dann „nicht registriert“ statt
  des Keyring-Fehlers.
- **R-2164:** In `proxy.rs` (Fehler- und Erfolgskörper), `auth.rs` (Login, `/me`) und im Enrollment und Renew
  (`enrollment.rs:792-797`, `855-860`) werden Antwortkörper ohne Größengrenze und ohne Gesamtfrist gelesen.
  `http_client::read_bounded` gibt es schon.
- **R-2165:** `held_identity()` klont bei jedem Aufruf den Schlüssel-PEM (`enrollment.rs:262`). `KeyAndCsr`
  (`enrollment.rs:104`), die Sitzung mit ihren Tokens (`session.rs:137-139`) und das frpc-Admin-Passwort
  (`frpc.rs:109`) werden nicht genullt. `zeroize` ist schon eine Abhängigkeit.
- **R-2166:** `write_secret` (`frpc.rs:15-32`) setzt 0600 nur beim Anlegen und folgt Symlinks. `export_identity`
  (`frpc.rs:399-404`) legt den Schlüssel unter Windows ohne eigene ACL ab.
- **R-2167:** `EnrollGrant` (`enrollment.rs:47`) und `EnrollRequest` (`enrollment.rs:58`) tragen das Token und leiten
  `Debug` ab.
- **R-2168:** Scheitert `fetch_me` nach einem erfolgreichen Login (`auth.rs:94-96`), verfallen die frischen Tokens nur
  lokal; der Server meldet sie nicht ab.
- **R-2174:** `which()` lässt nur absolute PATH-Einträge gelten (`terminal.rs:34-35`). Gestartet wird danach trotzdem
  per Name: `detect_rdp_binary` (`connection/rdp.rs:260-270`) mit den Starts in `rdp.rs:389, 646, 694, 792`, dazu
  `mstsc` (`rdp.rs:244`), `ssh -G` (`ansible.rs` in `jump_chain`) und `hostname` (`connection/sessions.rs:84`).

## Ziel & Nicht-Ziele
- **R-1948:** Im Windows-Zweig von `keyring_store` gehen Werte über 1280 UTF-16-Einheiten transparent in nummerierte
  Teile (`<key>|part|<i>`). Der Haupteintrag trägt eine Kopfzeile mit Teilezahl und wird zuletzt geschrieben. Lesen setzt
  die Teile zusammen; fehlt ein Teil oder passt die Zahl nicht, ist das ein Lesefehler (`try_get` `Err`, `get` `None`),
  kein „kein Eintrag“. Löschen räumt die Teile mit ab, Überschreiben auch überzählige Teile. Kleine Werte bleiben
  unverändert ein Eintrag, also bleibt jeder bestehende Eintrag lesbar. Linux und macOS bleiben unberührt. Die
  Teilungslogik ist plattformunabhängig und wird auf jeder Plattform getestet (Doppel mit 2560-Byte-Grenze), die echte
  Ablage im Windows-CI-Job.
- **R-2039:** Vor dem Einlösen prüft `enroll_with_token`, dass der Keyring schreiben, lesen und löschen kann: ein
  Probe-Eintrag in Länge einer Kette unter dem Workspace-Präfix. Scheitert die Probe, bleibt das Token unverbraucht.
- **R-2042:** Keyring-Aufrufe aus async-Funktionen laufen über `off_worker` (`spawn_blocking`). Die synchronen Stellen
  im Handshake und im ersten Lesen der Identität gehen über einen Helfer, der auf einer Multi-Thread-Laufzeit
  `block_in_place` nutzt und sonst direkt ruft.
- **R-2163** (verschoben in kern-desktop-11, T4 wartet auf eine Entscheidung): Ein Lesefehler der Identität wird nicht mehr zu „nicht registriert“. `build_client` gibt den Keyring-Fehler
  zurück (`AppError::Keyring`), `is_enrolled` bleibt dabei falsch. `build_client_without_identity` bleibt unberührt.
- **R-2164:** Alle genannten Antworten gehen über `read_bounded` mit festen Grenzen (Auth/Enrollment 64 KiB, Proxy
  16 MiB) und der Gesamtfrist. Die Fehlertexte bleiben in Form und Code gleich.
- **R-2165:** Die gehaltene Identität liegt als `Arc` im Cache, Schlüssel-PEM als `Zeroizing<String>`. Dazu
  `Zeroizing` für `KeyAndCsr::key_pem`, die Tokens der Sitzung und das frpc-Admin-Passwort. Öffentliche Signaturen
  ändern sich nur so weit wie nötig.
- **R-2166:** Unter Unix öffnet `write_secret` mit `O_NOFOLLOW` und setzt 0600 auch auf eine bestehende Datei
  (`fchmod`). Unter Windows bekommt die Schlüsseldatei eine geschützte DACL nur für den aktuellen Benutzer. Ein
  Symlink an der Stelle ist ein Fehler.
- **R-2167:** Eigene `Debug`-Implementierungen schwärzen das Token.
- **R-2168:** Scheitert `/me`, meldet der Login die frischen Tokens am Server ab (`notify_server_logout`, best effort)
  und gibt den ursprünglichen Fehler zurück.
- **R-2174:** `detect_rdp_binary` liefert den gefundenen `PathBuf`; `freerdp_major` vergleicht den Dateinamen.
  `mstsc`, `ssh` (für `ssh -G`) und `hostname` starten über den Pfad aus `which()`.
- **Nicht-Ziel:** ein anderes Speicherformat unter Linux/macOS, Dateien statt Keyring, eine Migration (unter Windows
  konnte eine Kette bisher nie gespeichert werden).

## Betroffene Komponenten & Dateien
Nur `apps/desktop/src-tauri/` (`desktop-rs`): `keyring_store.rs`, `password.rs`, `enrollment.rs`, `tofu.rs`,
`http_client.rs`, `proxy.rs`, `auth.rs`, `session.rs`, `frpc.rs`, `terminal.rs`, `connection/rdp.rs`, `ansible.rs`,
`connection/sessions.rs`; dazu ADR 0001, die Entwickler-Doku zum Desktop (DE+EN) und `changelog.d/kern-desktop-10.md`.

## Datenmodell / API / Migrationen
Keine Server-API, kein Tauri-Command, keine Migration. Windows-Keyring: neues Format nur für Werte, die bisher gar
nicht gespeichert werden konnten.

## Externe Integrationen
Windows Credential Manager (`CredWriteW`, `CRED_MAX_CREDENTIAL_BLOB_SIZE` = 5*512,
https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw), tokio `block_in_place`
(https://docs.rs/tokio/latest/tokio/task/fn.block_in_place.html), Windows-DACL (`SetNamedSecurityInfoW`).

## Trade-offs & Alternativen
- R-1948: ein Eintrag je Zertifikat (Vorschlag im Bericht) ändert das Format auf allen Plattformen und braucht ein Lesen
  des Altbestands. Die transparente Teilung im Windows-Zweig hält alle Aufrufer und Linux/macOS unverändert.
  **Empfehlung: Teilung.**
- R-2042: alle Keyring-Leser async zu machen würde den rustls-Verifier (synchron) nicht erreichen. `block_in_place`
  deckt beide Fälle mit einem Helfer ab.

## Risiken & Rollback
- Absturz zwischen Teilen und Haupteintrag (R-1948): Der Haupteintrag wird zuletzt geschrieben. Bis dahin gilt der alte
  Wert oder „kein Eintrag“, nie ein halber. Überzählige Teile werden nach dem Haupteintrag gelöscht.
- `block_in_place` auf einer `current_thread`-Laufzeit würde panicken. Der Helfer prüft deshalb `runtime_flavor`.
- Rollback: Jede Task ist ein Commit und einzeln revertierbar.

## Doku-Impact
ADR 0001 (D10, V4-Folgerung) mit den echten Größen und der Teilung; Entwickler-Doku Desktop (DE+EN, Abschnitt Keyring:
Teilung unter Windows); `changelog.d/kern-desktop-10.md`.

## Offene Fragen
Keine aus Kevins Bereich. R-1948 ändert keinen bestehenden Datenbestand (unter Windows schlug das Schreiben bisher fehl).
Die Abnahme auf echtem Windows ersetzt der CI-Job `rust-windows`; eine Windows-Box gibt es im Pool nicht.
