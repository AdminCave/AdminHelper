<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-22 — Die großen Rust-Dateien des Desktops nach Zuständigkeit schneiden

**Problem:**
- R-0727: Inline-Tests machen `frpc.rs`, `launcher.rs`, `enrollment.rs`, `password.rs`, `commands.rs`, `workspace.rs`,
  `migration.rs` und `storage.rs` zu 50 bis 80 % aus (4873 bis 1595 Zeilen).
- R-0713: Dieselbe Zeile „Datei mit 0600 öffnen“ steht in `port_registry.rs`, `workspace.rs`, `migration.rs`,
  `password.rs`, `storage.rs` und `rdp_embedded/openh264.rs`. Atomar ersetzt wird auf mehrere Arten: mit und ohne
  fsync, mit festem und mit eigenem Temp-Namen.
- R-0711: `password.rs` (1602 Zeilen Produktion) enthält auch den Zugriff auf den Windows Credential Manager, und
  `keyring_store.rs` und `password.rs` hängen voneinander ab. 37-mal steht `cfg_attr(not(windows), allow(dead_code))`.
  `connection/rdp.rs` mischt beide Plattformen.
- R-0712: `frpc.rs` (1736) vereint Konfigurationsprüfung, Dateien, Prozess und Abgleich, `launcher.rs` (938) Anlegen,
  Löschen und Prozessstart.
- R-0729: `enrollment.rs` hat 1585 Zeilen Produktion.

**Ziel:** Jede Datei trägt eine Zuständigkeit, Tests liegen in eigenen Dateien. Code wird verschoben, nicht
umgeschrieben: die Tests bleiben dieselben, ihre Zahl auch.

**Nicht-Ziele:**
- `workspace.rs` (498 Zeilen Produktion) und `SettingsModal.svelte` (17) sind seit dem Audit klein genug; kein Schnitt.
- `MonitoringTab.svelte` (636, davon 277 Skript): geprüft, bleibt. Die drei Teile (Checks, Vorlagen, Wartung) laden
  gemeinsam, und die Schritte P2d bis P2f des Monitoring-Programms bauen an dieser Oberfläche.
- `commands.rs` behält seinen Produktionsteil. Andere Dateien mit Inline-Tests bleiben, wie sie sind.
- `frpc::write_secret` und `ansible::create_temp_file` bleiben eigene Funktionen: das eine lehnt Links ab und setzt unter
  Windows eine eigene DACL, das andere verlangt eine neue Datei.

**Zuschnitt:**

| Heute | Danach |
|---|---|
| `X.rs` mit `mod tests { … }` | `X.rs` mit `mod tests;` und `X/tests.rs` |
| 0600-Öffnen und atomares Ersetzen je Datei | `fsutil.rs`: `private_options`, `open_lock`, `fill_private`, `write_atomic` (Temp mit PID, fsync, rename) |
| `password.rs` | `password.rs`, `password/index.rs` (`secrets.json`), `password/termsrv.rs`, `password/termsrv_windows.rs`, `credman.rs` (nur Windows) |
| `connection/rdp.rs` | `connection/rdp.rs`, `connection/rdp/unix.rs`, `connection/rdp/windows.rs`, `connection/rdp/file.rs` (Inhalt der `.rdp`-Datei) |
| `frpc.rs` | `frpc.rs`, `frpc/config.rs`, `frpc/files.rs`, `frpc/process.rs`, `frpc/reconcile.rs` |
| `launcher.rs` | `launcher.rs`, `launcher/edit.rs`, `launcher/delete.rs`, `launcher/spawn.rs` |
| `enrollment.rs` | `enrollment.rs`, `enrollment/{csr,identity,client,reset,renew,export}.rs` |

**Datenmodell, API, Migrationen:** keine Änderung. Tauri-Befehle, Dateinamen und Dateiformate bleiben.

**Gewollte Verhaltensänderungen:** der Umgang mit einer unlesbaren Portkarte (T9, unten). Und `write_json_pretty` (Unix)
und die Portkarte schreiben ihre Datei mit fsync vor
dem Umbenennen, wie die übrigen Dateien schon. Unter Windows schreibt `write_json_pretty` weiter in die bestehende Datei
(ihre ACL bleibt); die Portkarte ersetzt dort die Datei und gibt ihr wie `prefs.json` eine eigene ACL (ein `icacls`-Lauf
je Änderung der Karte).

**Risiken & Rollback:** Verschobene Windows-Zweige kompiliert nur der CI-Job `rust-windows`; er muss vor dem Merge
gelaufen sein. Sichtbarkeiten wachsen höchstens auf `pub(super)` oder `pub(crate)`. Rollback je Task: Revert.

**Doku-Impact:** `docs/developer/desktop.html` (Dateinamen, T8; Portkarte, T9) und `docs/admin/frp-tunnel.html` (Meldung, T9), je DE+EN.

**Entschieden (Kevin 2026-12-31):**
1. `enrollment/*`, `frpc/*`, `credman.rs`, `password.rs` und `password/*` kommen in die Liste der Risikopfade
   (`scripts/dev/review-risk.txt`, T5), sonst fielen die neuen Dateien aus der Sicherheitsprüfung.
2. Ist die Portkarte nicht lesbar (T9; bisher galt sie als leer), legt der nächste Tunnelabgleich die kaputte Datei
   beiseite und baut die Karte neu auf; bis dahin lehnt die App Verbindungen zu Adressen dieses Rechners mit einer
   Meldung ab, alle anderen Verbindungen gehen weiter.
