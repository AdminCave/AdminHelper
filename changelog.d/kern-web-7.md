### Fixed

- **Web-Panel:** Ein Pfad wie `#/constructor` zeigt die Seite "nicht gefunden" statt einer leeren Seite (R-2216).
- **Web-Panel:** Groessen ab einem Terabyte und unter einem Byte werden im FRP-Status richtig angezeigt (R-2217).
- **Web-Panel:** Der Schalter eines Hooks sendet den gewaehlten Zustand statt ihn umzukehren; eine veraltete Liste
  schaltet einen Hook nicht mehr versehentlich aus oder ein (R-2213).
- **Web-Panel:** Eine spaete Antwort ueberschreibt keinen inzwischen geoeffneten Dialog mehr (FRP-Vorschau,
  Hook bearbeiten) (R-2215).
- **Web-Panel:** Die Rueckfrage vor dem Loeschen nennt den Benutzer, den API-Key oder den Hook (R-2214).
- **Web-Panel:** Jede Seite hat eine Hauptueberschrift, und der Tab-Titel nennt die Seite. Der FRP-Status zeigt den
  Zustand als Text neben der Farbe, jede Spalte hat einen Kopf, und nach "Erneut versuchen" bleibt der Fokus im
  Dialog (R-2095).

### Changed

- **Web-Panel (Tests):** Ein Vertragstest haelt die Hook-Ereignisse, den FRP-Supervisor-Status und die
  Logo-Groessengrenze am Server fest (R-2218). Der Live-Smoke besucht auch Zertifikate und Benachrichtigungen, eine
  E2E-Journey prueft Abmelden und abgelaufene Sitzung, und in der CI laesst ein erst im Wiederholungslauf gruener
  Test den Lauf scheitern (R-2096).
