### Changed

- **Benachrichtigungen: Ziele versiegelt gespeichert:** Die ntfy- und Webhook-URLs jeder Person und die Ziele der
  Versand-Queue liegen in der Datenbank verschluesselt (Schluessel aus `SECRET_KEY`); die Migration stellt den
  Bestand beim Update um. Nach einem Wechsel von `SECRET_KEY` gelten diese Ziele als nicht gesetzt und muessen neu
  eingetragen werden; noch wartende Eintraege der Versand-Queue werden verworfen.
- **Benachrichtigungen: Grenzen der Regeln:** Je Person hoechstens 50 Regeln mit je hoechstens 32 Kategorien;
  E-Mail-Adresse und Telegram-Chat (ID oder `@kanalname`) werden streng geprueft, ein ungueltiger Wert ergibt 422.
