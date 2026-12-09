### Changed

- **Desktop: Tunnel-Reste beim Start aufraeumen:** Ein Arbeitsbereich raeumt beim Start auf, was ein abgebrochener
  frueherer Prozess hinterlassen hat (laufendes frpc, Laufzeitdateien), nicht erst nach der Anmeldung. Unter Linux und
  macOS beenden SIGTERM, SIGINT und SIGHUP den Tunnel geordnet. Unter Windows liegen die Laufzeitdateien im lokalen,
  nicht roamenden Datenverzeichnis.
- **Desktop: Ansible-Laufverzeichnisse aufraeumen:** Ein Arbeitsbereich entfernt beim Start die temporaeren
  Laufverzeichnisse frueherer Ansible-Laeufe, deren Prozess nicht mehr laeuft und die aelter als ein Tag sind (etwa
  nach einem abgebrochenen Terminal oder unter Windows, wo das Ende des Laufs nicht erkennbar ist).
- **Desktop: Speichern-Dialog der Exporte im Backend:** Browser-Zertifikat (.p12) und CSV-Exporte oeffnen ihren
  Speichern-Dialog jetzt im Backend; die Oberflaeche nennt keinen Zielpfad mehr und darf keinen Speichern-Dialog
  mehr oeffnen. Die .p12-Datei ist unter Linux und macOS ab dem ersten Byte nur fuer den Besitzer lesbar, auch wenn
  sie eine bestehende Datei ersetzt.
- **Desktop: strengere Pruefung von Host und Schluesselpfad:** Der SSH-Schluesselpfad einer Verbindung muss eine
  lokale Datei sein (kein Netzwerkpfad, der mit zwei Schraegstrichen beginnt; gemappte Laufwerke bleiben erlaubt).
  Ein Host muss auch ohne eckige Klammern ein gueltiger Name oder eine IP-Adresse sein. Verbindungen ausserhalb
  dieser Regeln lassen sich nicht mehr oeffnen, der Sync verwirft sie.
- **Desktop: Weiterleitungen nur auf denselben Ursprung:** Die Desktop-App folgt einer HTTP-Weiterleitung nur noch,
  wenn Schema, Host und Port gleich bleiben; jede andere Weiterleitung laesst die Anfrage scheitern. Das gilt auch fuer
  die Sync-URL: eine Sync-Quelle, die auf einen anderen Host umleitet, muss direkt auf das Ziel zeigen.
- **Desktop: Fingerabdruck im Vertrauensdialog:** Bei einem nicht oeffentlich signierten Server-Zertifikat zeigt der
  Dialog der Anmeldung den SHA-256-Fingerabdruck des Zertifikats, das der Server vorgelegt hat. "Vertrauen" pinnt
  genau dieses Zertifikat; legt der Server beim folgenden Versuch ein anderes vor, wird es abgelehnt. Ist fuer den
  Server schon ein anderes Zertifikat gepinnt, muss es zuerst in den Einstellungen zurueckgesetzt werden.
- **Desktop: RDP "Zertifikat vertrauen" merkt sich das Zertifikat (Linux):** Mit "Zertifikat vertrauen" startet
  xfreerdp nicht mehr ohne Zertifikatspruefung, sondern merkt sich das Zertifikat der ersten Verbindung und lehnt ein
  spaeter geaendertes ab, mit eigener Meldung. Wurde das Zertifikat des Servers bewusst erneuert, muss sein Eintrag im
  Zertifikatsspeicher von FreeRDP unter ~/.config/freerdp entfernt werden. Windows (mstsc) bleibt unveraendert.
- **Desktop: Web-Adressen ohne Zugangsdaten anzeigen:** Steht in der URL einer Web-Verbindung ein Benutzer oder
  Passwort, zeigen Liste, Schnellzugriff, Inspektor, Befehlsvorschau, Befehlspalette, Dashboard und die Verbindungen
  eines Servers die Adresse ohne sie; Suche, Export und Verbinden nutzen weiter die gespeicherte URL.

### Security

- **Desktop: Diagnosebericht ohne Home-Pfad, Hosts und Adressen:** Der Diagnosebericht ersetzt das Home-Verzeichnis
  durch `~`, den Host eines TERMSRV-Eintrags und die Hostnamen in den Zeilen von frpc durch `<host>` und jede IPv4-
  und IPv6-Adresse durch `<ipv4>` bzw. `<ipv6>`. Unter Linux und macOS ist die Datei nur fuer den Besitzer lesbar.
