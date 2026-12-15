### Added

- **Desktop: Ansible-Lauf mit become- und Vault-Passwort:** Ein Playbook-Lauf kann Ansible das become-Passwort
  (`--ask-become-pass`) und das Vault-Passwort (`--ask-vault-pass`) im Terminal des Laufs abfragen lassen; beides
  wird nicht gespeichert (R-2178).

### Fixed

- **Desktop: RDP-Fehlermeldungen:** xfreerdp-Meldungen, die keinen Fehler bedeuten (der Hinweis, dass die Sitzung weiterlaeuft,
  und ein abgebrochener Verbindungsaufbau), loesen keine Fehlermeldung mehr aus. Nach dem Verbinden meldet die
  laufende Sitzung keine Fehler aus ihrer Ausgabe mehr; ueber das Ende entscheidet weiter ihr Ausgang (R-1970).
- **Desktop: RDP unter Windows:** Die `.rdp`-Datei fuer mstsc ist jetzt UTF-16LE mit Byte-Order-Mark, sodass
  Umlaute in Benutzer und Domaene ankommen. Sie wird unter einem zufaelligen Namen neu angelegt und schreibt nie in
  eine schon vorhandene Datei (R-2049).
- **Desktop: Host-Angabe:** Leerzeichen um den Host stoeren nicht mehr, auch nicht bei RDP unter Linux. Eine
  IPv6-Adresse geht an SSH und Ansible ohne Klammern und an RDP in Klammern, egal in welcher Form sie eingetragen ist
  (R-2051).
