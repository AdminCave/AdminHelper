### Fixed

- **Benachrichtigungen:** Ein haengendes oder nicht erreichbares SMTP-Relay haelt den Versand nicht mehr auf.
  Der Outbox-Lauf versucht es einmal; die uebrigen E-Mails warten auf den naechsten Lauf, ntfy, Telegram und
  Webhook gehen weiter (R-1951).
- **Benachrichtigungen:** Die Eskalation nennt das Problem des Incidents, nicht die letzte Meldung der Glocke;
  nach Entwarnung und stillem Wiederoeffnen stand dort bisher die Entwarnung (R-1993).
- **Hooks:** Ein Zeitplan-Hook mit Intervall wartet nach einem Neustart des Servers nicht mehr ein ganzes
  Intervall von vorn; er laeuft ein Intervall nach seinem letzten Lauf, und ist das vorbei, bald (R-1994).
- **Benachrichtigungen:** Die Sichtpruefung liest die zugewiesenen Server-IDs direkt, statt jeden zugewiesenen
  Server samt Verbindungen und Tunneln zu laden (R-1996).
- **Hooks:** Stuerzt der Worker eines Webhooks ab, bekommt der Aufrufer nur noch "Script mit Fehler beendet";
  die Fehlerausgabe steht gekuerzt im Server-Log, der Admin-Lauf zeigt sie weiter (R-2121).
- **Hooks:** Ein Webhook haelt waehrend des Skriptlaufs keine Datenbankverbindung mehr (R-2120).
- **Datenbank:** Loeschen eines Nutzers oder Servers durchsucht die Incident-, Sitzungs- und
  Zuweisungstabellen nicht mehr vollstaendig; fuenf Fremdschluessel haben einen Index, zwei doppelte Indizes
  auf Primaerschluesseln sind weg (R-2122, R-2124).
- **Benachrichtigungen und Hooks:** Der Text eines eingehenden Ereignisses ist auf 8 KiB begrenzt, ein laengerer
  wird gekuerzt. Name, Beschreibung und Skript eines Hooks sind auf 200 Zeichen, 2000 Zeichen und 256 KiB
  begrenzt; laengere Eingaben lehnt der Server mit 422 ab (R-2125).
