### Fixed

- **Monitoring: Nextcloud AIO warnt auch bei einem haengenden Backup aus der Oberflaeche:** Ein in der Oberflaeche
  von All-in-One gestartetes Backup hat jetzt ein Alter (Laufzeit des Containers `nextcloud-aio-borgbackup`). Laeuft
  es laenger als sechs Stunden, warnt der Check `Containers`, statt dass der Status-Check unbegrenzt ruht.
