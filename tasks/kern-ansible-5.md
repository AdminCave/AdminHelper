# Ansible: eigene Konsole und Passphrase einmal je Lauf — Task-Ledger
Status: erledigt · Branch: feature/kern-ansible-5 · Review: pro Task
Spec: docs/features/kern-ansible-5.md (Roadmap R-1927, R-1928)
Heavy: none — Desktop-Einstellung und Start von ansible-playbook auf dem Desktop-Rechner; kein Stack-, Gateway-, PKI- oder Install-Pfad. Der Agent je Lauf wird auf Linux mit echtem ssh-agent/ssh-add und einem Stellvertreter für ansible-playbook getestet
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Einstellung „Konsole für Ansible“ speichern (R-1927)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/models.rs, apps/desktop/src-tauri/src/storage.rs, apps/desktop/src-tauri/src/migration.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @f4b1c2254 2026-12-02T14:15:47+01:00
Review: approve (.ah-out/review/kern-ansible-5/T1.verdict.json)
Änderung: `Settings.ansible_console: Option<SshConsole>` (serde `ansibleConsole`, `#[serde(default)]`), in
`prefs.json` gespeichert und wie `ssh_console` zusammengeführt (`take_changed`). `None` heißt „wie SSH“: ein
Upgrade ändert nichts am heutigen Verhalten. Tests: Rundreise, Fehlen in altem `prefs.json` ergibt `None`.
Verify: bash scripts/dev/verify.sh desktop-rs --strict
Doku: → T4

### T2 — Einstellung und Auswahl je Lauf in der Oberfläche (R-1927)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/lib/bridge/types.ts, apps/desktop/ui/src/lib/models/settings.ts, apps/desktop/ui/src/components/settings/TerminalSection.svelte, apps/desktop/ui/src/components/settings/SettingsDialog.svelte, apps/desktop/ui/src/lib/i18n/dictionaries.ts, apps/desktop/ui/src/lib/stores/ansible.ts, apps/desktop/ui/src/pages/Ansible.svelte, apps/desktop/ui/src/lib/stores/ansible.test.ts, apps/desktop/ui/src/lib/stores/ansible.pipeline.test.ts, apps/desktop/ui/src/components/SettingsModal.save.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped @7a667143c 2026-12-02T14:27:54+01:00
Review: approve (.ah-out/review/kern-ansible-5/T2.verdict.json)
Änderung: Unter Einstellungen → Terminal ein zweites Feld „Konsole für Ansible“ (AdminHelper-Terminal | OS-Terminal),
vorbelegt mit dem gespeicherten Wert, sonst mit der SSH-Konsole. In der Ansible-Ansicht neben „Probelauf“ eine Auswahl
der Konsole für diesen Lauf, vorbelegt mit dem Ansible-Standard; `runPlaybook` nimmt sie statt `settings.sshConsole`.
Alle gewählten Server weiter in einem Lauf. Texte DE+EN. Acht Dateien, weil Einstellung, Ansicht und Store einen
gemeinsam getesteten Weg bilden.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/stores/ansible.pipeline.test.ts src/lib/stores/ansible.test.ts src/components/SettingsModal.save.test.ts src/pages/Ansible.test.ts src/lib/bridge/types.parity.test.ts src/lib/i18n
Doku: → T4
Abhängt von: T1

### T3 — Kurzlebiger ssh-agent je Lauf unter Linux (R-1928)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs, apps/desktop/src-tauri/src/commands.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @d2025e5a1 2026-12-02T14:35:41+01:00
Review: approve (.ah-out/review/kern-ansible-5/T3.verdict.json)
Änderung: Unter Linux startet ein Lauf, dessen Ziele per Schlüssel anmelden (nicht nur Passwort), unter einem
eigenen `ssh-agent` mit Socket im Run-Verzeichnis (0700): ssh-agent startet `sh`, das einmal per `ssh-add --` die
Schlüssel der Verbindungen lädt (`key_path`, ohne einen: die Standard-Schlüssel) und per `exec` zu `ansible-playbook`
wird; der Agent endet von selbst mit dem Lauf, auch bei geschlossenem Terminal oder Tab. Beide Wege: das Skript des
nativen Terminals (`linux_run_script`) und die Sitzung des eingebetteten Terminals (`pty_spawn`). Fehlt `ssh-agent`,
läuft Ansible wie heute; lädt `ssh-add` keinen Schlüssel, nimmt der Lauf den geerbten Agent. Windows bleibt unverändert (Kevin 2026-12-02).
Tests: echtes `ssh-agent`/`ssh-add` mit einem passphrasenlosen Testschlüssel und einem Stellvertreter für
`ansible-playbook`, der `SSH_AUTH_SOCK` und `ssh-add -l` aufzeichnet; danach kein Agent-Prozess und kein Socket mehr.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- ansible::
Doku: → T4

### T4 — Doku und Changelog (R-1927, R-1928)  [x]
Komponente: scripts · Dateien: docs/admin/ansible.html, docs/en/admin/ansible.html, changelog.d/kern-ansible-5.md, docs/features/kern-ansible-5.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @bc1ad10d0 2026-12-02T14:38:09+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Ausführen-Abschnitt: eigene Konsole für Ansible und Auswahl je Lauf; SSH-Erreichbarkeit: Passphrase einmal
je Lauf über einen eigenen Agent unter Linux, Windows wie bisher. Changelog `### Added`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/ansible.html, docs/en/admin/ansible.html, changelog.d/kern-ansible-5.md
Task-Review: am Ende

### T5 — Funde der Abschlussprüfung: Windows-Test, Lauf ohne ssh-agent (R-1928)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/ansible.rs
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped @b0a331533 2026-12-02T15:04:54+01:00
Review: approve (.ah-out/review/kern-ansible-5/T5.verdict.json)
Änderung: Der Test zu `under_agent` läuft nur unter unix (unter Windows trennt `Path::join` mit `\`, `run_agent` ist
dort ohnehin `None`). Tests für den Lauf ohne `ssh-agent`: das native Skript mit einem PATH ohne ssh-agent startet
ansible-playbook mit dem geerbten Agent; `pty_spawn_with` (Naht für das gefundene ssh-agent) startet ohne ssh-agent
ansible-playbook selbst, mit ssh-agent diesen.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- ansible::
Doku: → T6

### T6 — Doku-Funde der Abschlussprüfung (R-1927, R-1928)  [x]
Komponente: scripts · Dateien: README.md, docs/admin/index.html, docs/en/admin/index.html, docs/developer/desktop.html, docs/en/developer/desktop.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @f2f734a15 2026-12-02T15:07:13+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: README nennt die Konsole je Lauf und den Agent je Lauf; Sektion Terminal in der Admin-Übersicht und die
globalen prefs.json-Felder im Entwicklerteil nennen die Konsole für Ansible (`ansibleConsole`).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: README.md, docs/admin/index.html, docs/en/admin/index.html, docs/developer/desktop.html, docs/en/developer/desktop.html
Task-Review: am Ende

## Entscheidungen
- Kevin 2026-12-02: R-1927, R-1928 diktiert, jetzt bauen, Nachrelease 0.48.2; R-1928 Variante a (eigener Agent je Lauf), nur Linux/macOS, Windows wie heute. Der Desktop baut für macOS kein natives Terminal (`start_in_terminal` kennt Windows und Linux), daher gilt T3 für Linux.
- `ansible_console` fehlt → wie SSH-Konsole: ein Upgrade ändert nichts, wer heute „OS-Terminal“ für SSH hat, behält es für Ansible.
