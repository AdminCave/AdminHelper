### Fixed

- **Agent-Monitoring:** Temperaturen behalten die gelesenen Werte, wenn gopsutil Warnungen meldet; doppelte
  Sensornamen bekommen `_2`, `_3` (R-1961, R-2029). Die Plattenbelegung unter Linux und Windows hat eine Frist von
  5 s je Mount, ein haengendes Laufwerk haelt den Lauf nicht mehr an (R-1963). Nach einer Stunde Lastabwurf misst
  jeder vierte Lauf wieder alles (R-1964). Scheitert `systemctl list-unit-files`, fehlt `enabled_inactive`, statt
  leer und damit gesund zu wirken (R-2028). `needs-restarting -r` laeuft hoechstens stuendlich (R-2030), `smartctl`
  hoechstens viermal gleichzeitig (R-2156).
- **Agent unter Windows:** Das Dienst-Inventar kommt aus der Dienst-API statt aus der Ausgabe von `sc query`
  (R-1962). Die Netzsummen zaehlen nur Hardware-Adapter, Team- und vEthernet-Adapter nicht mehr doppelt; die Summe
  kann nach dem Update einmal springen (R-2031).
- **Agent-Erkennung:** Marker-Pfade in privaten Verzeichnissen und Links dorthin gelten als nicht vorhanden; ein
  gespeicherter Plan gilt hoechstens sieben Tage (R-2157).
- **Agent:** Die Server-ID wird im Report-Pfad kodiert (R-2158); ein OPNsense-Dienst mit leerer Instanz-ID heisst
  ohne leere Klammern (R-2160). Der systemd-Timer verzichtet auf das wirkungslose `Persistent=` (R-2153).
