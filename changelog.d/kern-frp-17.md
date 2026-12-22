### Fixed

- **FRP:** Ein ausdrueckliches `null` fuer Tunnel-Typ, Protokoll oder lokale IP eines Tunnels und fuer Name oder
  Adresse der FRP-Server-Konfiguration lehnt die API jetzt mit 422 ab. Vorher stand `localIP = "None"` in der
  frpc.toml, oder die Anfrage endete im 409 "Visitor-Port ist bereits belegt" bzw. im 500. Das Protokoll eines
  Tunnels nimmt nur noch `ssh`, `rdp` oder `web`; den Port-Konflikt meldet die API nur noch fuer diesen Konflikt.
