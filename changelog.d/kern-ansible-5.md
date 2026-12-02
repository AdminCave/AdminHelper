### Added

- **Desktop: eigene Konsole fuer Ansible:** Unter Einstellungen → Terminal gibt es neben „Konsole fuer SSH“ jetzt „Konsole fuer Ansible“, und die Ansible-Ansicht laesst die Konsole je Lauf waehlen, vorbelegt mit dieser Einstellung. Ohne Wahl laeuft Ansible wie bisher dort, wo SSH oeffnet (R-1927).
- **Desktop: Passphrase einmal je Ansible-Lauf (Linux):** Ein Lauf startet einen eigenen, kurzlebigen ssh-agent im privaten Verzeichnis des Laufs, laedt die Schluessel der Verbindungen einmal; der Agent endet mit dem Lauf. Laedt ssh-add keinen Schluessel, bleibt der Agent der Sitzung. Windows bleibt unveraendert (R-1928).
