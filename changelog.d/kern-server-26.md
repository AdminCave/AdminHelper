### Security

- **Server: Login-Limit auch je Benutzername:** Fuenf Fehlversuche je Minute gelten jetzt auch je Benutzername und IP,
  darueber antwortet der Server mit 429. Nach fuenf Versuchen je Minute aus Adressen, von denen sich der Name in den
  letzten 30 Tagen nicht angemeldet hat, wartet die Antwort bis zu 7,5 Sekunden; das Konto wird nicht gesperrt
  (R-0902).
