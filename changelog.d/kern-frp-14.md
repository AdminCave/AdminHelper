### Changed

- **FRP: abgelehnte Verbindungen zu einem Proxy gedrosselt im Log:** Das Plugin `frps-policy` schreibt dieselbe
  Ablehnung (`msg="user connection refused"`, gleicher Nutzer, Proxy und Grund) hoechstens einmal je Minute ins Log
  von frps; die naechste Zeile nennt mit `suppressed`, wie viele dazwischen nicht geloggt wurden.
