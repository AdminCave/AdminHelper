# Desktop-Dateien über Versionen hinweg, Identität fail-closed — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-15 · Review: pro Task
Spec: docs/features/kern-desktop-15.md (Roadmap R-2046, R-2163)
Heavy: none — Dateiformat und Client-Wahl sind über Unit-Tests der Rust-Module belegt; kein Journey-, Stack-, Gateway- oder Install-Pfad ändert sich
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — prefs.json und workspace.json: erhalten, was diese Version nicht ändert  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/workspace.rs, apps/desktop/src-tauri/src/models.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- storage) @2a6635243 2026-12-23T11:04:28+01:00
Review: approve (.ah-out/review/kern-desktop-15/T1.verdict.json)
Änderung: R-2046. Ein Schreibweg, der den Wert auf der Platte, dessen Rundlauf durch den Typ und den neuen Wert vergleicht und schreibt, was diese Version nicht geändert hat (unbekannte und verschachtelte Felder, nicht verstandene Werte), plus `schemaVersion` (1, eine höhere bleibt). `save_settings_in` und `Meta::store` nutzen ihn; die Enum-Felder von `Prefs` lesen einen unbekannten Wert als Default. Tests: unbekanntes Feld bleibt, unbekannter Enum-Wert liest und bleibt, Änderung und Löschen gelten, höhere Version bleibt.
Beweis: storage.rs read_json_or_default und Prefs mit strengen Enums (Audit DSB-08); der Test mit unbekanntem Enum-Wert ist vor dem Fix rot.
Dedup-Key: bug:desktop:storage.rs:audit-2026-12-09-dsb-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- storage
Doku: → T4

### T2 — Verbindungen: unbekannte Felder und unlesbare Einträge bleiben  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/storage.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- storage) @fefafae21 2026-12-23T11:11:36+01:00
Review: approve (.ah-out/review/kern-desktop-15/T2.verdict.json)
Änderung: R-2046. `load_connections_in` liest die Einträge einzeln und lässt nicht lesbare aus (Warnung im Log); `save_connections_in` paart die Einträge über `id` mit der Datei, übernimmt Unverändertes wie T1 und hängt nicht lesbare Einträge unverändert an; `set_aside_if_unreadable` legt nur noch eine Datei beiseite, die kein JSON-Array ist. Tests: unbekanntes Feld je Eintrag bleibt, Eintrag mit unbekannter Art lädt die übrigen und bleibt beim Speichern, gelöschter Eintrag bleibt weg.
Beweis: storage.rs load_connections_in/set_aside_if_unreadable (Audit DSB-08); der Test mit unbekannter Art ist vor dem Fix rot.
Dedup-Key: bug:desktop:storage.rs:audit-2026-12-09-dsb-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- storage
Doku: → T4
Abhängt von: T1

### T3 — Keyring-Lesefehler der Identität: fail-closed  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/enrollment.rs, apps/desktop/src-tauri/src/http_client.rs, apps/desktop/src-tauri/src/commands.rs, apps/desktop/src-tauri/src/launcher.rs, apps/desktop/src-tauri/src/sync.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- enroll) @7bfbf4f1e 2026-12-23T11:17:37+01:00
Review: approve (.ah-out/review/kern-desktop-15/T3.verdict.json)
Änderung: R-2163. `held_identity` gibt den Lesefehler weiter, `enrolled_state()` liefert `Result<bool>`, und `http_client` nimmt es mit `?`: ein Aufruf, der die Identität will, endet mit einer Meldung, die den Keyring nennt, statt ohne Zertifikat zu senden. Übrige Leser (Fingerprint, Anzeige) behalten ihr Verhalten. Test mit einem Keyring, der beim Lesen scheitert.
Beweis: enrollment.rs held_identity_with gibt bei Err None (Audit DSA-08).
Dedup-Key: ref:desktop:enrollment.rs:audit-2026-12-09-dsa-08
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- enroll
Doku: → T4

### T4 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-15.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @54897a905 2026-12-23T11:22:51+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Dateien-Abschnitt der Entwicklerseite DE+EN (Schemaversion, Erhalt-Regel, nicht gezeigte Einträge, fail-closed bei Keyring-Lesefehler); Changelog-Fragment (Fixed, umlautfrei).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-15.md
Task-Review: am Ende

## Entscheidungen
- T1: `models::lenient` liest unbekannte Enum-Werte (Prefs: RDP-Modi, Konsolen, rdpClient; TerminalPrefs: theme, cursor) als Default, statt die ganze Datei abzulehnen. Das gilt auch über IPC: ein ungültiger Wert aus dem Webview wird dort zum Default statt zum Fehler. Hingenommen, weil die UI nur bekannte Werte sendet; den Wert von der Platte behält `keep_unchanged`, solange diese Version das Feld nicht ändert.
- T1: Die Gesamtvergleiche in `settings_round_trip_through_the_prefs_and_the_workspace`, `a_save_without_a_base_takes_every_pref` (prefs.json) und `the_meta_round_trips_under_its_wire_names` (workspace.json) erwarten jetzt zusätzlich `schemaVersion`. Das ist eine gewollte Formatänderung, die Tests sind dadurch nicht schwächer.
- T3: Statt eines neuen `enrolled_state()` gibt `is_enrolled()` selbst `Result<bool, AppError>` zurück. Jeder Aufrufer muss den Lesefehler dadurch behandeln, keiner kann ihn still als „nicht enrolled“ lesen. Die Aufrufer sind `http_client` (Anfrage bricht ab), `launcher` (Reset bricht ab) und der Command `is_device_enrolled` (Fehler an die UI). Nur die Anzeige-Leser (`load_identity`, Fingerprints, Ablauf) lesen einen Fehler weiter als „keine Identität“ (`shown_identity`). Die Anfrage, die die Identität braucht, meldet den Fehler selbst.
- T3: Auch `device_identity` (Command der Einstellungen) gibt den Lesefehler weiter, statt `Ok(None)` zu liefern: beide Commands scheitern bei gesperrtem Keyring gleich. Die UI fängt das ab (`DeviceSection.svelte`: `isDeviceEnrolled` → `false`, Identitätszeile `unreadable`); ein Registrierversuch scheitert dann an der Keyring-Probe vor dem Einlösen, das Token bleibt gültig. Kein Weg sendet ohne Zertifikat (Nit reviewer T3).
