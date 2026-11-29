### Changed

- **Agent: HTTP-Proxy aus der Umgebung:** Der Agent beachtet `HTTPS_PROXY`, `HTTP_PROXY` und `NO_PROXY` aus der
  Umgebung seines Dienstes, versucht HTTP/2 und nutzt die Standard-Timeouts fuer Verbindungsaufbau und TLS-Handshake.
  Unter Linux gehoeren die Variablen in ein Override von `adminhelper-agent.service` (Agent-Installation, Abschnitt
  Proxy); ein Server im eigenen Netz gehoert dann in `NO_PROXY`. Fehlermeldungen zu einer Server-Antwort zeigen
  hoechstens 512 Bytes ihres Inhalts.
