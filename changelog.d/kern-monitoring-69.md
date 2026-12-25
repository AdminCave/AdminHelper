### Fixed

- **Monitoring:** HTTP-, TCP- und Ping-Checks nennen den Grund eines Fehlers in festen Worten, etwa "Connection
  refused" oder den Grund der Zertifikatspruefung (R-2504).
- **Monitoring:** Wiederholte Ergebnisse von Agent-Checks zaehlen immer fuer `consecutive_fails` (R-2556).
- **Server:** War das Monitoring beim Loeschen eines Servers nicht erreichbar, wiederholt der Server das Aufraeumen
  alle fuenf Minuten, bis es bestaetigt ist (R-2511).
- **Monitoring:** Ein Template mit doppelter `def_id` wird beim Speichern mit 422 abgelehnt statt beim Zuweisen zu
  scheitern (R-2546).
- **Monitoring:** Die Regel eines Templates auf einen Server zu verschieben, der sie schon hat, ergibt 409 statt
  eines internen Fehlers (R-2547).
- **Monitoring:** Ein Mail-Check mit wechselnden Zielen belegt hoechstens vier Plaetze in der Warteschlange (R-2503).
- **Monitoring:** Ein Compose-Projekt und ein gleichnamiger einzelner Container stoeren sich in der Dienst-Erkennung
  nicht mehr (R-2506).
