### Fixed

- **Agent-Pakete:** deb und rpm melden "Timer ist aktiv" nur noch, wenn er laeuft, und nennen sonst den Befehl zum
  Einschalten (R-2550).
- **Desktop:** Laesst sich der Schluesselbund nicht lesen, melden Tunnelstart und Zertifikats-Erneuerung das, statt
  zu einer neuen Registrierung zu raten. Nach der Umstellung auf Workspaces traegt `prefs.json` gleich ihre
  `schemaVersion` (R-2555).
