### Changed

- Desktop: Die Editoren fuer Verbindungen, Server, Tunnel und Playbooks, die Einstellungen und die Passwort-Abfrage verhalten sich wie die uebrigen Dialoge: Der Fokus beginnt im ersten Feld (bei der Abfrage im Passwort-Feld), Tab bleibt im Dialog, Escape wirkt auch, wenn der Fokus ausserhalb liegt, und beim Schliessen kehrt der Fokus zurueck.
- Desktop: Loeschen im Server-, Verbindungs-, Tunnel- und Playbook-Dialog fragt in einem eigenen Dialog mit dem Namen nach, statt einen zweiten Klick zu verlangen.
- Desktop: Die Dialoge fuer Checks, Vorlagen, Alarmregeln und Wartungsfenster zeigen Fehler am Feld. Ein geleertes Zahlenfeld bleibt leer und wird beim Speichern bemaengelt, statt still auf einen Standardwert zu springen.
- Desktop: Beide Editoren fuer Verbindungen pruefen gleich: Ein Port ausserhalb von 1 bis 65535 wird nicht mehr still verworfen, und auch am Server nimmt eine Web-Verbindung nur http- und https-Adressen.
- Desktop: Der Verlauf eines Servers laedt mit der Seite nach. "Voll in N Tagen" steht erst da, wenn die Platte mindestens 24 Stunden lang gemessen ist, und "Keine Daten" erst, wenn geladen ist.
