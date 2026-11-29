### Changed

- **FRP: Pruefung jeder neuen Verbindung:** frps legt auch jede neue Verbindung zu einem Tunnel dem
  Policy-Plugin vor. Ein geloeschter Tunnel, ein entfernter Host oder ein neuer Schluessel sperrt neue
  Verbindungen nach dem naechsten Abgleich der Policy, auch solange der Proxy registriert ist. Antwortet das
  Plugin nicht, scheitern auch neue Verbindungen zu laufenden Tunneln.
