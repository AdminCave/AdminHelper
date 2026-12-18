### Fixed

- **Desktop: Doku-Links der installierten Version:** Links in die Dokumentation oeffnen die Seiten der installierten Version statt des aktuellen Hauptzweigs (R-2179).
- **Desktop: Start nach einem Paket-Update:** Unter Linux funktionieren nach einem Paket-Update bei laufender App das Oeffnen und Loeschen eines Workspace und der Start des Pickers wieder, statt mit "nicht gefunden" zu scheitern (R-2177).
- **Desktop: Loeschen ueber die Frist hinaus:** Ein Workspace-Purge, der laenger als zwei Minuten laeuft, wird weiter beaufsichtigt; bei Erfolg verschwindet der Workspace aus der Liste, ein zweites Loeschen wartet auf ihn, und endet der Launcher vorher, raeumt sein naechster Start den Eintrag (R-2050).
