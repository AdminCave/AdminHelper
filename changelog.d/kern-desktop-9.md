### Changed

- **Desktop: Tunnel-Reste beim Start aufraeumen:** Ein Arbeitsbereich raeumt beim Start auf, was ein abgebrochener
  frueherer Prozess hinterlassen hat (laufendes frpc, Laufzeitdateien), nicht erst nach der Anmeldung. Unter Linux und
  macOS beenden SIGTERM, SIGINT und SIGHUP den Tunnel geordnet. Unter Windows liegen die Laufzeitdateien im lokalen,
  nicht roamenden Datenverzeichnis.
