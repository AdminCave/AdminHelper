<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-21 — Desktop: Zurücksetzen am Login-Bildschirm bei beschädigter Geräte-Identität — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-21 · Review: am Ende
Spec: docs/features/kern-desktop-21.md (Roadmap R-2636)
Heavy: linux-full — Login-Bildschirm des Desktops
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Eigener Fehlercode für einen beschädigten Eintrag (R-2636)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/error.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @6a8e19f77 2026-12-26T13:10:42+01:00
Review: am Ende (Branch-Review)
Änderung: `KeyringDamaged` meldet `ERR_KEYRING_DAMAGED`, `Keyring` weiter `ERR_KEYRING`; ein Server kann den Code nicht vergeben.
Beweis: origin/main@bf51b818e, error.rs:281 gibt beiden Fehlern denselben Code · Dedup-Key: bug:desktop-ui:Login.svelte:reset-bei-err-keyring
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T3

### T2 — Zurücksetzen in beiden Formularen des Login-Bildschirms (R-2636)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/Login.svelte, apps/desktop/ui/src/components/Login.revoked.test.ts, apps/desktop/ui/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @e5d6d3182 2026-12-26T13:18:20+01:00
Review: am Ende (Branch-Review)
Änderung: Bei `ERR_KEYRING_DAMAGED` nennen Anmeldung und Token-Registrierung die Ursache und bieten das Zurücksetzen an, bei `ERR_KEYRING` nicht.
Beweis: origin/main@bf51b818e, der neue Test in Login.revoked.test.ts fällt dort · Dedup-Key: bug:desktop-ui:Login.svelte:reset-bei-err-keyring
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T3
Abhängt von: T1

### T3 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/troubleshooting.html, docs/en/admin/troubleshooting.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-21.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @2f5073e84 2026-12-26T13:21:16+01:00
Review: am Ende (Branch-Review)
Änderung: Ausweg bei beschädigtem Eintrag in der Fehlerhilfe, neuer Code in der Entwicklerdoku.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1, T2

## Entscheidungen
- Kevin 2026-12-26: angenommen; bei gesperrtem Schlüsselspeicher kein Zurücksetzen.
