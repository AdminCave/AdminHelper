### Fixed

- **Monitoring: Ausnahme beenden:** Beendet das System eine Ausnahme zeitgleich, bleibt sein Ende samt Grund
  erhalten; der Aufruf von `DELETE /exceptions/{id}` meldet dann 409 statt es zu ueberschreiben.
- **Desktop: Regel-Ausnahmen im Objekt-Drawer:** Der Hinweis zu Regeln, die per Ausnahme aus der Bewertung
  genommen sind, ist bei mehreren Regeln nicht mehr schief formuliert.
