### Added

- **Server: Audit-Eintraege auch im Log:** Jeder Eintrag des Audit-Trails steht zusaetzlich als eine Zeile
  `audit {...}` des Loggers `adminhelper.audit` (INFO) im Server-Log: Aktion, Status, Akteur mit Quell-IP und Ziel,
  ohne Detail. Die Zeile entsteht vor dem Datenbank-Eintrag und bleibt, auch wenn jemand Zeilen der Tabelle loescht.
