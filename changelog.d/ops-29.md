### Added

- **Backup verschluesseln:** `backup.sh --age <Empfaenger>` oder `--gpg <Fingerabdruck>` schreibt das Archiv
  verschluesselt (`.tar.gz.age`, `.tar.gz.gpg`), fuer Kopien auf einem NAS oder ausser Haus. `restore.sh` nennt fuer
  ein solches Archiv den Befehl zum Entschluesseln; `--keep` zaehlt es mit.
