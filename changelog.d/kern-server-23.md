### Changed

- **Server:** Neue Geraete-Tokens in Selbstbedienung sind auf 20 je Stunde und Benutzer begrenzt, der Widerruf des
  eigenen Geraets auf 5 je 24 Stunden und Benutzer; darueber antwortet der Server mit 429.
- **Server:** Schluesselpfade, die ein Hook setzt, folgen denselben Regeln wie an der API; Zeichen, die die
  Schreibrichtung umschalten, sind in Schluesselpfaden nicht erlaubt.
- **Server:** Beim Speichern eines Playbooks gelten die Laengengrenzen fuer Name, Beschreibung und Inhalt auch beim
  Aendern. Ein laengerer gespeicherter Wert bleibt speicherbar, solange er unveraendert ist.

### Fixed

- **Server:** Ein abgeschalteter Zeitplan-Hook zeigt keinen naechsten Lauf mehr. Scheitert ein Webhook-Lauf, steht die
  Ursache im Log und die Antwort traegt einen allgemeinen Text.
- **Server:** E-Mail-Adressen fuer Benachrichtigungen enthalten keinen Doppelpunkt mehr.
