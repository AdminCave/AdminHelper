# kern-rdp-16 — Task-Ledger
Status: erledigt · Branch: feature/kern-rdp-16 · Review: pro Task
Spec: docs/features/kern-rdp-16.md (Roadmap R-2184)
Heavy: linux-full — Server-API und Desktop-RDP-Pfade; Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server: options.rdp.clipboard mit API-Key-Sperre (R-2184)  [x]
Komponente: server · Dateien: apps/server/app/modules/connections/schemas.py, apps/server/app/modules/connections/router.py, apps/server/tests/test_connections_options.py, apps/server/tests/test_connections_options_authz.py, apps/server/tests/openapi.snapshot.json
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_connections_options.py tests/test_connections_options_authz.py tests/test_openapi_snapshot.py) @7b931b994 2026-12-22T09:21:02+01:00
Review: approve (.ah-out/review/kern-rdp-16/T1.verdict.json)
Änderung: `RdpOptions.clipboard: bool | None`. Ein API-Key darf `clipboard` nicht von `false` auf `true` oder ungesetzt bringen (403 mit `rdp.clipboard`), abschalten darf er. Test: speichern/ausgeben, 403 für das Einschalten per API-Key, Abschalten per API-Key erlaubt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_connections_options.py tests/test_connections_options_authz.py tests/test_openapi_snapshot.py
Doku: → T4

### T2 — Desktop: Zwischenablage aus in FreeRDP, mstsc und eingebetteter Sitzung (R-2184)  [x]
Komponente: desktop · Dateien: apps/desktop/src-tauri/src/models.rs, apps/desktop/src-tauri/src/validation.rs, apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/rdp_embedded/session.rs, apps/desktop/src-tauri/src/rdp_embedded/mod.rs
Evidenz: run.sh[quick] desktop: 3 passed, 0 failed, 15 skipped, 0 test-skips @da0b1e535 2026-12-22T09:46:06+01:00
Review: approve (.ah-out/review/kern-rdp-16/T2.verdict.json)
Änderung: `RdpConnectionOptions.clipboard: Option<bool>`; `clipboard == Some(false)` ergibt `-clipboard` statt `+clipboard` (FreeRDP), `redirectclipboard:i:0` (mstsc) und eine eingebettete Sitzung ohne Zwischenablage-Kanal (auch unter Windows kein `ClipboardThread`). Tests je Weg.
Verify: bash scripts/dev/verify.sh desktop --strict
Doku: → T4
Abhängt von: T1

### T3 — Desktop-UI: Schalter Zwischenablage im Verbindungs-Editor (R-2184)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/api/types.ts, apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/models/connection.ts, apps/desktop/ui/src/components/ConnectionEditor.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/components/ConnectionEditor.options.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/ConnectionEditor.options.test.ts) @af527d19d 2026-12-22T09:51:39+01:00
Review: approve (.ah-out/review/kern-rdp-16/T3.verdict.json)
Änderung: Feld `clipboard` in den Typen und im Editor (drei Zustände wie Laufwerke/Drucker, DE+EN), gespeichert in `options.rdp`. Test: Auswahl landet im gesendeten `options.rdp.clipboard`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/ConnectionEditor.options.test.ts
Doku: → T4
Abhängt von: T1

### T4 — Doku: Zwischenablage je Verbindung (R-2184)  [x]
Komponente: scripts · Dateien: docs/developer/api-reference.html, docs/en/developer/api-reference.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-rdp-16.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @30054d094 2026-12-22T09:56:46+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: API-Referenz nennt `clipboard` in `rdp` und die API-Key-Regel; Entwickler-Doku Desktop die Schalter (`-clipboard`, `redirectclipboard:i:0`) und die eingebettete Sitzung ohne Kanal; Changelog umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/api-reference.html + desktop.html DE+EN · changelog.d/kern-rdp-16.md
Task-Review: am Ende
Abhängt von: T3

### T5 — Doku: Zwischenablage im Reiter Anzeige der Benutzer-Doku (R-2184)  [x]
Komponente: scripts · Dateien: docs/admin/index.html, docs/en/admin/index.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @5486705d2 2026-12-22T10:26:37+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: die Feldliste des RDP-Reiters Anzeige nennt die Zwischenablage, DE+EN, und dass Global dort an heißt.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/index.html DE+EN
Task-Review: am Ende
Abhängt von: T4

## Entscheidungen
