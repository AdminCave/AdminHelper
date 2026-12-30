### Security

- **Server: Login-Limit auch je Benutzername:** Fuenf Fehlversuche je Minute gelten jetzt auch je Benutzername und IP,
  darueber antwortet der Server mit 429. Nach fuenf Versuchen je Minute aus Adressen, von denen sich der Name in den
  letzten 30 Tagen nicht angemeldet hat, wartet die Antwort bis zu 7,5 Sekunden, nach zehn folgt 429; bekannte
  Adressen betrifft das nicht (R-0902).
- **Server: Fehlversuche je IP zaehlen weiter:** Ein Login oder ein Passwortwechsel zieht vom Zaehler der IP nur noch
  die eigenen Versuche des Benutzernamens ab, statt ihn zurueckzusetzen (R-2661).
