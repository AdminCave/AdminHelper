### Fixed

- **Desktop-Terminal:** Ein Programm mit sehr viel Ausgabe (etwa `cat` einer grossen Datei) haelt an, sobald das
  Terminal mehr als 1 MiB noch nicht verarbeitet hat, statt das Fenster mit gepufferter Ausgabe zu fuellen
  (R-1971).
- **Desktop-RDP:** Abmelden und das Beenden der App beenden die eingebetteten RDP-Sitzungen auch dann, wenn die
  Oberflaeche es nicht mehr tut (R-2182).
