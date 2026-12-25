### Fixed

- **Eingebettetes RDP ueber einen STCP-Tunnel:** Fuehrt kein Visitor des laufenden frpc den Tunnel, verbindet
  die Sitzung nicht mehr direkt zur gespeicherten Adresse, sondern meldet, dass der Tunnel erst laufen muss.
- **Eingebettetes RDP, Desktopgroesse:** Meldet der Server einen Desktop groesser als zwei Monitore je
  8192 x 8192, endet die Sitzung mit eigener Meldung, bevor die App Speicher dafuer anlegt.
- **Eingebettetes RDP, Bild-WebSocket:** Er nimmt nur noch den Ursprung der eigenen Webview an und schliesst
  Verbindungen ueber dem Anmelde-Limit sofort.
