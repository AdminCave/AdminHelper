### Fixed

- **Monitoring: Daempfung von Probe-Checks zaehlt Messungen:** Eine Probe, die stuendlich misst, wird nicht mehr nach drei Berichten desselben Ergebnisses kritisch, sondern erst nach drei Messungen; eine Neubewertung nach einer Ausnahme zaehlt nicht mit und behaelt die Neustart-Warnung von Docker und den Lastabwurf des Berichts.
- **Monitoring: Ersatz-Objekt eines Probe-Checks:** Das Objekt der Art Check zeigt die Werte des letzten Laufs als Kennzahlen, sein Verlauf nur die Zeit ohne eigene Objekte; waehrend der Haltezeit steht es beim gemeldeten Problem statt auf nicht erhoben.
- **Monitoring: Alles jetzt pruefen nach einem Fehler:** Scheitert die Anfrage, wirkt der naechste Druck sofort statt erst nach 15 Minuten.
- **Desktop: Objekt-Seite bei einem Ladefehler:** Die Liste und die geoeffneten Gruppen bleiben stehen, der Fehler steht darueber.
