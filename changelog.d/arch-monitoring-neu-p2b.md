### Added

- **Monitoring: Ausnahmen im Desktop:** Admins legen eine Ausnahme aus der Schublade eines Objekts an oder aendern
  sie (*Ausnahme anlegen …*) — mit Wirkung (nicht pruefen, pruefen und nicht bewerten, bewerten und nicht melden),
  Geltung, Dauer (dauerhaft, bis, wiederkehrend), Grund, der Zahl der betroffenen Objekte und einer Rueckfrage vor dem
  Schreiben. Beim Server gibt es dazu *Nur fuer mich still* (hoechstens 7 Tage).
- **Monitoring: Reiter Ausgeblendet:** listet jede Ausnahme mit Zustand und Spur in den Gruppen *Zur Pruefung*,
  *Aktiv*, *Ruht* und *Erloschen*, dazu die eigenen Stummschaltungen aus der Glocke; *Bestaetigen* nimmt eine
  migrierte, alte oder gegenstandslose Ausnahme fuer 90 Tage aus der Pruefung (`POST /exceptions/{id}/review`).
- **Monitoring: Ausnahme fuer eine Regel:** `scope_kind` `rule` nimmt eine Regel eines Modul-Checks aus der
  Bewertung; die uebrigen Regeln bewerten weiter, die Schublade markiert die Regel als *ausgenommen* (R-1826).
- **Monitoring: Ausnahme fuer einen Tag:** `scope_kind` `tag` gilt fuer alle Server mit einem Tag, etwa einen
  Cluster, und `check_type` laesst sich auf Server mit einem Tag beschraenken (R-1885).
- **Monitoring: Bindung und Bedingung:** Eine Ausnahme *Pruefen, nicht bewerten* auf einem Mount, einer Platte,
  einem Container oder einem Gast-Backup erlischt, sobald sich der gebundene Wert aendert; eine Bedingung laesst eine
  Ausnahme nur gelten, solange ein anderes Objekt des Servers einen Wert meldet. *Pruefen, nicht bewerten* gilt jetzt
  auch bis zu einem Zeitpunkt oder wiederkehrend.

### Fixed

- **Desktop: Serverliste bleibt sichtbar:** Die Liste der Server im Monitoring bleibt beim Scrollen im Blick (R-1892).
