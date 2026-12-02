# Ansible: eigene Konsole und Passphrase einmal je Lauf (kern-ansible-5)

Roadmap: R-1927, R-1928 (Kevin 2026-12-02: diktiert).

## Problem
- **R-1927:** Ansible läuft heute in der Konsole, die *Einstellungen → Terminal → Konsole für SSH* festlegt
  (`apps/desktop/ui/src/lib/stores/ansible.ts`, `runPlaybook`). Wer SSH im AdminHelper-Terminal und Ansible im
  OS-Terminal möchte (oder umgekehrt), kann das nicht, und für einen einzelnen Lauf lässt sich die Konsole nicht wählen.
- **R-1928:** Ansible baut zu jedem Host eine eigene SSH-Verbindung auf; ein Schlüssel mit Passphrase wird je Host
  abgefragt. Der Desktop startet für den Lauf keinen Agent (`apps/desktop/src-tauri/src/ansible.rs`).

## Ziel
- Zwei getrennte Standards (SSH, Ansible) in den Einstellungen; beim Start eines Playbooks eine Auswahl je Lauf,
  vorbelegt mit dem Ansible-Standard. Ohne gespeicherten Ansible-Standard gilt die SSH-Konsole (Upgrade ohne
  Verhaltensänderung).
- Unter Linux: ein eigener, kurzlebiger `ssh-agent` je Lauf, die Passphrase einmal, Ende des Agents mit dem Lauf.

## Nicht-Ziele
- Windows: unverändert (Kevin 2026-12-02); `ansible-playbook` läuft dort nicht nativ, der OpenSSH-Agent ist ein
  systemweiter Dienst.
- Kein Wiederverwenden eines vorhandenen Agents der Sitzung, kein Merken der Passphrase über den Lauf hinaus.

## Betroffene Dateien
`models.rs`, `storage.rs`, `ansible.rs` (Rust); `bridge/types.ts`, `models/settings.ts`, `TerminalSection.svelte`,
`SettingsDialog.svelte`, `dictionaries.ts`, `stores/ansible.ts`, `pages/Ansible.svelte` (UI); `docs/admin/ansible.html`
DE+EN.

## Datenmodell / API
`prefs.json` bekommt `ansibleConsole` (optional). Keine Server-API, keine Migration.

## Trade-offs
- Agent im Skript des Laufs statt aus Rust: Auf- und Abbau hängen am Leben des Laufs (Trap im nativen Terminal, Shell
  im eingebetteten), auch wenn der Desktop währenddessen endet. Empfohlen und gewählt.
- Socket im privaten Run-Verzeichnis (0700): kein anderer Benutzer erreicht den Agent; das Verzeichnis wird am Ende
  ohnehin gelöscht.

## Risiken & Rollback
Schlüsselmaterial liegt während des Laufs im Agent: nur der Benutzer erreicht den Socket, der Agent endet mit dem
Lauf. Fehlt `ssh-agent` (oder ist der Socket-Pfad zu lang), läuft Ansible wie bisher; lädt `ssh-add` keinen Schlüssel, nimmt der Lauf wieder den Agent der Sitzung. Kann `ssh-agent` seinen Socket nicht anlegen, startet der Lauf nicht (Fehler im Terminal). Rollback: Revert des Branches.

## Doku-Impact
`docs/admin/ansible.html` und `docs/en/admin/ansible.html` (Ausführen, SSH-Erreichbarkeit); Changelog.

## Offene Fragen
Keine.
