### Added

- **Monitoring: neue Server-Seite mit Objekten:** Die Server-Seite des Desktop-Clients zeigt einen Server als seine
  Objekte: im Kopf Zustand, Abdeckung und einen Balken je Zustand, darunter Kacheln fuer CPU, Arbeitsspeicher, Updates
  und Neustart, die offenen Probleme und alle Objekte nach Art gruppiert, je Zeile mit der ersten Kennzahl und ihren
  Schwellen. Ein Klick oeffnet die Schublade des Objekts (nur lesend) mit Kennzahlen, Eigenschaften, dem Verlauf der
  letzten 30 Tage, Regeln, Ausnahme und Rohdaten. Der Schalter "Bisherige Ansicht" zeigt die Karten wie bisher; nur
  dort gibt es vorerst Scannen, Wartungsfenster, neue Checks, Funde und Kosten.
- **Monitoring: Serverliste nach Zustand oder Name, auf schmalen Fenstern einklappbar:** Bis 760 Pixel Breite liegt
  die Serverliste der Uebersicht hinter einem Knopf, der die Server mit Problemen zaehlt.
- **Monitoring: Kennzahlen und Eigenschaften je Objekt:** Die eingebauten Checks nennen je Objekt bis zu vier
  Kennzahlen mit ihren Schwellen und bis zu acht Eigenschaften, etwa Belegung und Dateisystem eines Mounts, Temperatur
  und Modell einer Platte oder das Image eines Containers. `GET /api/monitoring/objects` liefert sie als `metrics` und
  `attributes`, `GET /api/monitoring/objects/history` die Statuswechsel eines Objekts (admin-only). Die Migration
  `d0f2a4c6e8b0` legt dafuer die Spalte `monitor_states.object_values` an.
