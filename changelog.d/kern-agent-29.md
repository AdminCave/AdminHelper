### Changed

- **Agent: Dateien werden atomar geschrieben:** Konfiguration, Zustand, `frpc.toml` und die Zugangsdaten schreibt der Agent ueber eine eigene Temp-Datei im Zielordner mit fsync und Ersetzen; ein Absturz hinterlaesst die alte oder die neue Datei, nie eine halbe.
