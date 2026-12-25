<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-9 — Desktop: Härtung von Laufzeitdateien, Exporten, Eingaben und TLS-Vertrauen

Roadmap: R-1966, R-1967, R-1969, R-2040, R-2041, R-2044, R-2047, R-2048, R-2052, R-2070 (Härtung aus dem
Projekt-Audit 2026-12-09; Einzelheiten privat). Zeilenangaben `origin/main@970875b74`.

## Problem / Motivation
- **R-1966:** Die Laufzeitdateien des Tunnels (`workspaces/<id>/run/`) und ein noch laufendes frpc eines Prozesses,
  der ohne geordnetes Ende stoppte, räumt erst die erste Reconciliation nach einem Sign-in auf
  (`apps/desktop/src-tauri/src/frpc.rs:1346`, hinter `fetch_visitor_bundle` in `refresh_tunnel`, `frpc.rs:1544`).
  Unter Windows liegt `run/` im roamenden Datenverzeichnis (`workspace.rs:198`).
- **R-1967:** `export_browser_p12` und `write_export_csv` (`commands.rs:272-286`, `storage.rs:697-721`) nehmen den
  Zielpfad aus der WebView; die SFTP-Kommandos öffnen den Speichern-Dialog dagegen in Rust.
- **R-1969:** Der SSH-Schlüsselpfad einer Verbindung wird nur auf `..` geprüft (`validation.rs:112-117`).
- **R-2040:** Die HTTP-Clients folgen Weiterleitungen ohne eigene Politik (`http_client.rs:74-79`).
- **R-2041:** Der Vertrauensdialog beim ersten Kontakt (`ui/src/components/Login.svelte:449`) zeigt keinen
  Fingerabdruck; gepinnt wird, was die nächste Verbindung präsentiert (`tofu.rs:341-343`).
- **R-2044:** Der Diagnosebericht (`diagnostics.rs:22-68`) trägt mehr als nötig (Home-Pfad, Hostnamen, Adressen) und
  entsteht mit Standardrechten.
- **R-2047:** Die Host-Prüfung (`validation.rs:15-29`) läuft vor dem Abnehmen der eckigen Klammern, die das
  Ansible-Inventar und `ssh -G` vornehmen (`ansible.rs:346-352`, `436-441`, `480-486`).
- **R-2048:** `trust_cert` heißt beim OS-RDP-Client unter Linux „Zertifikat nicht prüfen“ (`connection/rdp.rs:313-315`).
- **R-2052:** Das Ansible-Run-Verzeichnis (`ansible.rs:142-173`) bleibt im Windows-Zweig des externen Terminals
  (`ansible.rs:887-898`) und nach einem harten Ende liegen; kein Sweep wie bei `.rdp` (`connection/rdp.rs:906`).
- **R-2070:** Web-URLs mit Benutzer und Passwort stehen in Tabelle, Inspektor-Kopf, Schnellzugriff und Server-Tab
  ungekürzt (`ConnectionInspector.svelte:105-136`, `ConnectionTable.svelte:127`, `QuickAccess.svelte:50`,
  `infra/tabs/ConnectionsTab.svelte:65`).

## Ziel & Nicht-Ziele
- Ziel: Laufzeitdateien und ein hinterlassenes frpc gehen beim Start des Workspace-Prozesses, ohne Sitzung, unter dem
  `RefreshLock`; unter Unix beenden SIGTERM/SIGINT/SIGHUP frpc geordnet; unter Windows liegt `run/` lokal
  (`app_local_data_dir`), das alte `run/` im roamenden Verzeichnis wird einmal entfernt.
- Ziel: Beide Export-Kommandos öffnen den Speichern-Dialog selbst und verlieren `dest_path`; `dialog:allow-save` fällt
  aus der Capability, falls kein anderer Aufrufer ihn braucht; die p12-Datei entsteht mit 0600.
- Ziel: Schlüsselpfade nur als lokale Pfade (kein `\\`/`//`-Präfix, kein führendes `-`, keine Steuerzeichen, kein
  `..`); gemappte Laufwerke bleiben erlaubt (Kevin 2026-12-09).
- Ziel: Weiterleitungen nur auf denselben Ursprung (Schema, Host, Port).
- Ziel: Der Vertrauensdialog zeigt den SHA-256-Fingerabdruck des präsentierten Server-Zertifikats; „Vertrauen“
  pinnt genau diesen Wert, nicht das Zertifikat der nächsten Verbindung (Kevin 2026-12-09).
- Ziel: Diagnosebericht ohne Home-Präfix, Hostnamen und IP-Adressen, Datei mit 0600.
- Ziel: Host nach dem Entklammern gegen dasselbe Positivmuster wie der Jump-Host; `ssh -G` mit `--` vor dem Host.
- Ziel: `trust_cert` heißt unter Linux „beim ersten Kontakt merken“ (xfreerdp `/cert:tofu`), mstsc unverändert
  (Kevin 2026-12-09).
- Ziel: Ansible-Run-Verzeichnisse toter Prozesse gehen beim Workspace-Start; der Windows-Zweig räumt nach dem Lauf.
- Ziel: Eine Funktion `displayUrl()` in `ui/src/lib/models/connection.ts` für jede Anzeige einer Web-URL; Suche und
  Filter treffen weiter die gespeicherte URL.
- Nicht-Ziel: frpc per eigenem Spawn an den Elternprozess binden (`PR_SET_PDEATHSIG`); der Start-Sweep deckt Absturz
  und SIGKILL ab dem nächsten Start ab. Ein eigener Spawn ersetzte den Ereigniskanal des Shell-Plugins und gehört zu
  R-0712.
- Nicht-Ziel: Root-Fingerabdruck im Enrollment-Token (Token-Format, Server); Kevin 2026-12-09: nicht in diesem Zug.
- Nicht-Ziel: Server-Seite des Schlüsselpfads (wer `keyPath` setzen darf); dafür eine eigene Roadmap-Zeile.

## Betroffene Komponenten & Dateien
`apps/desktop/src-tauri/src/` (`frpc.rs`, `main.rs`, `workspace.rs`, `storage.rs`, `commands.rs`, `validation.rs`,
`connection/ssh.rs`, `http_client.rs`, `tofu.rs`, `error.rs`, `diagnostics.rs`, `ansible.rs`, `connection/rdp.rs`),
`apps/desktop/src-tauri/capabilities/default.json`, `apps/desktop/ui/src/` (`lib/bridge/index.ts`,
`components/Login.svelte`, `lib/models/connection.ts`, die vier Anzeigestellen und die Export-Aufrufer, i18n),
`docs/developer/desktop.html` + EN, `changelog.d/kern-desktop-9.md`.

## Datenmodell / API / Migrationen
- Tauri-IPC: `export_browser_p12(password)` und `write_export_csv(name, content)` geben `Option<String>` zurück (der
  gewählte Pfad oder `None` bei Abbruch); Web/Desktop-Typen nur im Desktop (`ui/src/lib/bridge`). Ein neues Kommando
  zum Pinnen des bestätigten Fingerabdrucks, Name im Build; `capabilities.rs`/`build.rs` prüfen die Liste.
- Keine Server-API, keine Migration. Die Laufzeitdateien unter Windows ziehen um (Laufzeitdaten, nichts Bleibendes).
- Verbindungen mit einem Schlüsselpfad außerhalb der neuen Regel verwirft der Sync wie andere ungültige Einträge
  (`sanitize_synced_connections`).

## Externe Integrationen
- reqwest 0.13 `redirect::Policy::custom` (https://docs.rs/reqwest/latest/reqwest/redirect/struct.Policy.html).
- FreeRDP `/cert:` (`tofu`, `ignore`, `deny`, `fingerprint`), FreeRDP 2 und 3 im Build in der offiziellen Doku bzw.
  `xfreerdp /help` nachlesen (https://github.com/FreeRDP/FreeRDP/wiki/CommandLineInterface-(1.1-and-later)).
- Tauri-Dialog-Plugin `blocking_save_file` (wie die SFTP-Kommandos, `commands.rs:1184`).
- tokio `signal::unix` (Feature `signal`), falls noch nicht aktiv.

## Trade-offs & Alternativen
- R-1966: Start-Sweep plus Signal-Handler statt eigenem Spawn. **Empfehlung**: klein, deckt Absturz ab dem nächsten
  Start; das Restfenster bis dahin bleibt (Nicht-Ziel).
- R-2041: Fingerabdruck kommt mit dem Fehler `ERR_TLS_UNKNOWN_ISSUER` (der Public-CA-Verifier hält das Leaf fest) statt
  über eine eigene Probe-Verbindung. **Empfehlung**: kein zweiter Verbindungsaufbau, und der angezeigte Wert ist genau
  der, der gepinnt wird.
- R-2048: `/cert:tofu` statt eigenem Fingerabdruck-Speicher in der App. **Empfehlung** (Kevin 2026-12-09); FreeRDP
  hält die bekannten Zertifikate selbst, ein Wechsel am Ziel endet mit einer Meldung.
- R-2070: eine Funktion an allen Anzeigestellen statt Kürzen beim Speichern; die gespeicherte URL bleibt unverändert.

## Risiken & Rollback
- R-2040: Installationen hinter einer Weiterleitung auf einen anderen Ursprung sehen einen 3xx-Fehler; die Meldung
  nennt das.
- R-1969/R-2047: bestehende Verbindungen mit Werten außerhalb der Regeln lassen sich nicht mehr öffnen; der Sync
  verwirft sie mit Log-Zeile.
- R-2048: nach einem Zertifikatswechsel am RDP-Ziel verweigert xfreerdp; die Meldung muss das sagen.
- Jede Task ist einzeln zurücknehmbar.

## Doku-Impact
`docs/developer/desktop.html` + EN: Laufzeitdateien und Aufräumen, Vertrauensdialog mit Fingerabdruck, Weiterleitungen,
Schlüsselpfad- und Host-Regeln, Bedeutung von `trust_cert`, Diagnosebericht. `changelog.d/kern-desktop-9.md` unter
`### Security` und `### Changed`, neutral.

## Offene Fragen
Keine; Kevin hat am 2026-12-09 entschieden: UNC-Schlüsselpfade ablehnen, `trust_cert` unter Linux als TOFU, Fingerabdruck
im Vertrauensdialog ohne Token-Änderung.
