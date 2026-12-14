### Changed

- **Monitoring:** Der Host Ping nimmt IPv6-Adressen an; ein Ziel muss mit einem Buchstaben oder einer Ziffer
  beginnen (R-2139).
- **Monitoring:** Die Reihe `zfs_capacity_<pool>` traegt nur noch Buchstaben, Ziffern und `_`. Ein Pool mit
  anderen Zeichen im Namen (etwa `data-pool`) bekommt eine neue Reihe, der Verlauf der alten endet (R-2140).

### Fixed

- **Monitoring:** Die Sammelmeldung der Agents liest Stummschaltungen und Ausnahmen einmal je Lauf statt je Check;
  der Template-Sync liest die Ausnahmen einmal je Server (R-2138).
- **Monitoring:** Wirft ein Check unerwartet, nennt die Meldung nur den Fehlertyp; den Text bekommt das Dienst-Log
  (R-2141).
- **Monitoring:** Loescht die Uebernahme eines Fundes einen Check mit offenem Alarm, geht seine Entwarnung raus
  (R-2142).
- **Monitoring:** Beim Stopp wartet der Dienst bis zu fuenf Sekunden auf laufende Checks und noch nicht versandte
  Alarme (R-2143).
- **Monitoring:** Die Erkennung von Compose-Projekten waechst linear mit der Zahl der Container (R-2144).
