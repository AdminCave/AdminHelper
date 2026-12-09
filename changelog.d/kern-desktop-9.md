### Changed

- **Desktop: Tunnel-Reste beim Start aufraeumen:** Ein Arbeitsbereich raeumt beim Start auf, was ein abgebrochener
  frueherer Prozess hinterlassen hat (laufendes frpc, Laufzeitdateien), nicht erst nach der Anmeldung. Unter Linux und
  macOS beenden SIGTERM, SIGINT und SIGHUP den Tunnel geordnet. Unter Windows liegen die Laufzeitdateien im lokalen,
  nicht roamenden Datenverzeichnis.
- **Desktop: Ansible-Laufverzeichnisse aufraeumen:** Ein Arbeitsbereich entfernt beim Start die temporaeren
  Laufverzeichnisse frueherer Ansible-Laeufe, deren Prozess nicht mehr laeuft und die aelter als ein Tag sind (etwa
  nach einem abgebrochenen Terminal oder unter Windows, wo das Ende des Laufs nicht erkennbar ist).
