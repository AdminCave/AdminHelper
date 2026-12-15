### Fixed

- **Web: Benutzer bearbeiten:** Speichern schickt Admin-Recht und Serverzuweisung nur, wenn sie sich im Dialog geaendert haben (R-2086).
- **Web: FRP-Status zeigt den Ladefehler:** Scheitert das Laden des FRP-Status, nennt der Dialog den Fehler mit "Erneut versuchen", statt dauerhaft "Wird geladen" zu zeigen (R-2087).
- **Web: Laden, Fehler und leer getrennt:** Benutzer, API-Keys, Webhooks, Audit, FRP und Zertifikate zeigen beim Laden einen Ladehinweis, bei einem Fehler den Fehler und nur bei wirklich leerer Liste den Leerhinweis (R-2088).
- **Web: Fehlermeldungen bleiben stehen:** Fehler-Hinweise verschwinden nicht mehr von selbst, sondern bleiben, bis man sie schliesst; Screenreader sagen Fehler an und nennen die Art jedes Hinweises (R-2089).
- **Web: Dialoge schliessen nicht versehentlich:** Ein Klick, der im Dialog beginnt und daneben endet, schliesst ihn nicht mehr; Dialoge mit einem einmal angezeigten Token oder API-Key fragen vor dem Schliessen per Esc oder Klick daneben nach (R-2090).
- **Web: Test-Versand von Benachrichtigungen:** Das Web-Panel wartet beim Test-Versand von Kanaelen und Vorlagen so lange wie der Server, statt vorher mit einem Zeitfehler abzubrechen (R-2091).
- **Web: schmale Fenster und Kontrast:** Unter 768 px zeigt die Seitenleiste nur Symbole (mit Namen als Tooltip), breite Tabellen scrollen in sich; schwacher Text und helle Warnfarbe erreichen den Kontrast 4,5:1 (R-2093, R-2094).
