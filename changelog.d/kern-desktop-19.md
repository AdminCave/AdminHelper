### Fixed
- Desktop, RDP unter Linux und macOS: Antwortet `xfreerdp` auf die Frage nach Version und Bauweise nicht, haengt der
  Start nicht mehr daran (R-2613).
- Desktop, HTTPS-Tunnel: Eine Web-Verbindung behaelt den Pfad ihrer Adresse (R-2614).
- Desktop, Web-Verbindung: Eine Adresse, in deren Schema `//` fehlt, etwa `https:/example.com`, lehnt der Desktop ab,
  statt sie falsch zu lesen. Eine so gespeicherte Adresse bitte berichtigen: In einem Workspace mit Server oder
  Abgleich fehlt die Verbindung sonst in der Liste, in einem lokalen meldet das Oeffnen den Fehler.
- Desktop, Geraete-Identitaet zuruecksetzen: Kann der Desktop sich das alte Zertifikat nicht merken, loescht er nichts
  und meldet den Fehler. War das gespeicherte Zertifikat nicht lesbar, sagt ein eigener Hinweis, dass ein Admin das
  alte Geraet widerrufen muss.
