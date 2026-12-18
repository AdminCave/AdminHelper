### Fixed

- **Desktop: Vorlage erst nach Rueckfrage entfernen:** Das Entfernen einer Template-Zuweisung loescht deren Checks und Alerts erst nach einer Bestaetigung.
- **Desktop: Monitoring bei einem Ladefehler:** Ein gescheiterter Status-Abruf behaelt die zuletzt geladenen Checks und zeigt den Fehler darueber; Alerts, Log und Templates zeigen beim Laden einen Hinweis und bei einem Fehler den Fehler mit Erneut versuchen statt einer leeren Liste.
- **Desktop: Grafiken laden seltener neu:** Kosten-Karte, Heartbeat, Sparklines und Detailgrafik laden nur bei einem neuen Server oder Check, Zeitraum oder Rastertakt neu und leeren sich nicht mehr mit jedem Abruf.
- **Desktop: Alert-Log und Regelliste mit Namen:** Das Log nennt Check, Server und Regel statt gekuerzter IDs, die Regelliste zeigt Server, Template oder alle Server.
- **Desktop: Compose-Gruppen bleiben offen oder zu:** Ein auf- oder zugeklapptes Compose-Projekt behaelt seinen Zustand ueber jeden Abruf.
- **Desktop: Check-Zeile:** Der Ein/Aus-Knopf bleibt bis zur Antwort gesperrt, ein Doppelklick schaltet also nicht zurueck; die Zeile klappt ueber einen eigenen Knopf auch mit der Leertaste auf, und der Statuspunkt hat einen Namen fuer Screenreader.
- **Desktop: Einheit je Messreihe:** Grafik und aktuelle Werte nehmen die Einheit aus der Reihe; eine Temperatur steht in Grad auf eigener Achse, nur Prozentwerte bleiben bei 0 bis 100.
- **Desktop: SMART ohne Temperatur:** Eine Platte ohne gemeldete Temperatur zeigt einen Strich statt 0 Grad, die Kopfzeile laesst dann max weg.
- **Desktop: Statusleiste nach Zeit:** Die Leiste verteilt die Zustaende nach ihrer Dauer ueber den ganzen Zeitraum bis jetzt, zeigt Zeiten ohne Messung grau und nennt je Abschnitt Zustand und Zeitraum, auch fuer Screenreader.
