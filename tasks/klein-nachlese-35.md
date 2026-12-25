<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-35 — E2E-Haertung und Desktop-Nachlese (R-2074, R-2437) — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-35 · Review: pro Task
Spec: docs/features/klein-nachlese-35.md (Roadmap R-2074, R-2437)
Heavy: linux-full — Desktop-Journeys; dazu vor dem Merge der GUI-Teil der Desktop-E2E auf der Lane-VM (iter.sh e2e --strict --part gui), weil die PR-CI die Specs nur lintet
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — E2E: Fristen auf mindestens 30 s (R-2074)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/lib/live.js, apps/desktop/e2e/test/specs/connection-crud.live.js, apps/desktop/e2e/test/specs/connection-editor.live.js, apps/desktop/e2e/test/specs/enroll-form.live.js, apps/desktop/e2e/test/specs/enroll-trust-dialog.live.js, apps/desktop/e2e/test/specs/login-error.live.js, apps/desktop/e2e/test/specs/logout.live.js, apps/desktop/e2e/test/specs/monitoring-alerts.live.js, apps/desktop/e2e/test/specs/monitoring-check.live.js, apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/e2e/test/specs/notification-push.live.js, apps/desktop/e2e/test/specs/rdp-connect.live.js, apps/desktop/e2e/test/specs/rdp-embedded.live.js, apps/desktop/e2e/test/specs/server-crud.live.js, apps/desktop/e2e/test/specs/settings-enroll.live.js, apps/desktop/e2e/test/specs/smoke.e2e.js, apps/desktop/e2e/test/specs/ssh-connect.live.js, apps/desktop/e2e/test/specs/theme-toggle.live.js, apps/desktop/e2e/test/specs/tunnel-connect.live.js, apps/desktop/e2e/test/specs/tunnel-create.live.js, apps/desktop/e2e/test/specs/tunnel-crud.live.js, apps/desktop/e2e/test/specs/tunnel-start.live.js, apps/desktop/e2e/test/specs/two-installations.workspaces.js, apps/desktop/e2e/test/specs/workspace-add-server.live.js, apps/desktop/e2e/test/specs/workspace-delete-server.live.js, apps/desktop/e2e/test/specs/workspace-picker.live.js, apps/desktop/e2e/wdio.conf.js, apps/desktop/e2e/wdio.workspaces.conf.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @1c9c0fd91 2026-12-25T08:54:03+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T1.verdict.json)
Änderung: Jede `timeout:`-Obergrenze eines Wartens unter 30000 wird 30000 (testing.md „Fristen“). Ausgenommen ist ein Warten, das eine Frist selbst prüft oder ein Versuch einer Wiederholschleife ist; es sagt das in einem Kommentar.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (Testcode)

### T2 — E2E: die Web-Journey prüft den Start statt fest zu pausieren (R-2074)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/specs/web-connect.live.js
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @03a62fd3e 2026-12-25T09:53:01+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T2.verdict.json)
Änderung: Die Web-Spec wartet, bis der xdg-open-Shim die Ziel-URL in `AH_XDG_LOG` geschrieben hat, und hat damit eine Assertion. Der RDP-Teil fährt nicht mit (Entscheidung unten, R-2571).
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (Testcode)

### T3 — E2E: stabile Selektoren statt Positionen (R-2074)  [x]
Komponente: desktop-ui, desktop-e2e · Dateien: apps/desktop/e2e/test/specs/connection-crud.live.js, apps/desktop/e2e/test/specs/monitoring-alerts.live.js, apps/desktop/e2e/test/specs/monitoring-check.live.js, apps/desktop/e2e/test/specs/monitoring-exceptions.live.js, apps/desktop/e2e/test/specs/rdp-connect.live.js, apps/desktop/e2e/test/specs/rdp-embedded.live.js, apps/desktop/e2e/test/specs/tunnel-connect.live.js, apps/desktop/e2e/test/specs/tunnel-create.live.js, apps/desktop/e2e/test/specs/tunnel-crud.live.js, apps/desktop/e2e/test/specs/tunnel-start.live.js, apps/desktop/e2e/test/specs/web-connect.live.js, apps/desktop/ui/src/components/infra/ServerConnectionModal.svelte, apps/desktop/ui/src/components/infra/TunnelModal.svelte, apps/desktop/ui/src/components/monitoring/AlertRuleModal.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/MonitorCheckModal.svelte
Evidenz: run.sh[quick] desktop-ui desktop-e2e: 2 passed, 0 failed, 16 skipped, 0 test-skips @1b79c5fc4 2026-12-25T10:12:06+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T3.verdict.json)
Änderung: Die Seitenleiste wird über `[data-nav="…"]` gewählt, die Eingaben der Verbindungs- und Tunnel-Dialoge über `data-field`, die Felder der Monitoring-Dialoge über ein vorhandenes oder neues `data-field` (dann gehört die Komponente zur Task). Benannte Index-Konstanten einer festen Knopfleiste bleiben.
Verify: bash scripts/dev/verify.sh desktop-ui desktop-e2e --strict
Doku: keine (Test-Attribute)

### T4 — E2E: echte Klicks, jsClick nur wo belegt nötig (R-2074)  [x]
Komponente: desktop-e2e · Dateien: apps/desktop/e2e/test/lib/live.js, apps/desktop/e2e/test/lib/monitoring-live.js, apps/desktop/e2e/test/specs/*.js (nur die mit `jsClick`)
Evidenz: run.sh[quick] desktop-e2e: 1 passed, 0 failed, 17 skipped, 0 test-skips @ae0bed53b 2026-12-25T13:11:45+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T4.verdict.json)
Änderung: Ein Helfer `click(el)` scrollt das Element in die Mitte, wartet, bis es klickbar ist, und klickt über WebDriver (mit Hit-Test). Die `jsClick`-Aufrufe wechseln darauf; wo auf der VM eine Überdeckung bleibt, behält die Stelle `jsClick` mit dem Grund im Kommentar.
Verify: bash scripts/dev/verify.sh desktop-e2e --strict
Doku: keine (Testcode)

### T5 — Desktop-UI: Nits aus kern-desktop-9 (R-2437)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/SettingsModal.{nav,workspace,dialog,identity,save,seed,enroll}.test.ts, apps/desktop/ui/src/components/Login.trust.test.ts, apps/desktop/ui/src/components/connections/ConnectionTable.svelte
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @3e19d0a7c 2026-12-25T13:22:54+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T5.verdict.json)
Änderung: Tote `plugin-dialog`-Mocks entfernen, die zwei Leerzeilen vor dem Options-Argument entfernen, den Durchreicher `target()` durch `toCardMeta(c).<feld>` ersetzen.
Beweis: reviewer kern-desktop-9 T3, T6, T9 (R-2437) · Dedup-Key: ref:desktop-ui:kern-desktop-9-nits
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (Tests und Umbau ohne Verhaltensänderung)

### T6 — Desktop: Nits aus kern-desktop-9 (R-2437)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/diagnostics.rs, apps/desktop/src-tauri/src/rdp_embedded/tofu.rs, changelog.d/klein-nachlese-35.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @7329a9b78 2026-12-25T14:03:30+01:00
Review: approve (.ah-out/review/klein-nachlese-35/T6.verdict.json)
Änderung: `ssh_g_reads_the_host_as_a_host` hängt nicht mehr an der OpenSSH-Version; der Diagnosebericht ersetzt den Home-Pfad auch vor einem Satzpunkt (`/home/al.`), aber nicht in `/home/al.old` (erst der rote Test); der Kommentar von `CertPolicy::TrustAll` nennt nicht mehr `/cert:ignore` des OS-Clients.
Beweis: reviewer kern-desktop-9 T4, T7, T8 (R-2437) · apps/desktop/src-tauri/src/diagnostics.rs:196
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/klein-nachlese-35.md

## Entscheidungen
- 2026-12-25 (Session): Die RDP-Assertion aus T2 wandert nach R-2571. Auf der VM mit FreeRDP 2 beendet sich der Client der App sofort (`/kbd`-Syntax von FreeRDP 3), die neue Assertion wäre zu Recht rot; der Fix ist Produktcode der Kern-Session.
- 2026-12-25 (Session): R-2190, R-2550 und R-2555 fahren nicht mit (IPC-Vertrag ist Kevins Bereich; Paketskript, Datenformat und Keyring gehören der Kern-Session).
- 2026-12-25 (Session): T4: `jsClick` bleibt nur für Aufräumen ohne Prüfabsicht (`setTheme`, `dismissToasts`): der Theme-Schalter liegt im schmalen Fenster unter der Leiste, ein Toast schließt sich selbst. Das Radio im Ausnahme-Dialog ist 1 px und durchsichtig, der Spec klickt sein Label. Alle zwölf GUI-Schritte auf der VM grün (2026-12-25).
- 2026-12-25 (Session): T6: der Beleg für `--` hängt an der Argumentliste (`ssh_g_args`) statt an der Antwort von ssh. `ssh -G` ohne Host endet auch mit Fehler, ein Live-Test mit nur einem Schalter als Host bliebe ohne `--` grün.
