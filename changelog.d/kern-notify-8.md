### Fixed

- **Benachrichtigungen:** Ein haengendes oder nicht erreichbares SMTP-Relay haelt den Versand nicht mehr auf.
  Der Outbox-Lauf versucht es einmal; die uebrigen E-Mails warten auf den naechsten Lauf, ntfy, Telegram und
  Webhook gehen weiter (R-1951).
