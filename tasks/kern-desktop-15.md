# Desktop-Dateien über Versionen hinweg, Identität fail-closed — Task-Ledger
Status: geplant · Branch: feature/kern-desktop-15 · Review: pro Task
Spec: docs/features/kern-desktop-15.md (Roadmap R-2046, R-2163)
Heavy: none — Dateiformat und Client-Wahl sind über Unit-Tests der Rust-Module belegt; kein Journey-, Stack-, Gateway- oder Install-Pfad ändert sich
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — prefs.json und workspace.json: erhalten, was diese Version nicht ändert  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/workspace.rs
Änderung: R-2046. Ein Schreibweg, der den Wert auf der Platte, dessen Rundlauf durch den Typ und den neuen Wert vergleicht und schreibt, was diese Version nicht geändert hat (unbekannte und verschachtelte Felder, nicht verstandene Werte), plus `schemaVersion` (1, eine höhere bleibt). `save_settings_in` und `Meta::store` nutzen ihn; die Enum-Felder von `Prefs` lesen einen unbekannten Wert als Default. Tests: unbekanntes Feld bleibt, unbekannter Enum-Wert liest und bleibt, Änderung und Löschen gelten, höhere Version bleibt.
Beweis: storage.rs read_json_or_default und Prefs mit strengen Enums (Audit DSB-08); der Test mit unbekanntem Enum-Wert ist vor dem Fix rot.
Dedup-Key: bug:desktop:storage.rs:audit-2026-12-09-dsb-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- storage
Doku: → T4

### T2 — Verbindungen: unbekannte Felder und unlesbare Einträge bleiben  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/storage.rs
Änderung: R-2046. `load_connections_in` liest die Einträge einzeln und lässt nicht lesbare aus (Warnung im Log); `save_connections_in` paart die Einträge über `id` mit der Datei, übernimmt Unverändertes wie T1 und hängt nicht lesbare Einträge unverändert an; `set_aside_if_unreadable` legt nur noch eine Datei beiseite, die kein JSON-Array ist. Tests: unbekanntes Feld je Eintrag bleibt, Eintrag mit unbekannter Art lädt die übrigen und bleibt beim Speichern, gelöschter Eintrag bleibt weg.
Beweis: storage.rs load_connections_in/set_aside_if_unreadable (Audit DSB-08); der Test mit unbekannter Art ist vor dem Fix rot.
Dedup-Key: bug:desktop:storage.rs:audit-2026-12-09-dsb-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- storage
Doku: → T4
Abhängt von: T1

### T3 — Keyring-Lesefehler der Identität: fail-closed  [ ]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs
Änderung: R-2163. `held_identity` gibt den Lesefehler weiter, `enrolled_state()` liefert `Result<bool>`, und `http_client` nimmt es mit `?`: ein Aufruf, der die Identität will, endet mit einer Meldung, die den Keyring nennt, statt ohne Zertifikat zu senden. Übrige Leser (Fingerprint, Anzeige) behalten ihr Verhalten. Test mit einem Keyring, der beim Lesen scheitert.
Beweis: enrollment.rs held_identity_with gibt bei Err None (Audit DSA-08).
Dedup-Key: ref:desktop:enrollment.rs:audit-2026-12-09-dsa-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enroll
Doku: → T4

### T4 — Doku und Changelog  [ ]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-15.md
Änderung: Dateien-Abschnitt der Entwicklerseite DE+EN (Schemaversion, Erhalt-Regel, nicht gezeigte Einträge, fail-closed bei Keyring-Lesefehler); Changelog-Fragment (Fixed, umlautfrei).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-15.md
Task-Review: am Ende

## Entscheidungen
