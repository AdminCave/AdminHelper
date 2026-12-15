### Fixed

- **Monitoring:** Ein Rueckfall oder eine Eskalation im Cooldown einer Alarmregel geht nicht mehr verloren. Halten
  alle passenden Regeln die Meldung zurueck, bleibt sie offen und geht nach dem Ende des Cooldowns raus (R-1947).
- **Monitoring:** Scheitert die Auswertung eines Checks, steht er auf `unknown` statt auf dem letzten Ergebnis;
  `null` in Temperatur-Overrides bricht die Auswertung nicht mehr ab (R-1958, R-2008).
- **Monitoring:** Checks am selben Mail-Port kommen reihum zum Messen, keiner verliert dauerhaft seinen Zug (R-1959).
- **Monitoring:** System-Jobs (Sammelmeldung, Glocken-Nachholen, Bereinigung) laufen in einem eigenen Pool;
  haengende Checks verzoegern keine Meldung mehr (R-2009).
- **Monitoring:** Je Check wartet hoechstens ein Versand in der Warteschlange (R-2010).
- **Monitoring:** Das Nachholen der Glocke tut ohne Hub-Verbindung nichts und stellt abgelehnte Checks im
  naechsten Lauf hinten an (R-2011).
- **Monitoring:** Widerspruechliche Schwellen in Ressourcen- und SMART-Checks werden mit 422 abgelehnt (R-2012).
