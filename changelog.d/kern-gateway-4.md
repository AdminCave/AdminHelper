### Changed

- **Gateway: nginx 1.30.9:** Das Image des Gateways baut auf nginx 1.30.9 auf (bisher 1.30.6).
- **Gateway: Fehler-Log der App-Pfade ab `crit`:** Fuer die App-Pfade auf :443 schreibt das Fehler-Log nur noch schwere Fehler, denn seine Zeilen zitieren die Anfrage. Ein nicht erreichbarer Dienst steht als `502` im Access-Log.

### Fixed

- **Gateway: neu gestartete Dienste schneller wieder erreichbar:** Bekommt ein Dienst nach einem Neustart eine neue Adresse, erreicht ihn das Gateway nach wenigen Sekunden statt erst nach bis zu 30.
- **Gateway: erneuertes Zertifikat waehrend des Starts:** Schreibt der ca-issuer neues TLS-Material, waehrend das Gateway startet, laedt es das Material mit der naechsten Pruefung nach.
- **Postgres: Rechte beim Start:** Der Container darf die Rechte seiner Verzeichnisse wieder setzen, wenn sie schon dem Benutzer postgres gehoeren.

### Security

- **Gateway: Zugangsdaten in der Query fehlen auch in weiteren Log-Zeilen:** Das Access-Log maskiert sie auch in Anfragen ohne Protokollangabe und im Referer.
