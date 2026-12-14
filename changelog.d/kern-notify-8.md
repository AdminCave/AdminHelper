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
