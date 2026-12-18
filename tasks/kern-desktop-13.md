<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-desktop-13 — Task-Ledger
Status: erledigt · Branch: feature/kern-desktop-13 · Review: pro Task
Spec: docs/features/kern-desktop-13.md (Roadmap R-1970, R-2049, R-2051, R-2175, R-2176, R-2178)
Heavy: linux-full — Desktop-Journeys (RDP-Start, Ansible-Lauf); der Windows-Pfad der .rdp-Datei läuft in den CI-Jobs rust-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — xfreerdp-Ausgabe: gutartige Zeilen, Schweigen nach dem Verbinden, echte Testzeilen (R-1970)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp_logic.rs, apps/desktop/src-tauri/src/connection/rdp.rs, changelog.d/kern-desktop-13.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @d4276c49f 2026-12-15T12:18:20+01:00
Review: approve (.ah-out/review/kern-desktop-13/T1.verdict.json)
Änderung: `ERROR_RULES` bekommt Ausnahmen vor den Regeln für die gutartigen Zeilen (Logon-Error-Info mit
`LOGON_MSG_SESSION_CONTINUE`, `ERRCONNECT_CONNECT_CANCELLED`). Der Ausgabe-Monitor (`rdp.rs:531-560`) klassifiziert
nach `connected` keine Zeilen mehr. Tests mit Zeilen in der Form, die FreeRDP tatsächlich ausgibt (aus dem
Quelltext belegt): gutartige Zeilen ergeben `None` (rot vorher), echte Fehler weiter ihre Meldung.
Beweis: Audit 2026-12-09 DSC-02, main@970875b74 connection/rdp_logic.rs:40-67, connection/rdp.rs:547-587
Dedup-Key: bug:desktop:rdp_logic.rs:audit-2026-12-09-dsc-02
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-13.md · → T8

### T2 — .rdp-Datei: UTF-16LE mit BOM, exklusiv angelegt (R-2049)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs, changelog.d/kern-desktop-13.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @fd3936de8 2026-12-15T12:21:53+01:00
Review: approve (.ah-out/review/kern-desktop-13/T2.verdict.json)
Änderung: Inhalt und Kodierung der `.rdp` werden eine plattformunabhängige Funktion (testbar auf Linux): UTF-16LE mit
BOM. `write_rdp_file` (`rdp.rs:972`) legt die Datei mit `OpenOptions::create_new` und einem Zufallsanteil im Namen
an; der Sweep der Reste (`adminhelper-*.rdp`) bleibt. Tests: Umlaute in Benutzer/Domäne kodiert, BOM vorn (rot
vorher), Name nicht aus der Uhr allein.
Beweis: Audit 2026-12-09 DSC-05, main@970875b74 connection/rdp.rs:976-983, 1027-1028
Dedup-Key: bug:desktop:rdp.rs:audit-2026-12-09-dsc-05
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-13.md · → T8

### T3 — Host-Form je Ziel: getrimmt, IPv6 nackt für SSH, geklammert für RDP (R-2051)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/mod.rs, apps/desktop/src-tauri/src/connection/rdp.rs, apps/desktop/src-tauri/src/connection/ssh.rs, apps/desktop/src-tauri/src/ansible.rs, changelog.d/kern-desktop-13.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @d8e469e48 2026-12-15T12:28:46+01:00
Review: approve (.ah-out/review/kern-desktop-13/T3.verdict.json)
Änderung: Ein Helfer in `connection/mod.rs` trimmt den Host und entklammert ein IPv6-Literal; SSH und Ansible nehmen
die nackte Form, RDP (xfreerdp `/v:`, `.rdp` `full address`) klammert ein IPv6-Literal. Tests je Ziel mit
` host `, `[2001:db8::1]` und `2001:db8::1` (rot vorher für Unix-RDP und SSH).
Beweis: Audit 2026-12-09 DSC-07, main@970875b74 connection/rdp.rs:101-105, 158-161, 741-745, connection/ssh.rs:342, 359-368, ansible.rs:346-351
Dedup-Key: bug:desktop:rdp.rs:audit-2026-12-09-dsc-07
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-13.md · → T8

### T4 — feed_password_stdin: Kind nach kill auch reapen (R-2175)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/connection/rdp.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @1f49fb0be 2026-12-15T12:31:16+01:00
Review: approve (.ah-out/review/kern-desktop-13/T4.verdict.json)
Änderung: Nach `child.kill()` im Fehlerzweig (`rdp.rs:638`) folgt `child.wait()`. Test: ein Kind, das stdin schließt,
ist nach dem Fehler beendet und gereapt (`try_wait` liefert den Status).
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Aufräumen)

### T5 — Notification-Stream: Backoff nach gesunder Verbindung auch nach Fehler zurücksetzen (R-2176)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/notifications.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @dca369df8 2026-12-15T12:34:54+01:00
Review: approve (.ah-out/review/kern-desktop-13/T5.verdict.json)
Änderung: Die Entscheidung über den nächsten Backoff wird eine reine Funktion (Ende, Dauer der Verbindung, bisheriger
Backoff); sie setzt nach `MIN_HEALTHY_UPTIME` bei `Closed` und bei `Err` zurück. Tests: Fehler nach langer Verbindung
setzt zurück (rot vorher), Fehler nach kurzer Verbindung nicht, sofortiges Schließen nicht.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: keine (internes Verhalten)

### T6 — Ansible-Lauf: Schalter für become- und Vault-Passwort im Backend (R-2178)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/commands.rs, changelog.d/kern-desktop-13.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips @ab910e0ed 2026-12-15T12:38:31+01:00
Review: approve (.ah-out/review/kern-desktop-13/T6.verdict.json)
Änderung: `RunSwitches` (`ansible.rs:724`) bekommt `become` und `vault`; `playbook_args` hängt `--ask-become-pass`
bzw. `--ask-vault-pass` an. `ansible_run` und `terminal_open_ansible` (`commands.rs:1595, 1626`) nehmen beide als
Parameter. Tests: Argumentliste je Kombination.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: changelog.d/kern-desktop-13.md · → T8

### T7 — Ansible-Seite: Schalter „become-Passwort abfragen“ und „Vault-Passwort abfragen“ (R-2178)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/index.ts, apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/stores/ansible.ts, apps/desktop/ui/src/lib/stores/terminals.ts, apps/desktop/ui/src/pages/Ansible.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/stores/ansible.pipeline.test.ts, apps/desktop/ui/src/pages/Ansible.test.ts, apps/desktop/ui/src/lib/stores/terminals.test.ts, apps/desktop/ui/src/components/AppShell.sessions.test.ts, apps/desktop/ui/src/lib/bridge/invoke.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @558fefbec 2026-12-15T13:14:25+01:00
Review: approve (.ah-out/review/kern-desktop-13/T7.verdict.json)
Änderung: Neben *Probelauf* zwei Schalter, je Lauf, nicht gespeichert; Store und Bridge reichen sie an beide Wege
(OS-Terminal, eingebettetes Terminal) durch; i18n DE+EN. Tests: Store übergibt die Schalter an beide Wege.
Abhängt von: T6
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: → T8

### T8 — Doku: RDP-Ausgabe, .rdp-Datei, Host-Form, Ansible-Schalter (DE + EN)  [x]
Komponente: scripts · Dateien: docs/admin/ansible.html, docs/en/admin/ansible.html, docs/developer/desktop.html, docs/en/developer/desktop.html, changelog.d/kern-desktop-13.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @ff7ba64f3 2026-12-15T13:20:51+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Admin-Doku Ansible nennt die beiden Schalter neben *Probelauf*; Developer-Doku nennt die Heuristik nach dem
Verbinden, die `.rdp` in UTF-16LE und die Host-Form je Ziel. Changelog-Fragment vollständig.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/ansible.html · docs/en/admin/ansible.html · docs/developer/desktop.html · docs/en/developer/desktop.html · changelog.d/kern-desktop-13.md
Task-Review: am Ende

## Entscheidungen
- R-2046 (Schemaversion) und R-2163 (Lesefehler der Identität) fahren nicht mit: offene Fragen aus Kevins Bereich,
  verschoben in kern-desktop-14.
- R-2178: zwei Schalter je Lauf auf der Ansible-Seite, nicht gespeichert; Ansible fragt die Passwörter im Terminal,
  AdminHelper speichert sie nicht.
