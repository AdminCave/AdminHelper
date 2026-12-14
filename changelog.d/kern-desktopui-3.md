### Fixed

- **Desktop: Web-URL host:port:** Eine Web-URL der Form `host:port` ohne Schema gilt wie im Backend als gueltig, statt als unbekanntes Schema abgelehnt zu werden (R-1972).
- **Desktop: Startseite aktualisiert das Monitoring:** Die Startseite laedt den Monitoring-Stand alle 30 Sekunden neu, solange das Fenster sichtbar ist, und einmal beim Wiedersichtbarwerden, statt nur beim Oeffnen (R-1973).
- **Desktop: Infrastruktur zeigt Laden und Fehler:** Die Infrastruktur-Seite zeigt beim ersten Laden einen Ladehinweis statt „Keine Server“; scheitert das Laden, nennt sie den Fehler mit „Erneut versuchen“ und behaelt die bisherige Liste (R-2060).
- **Desktop: Benachrichtigungszentrale zeigt Laden und Fehler:** Die Benachrichtigungszentrale zeigt beim Laden einen Ladehinweis statt „Keine Benachrichtigungen“; scheitert das Laden, nennt sie den Fehler mit „Erneut versuchen“ und behaelt die bisherige Liste (R-2061).
- **Desktop: RDP-Mausrad proportional:** Im eingebetteten RDP folgt das Scrollen dem Ausschlag des Rads oder Touchpads; kleine Touchpad-Schritte summieren sich, statt jeder eine ganze Raste zu scrollen (R-2062).
- **Desktop: fehlende Uebersetzung der Verbindungsliste:** Die Verbindungsliste nennt Screenreadern ihren Namen statt des rohen Schluessels `page.connections`; ein Test prueft jeden im Code angefragten Schluessel in beiden Sprachen (R-2063).
- **Desktop: Fehler ohne Faenger sichtbar:** Ungefangene Fehler und Promise-Ablehnungen erscheinen in der Statusleiste statt nur in der Konsole; bricht die Oberflaeche beim Rendern ab, zeigt sie den Fehler mit „Neu laden“ statt eines leeren Fensters; lassen sich die Einstellungen beim Start nicht laden, nennt die App den Grund mit „Erneut versuchen“ (R-2064).
