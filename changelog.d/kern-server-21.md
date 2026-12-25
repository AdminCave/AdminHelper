### Changed

- **Server:** Ist `ALLOWED_IPS` gesetzt, erreicht der Monitoring-Dienst die internen Routen direkt aus dem
  Docker-Netz weiter; sie verlangen den internen Schluessel (R-1949).
- **Server:** Der Import im Modus `replace` behaelt die IDs der Verbindungen; Sitzungen und Tunnel bleiben an ihnen
  haengen (R-1989).
- **Server:** Felder von Verbindungen, Server-Notizen, API-Key-Namen, Playbooks und die Server eines Benutzers haben
  Laengengrenzen; eine Zeile, die vor den Grenzen gespeichert wurde, bleibt unveraendert speicherbar (R-1991).
- **Doku:** Die Abmeldung nach Inaktivitaet ist eine Funktion des Web-Panels; ein Access-Token gilt beim Server bis zu
  seinem Ablauf (R-2119).
