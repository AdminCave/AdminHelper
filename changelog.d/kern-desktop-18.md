### Fixed

- **Desktop:** Laesst sich der Schluesselbund nicht lesen, enden das Zuruecksetzen der Geraete-Identitaet und die
  Neuregistrierung mit dieser Meldung, bevor sich etwas aendert (R-2593).
- **Desktop:** Ein HTTPS-Tunnel, dessen Domainliste mit einem leeren Eintrag beginnt, oeffnet die erste Domain statt der
  gespeicherten Adresse (R-2600).
- **Desktop (Linux):** Die RDP-Profile LAN und Breitband starten auch mit einem FreeRDP ohne H.264, etwa dem Paket von
  Ubuntu 24.04. Sie nehmen dann RemoteFX (R-2602).
