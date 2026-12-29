### Added

- **Monitoring: Nicht pruefen mit Dauer und fuer mehr als einen Check:** „Nicht pruefen“ gilt jetzt auch bis zu einem
  Zeitpunkt oder in einem wiederkehrenden Fenster, und auf einem Objekt, einem Check-Typ, einem Server oder einem Tag.
  Ein Server, der nachts aus ist, meldet so keinen Alarm; danach laufen seine Checks von selbst weiter.
- **Monitoring: Nicht bewerten fuer ganze Checks:** „Pruefen, nicht bewerten“ gibt es jetzt auch fuer einen Check, einen
  Check-Typ, einen Server oder einen Tag. Der Check misst weiter und zeigt seine Werte, zaehlt aber nicht und meldet
  nichts.
- **Monitoring: Nicht melden fuer ein Objekt oder eine Regel:** Eine einzelne Platte oder Regel laesst sich
  stummschalten; faellt daneben eine zweite Platte aus, kommt deren Meldung.

### Changed

- **Monitoring: Vorrang der Ausnahmen:** Gelten mehrere ueber einem Objekt, zaehlt zuerst die staerkere Wirkung, dann
  die engste Geltung.
- **Monitoring: Schalter eines Checks:** Haelt eine Ausnahme mit Dauer oder auf Check-Typ, Server oder Tag den Check
  an, nennen Schublade und Serverseite sie statt des Schalters; ueber die API antwortet das Einschalten mit 409.

### Fixed

- **Monitoring: keine falsche Entwarnung zu Beginn eines Zeitfensters:** Oeffnete sich das Fenster einer Ausnahme ueber
  einem kranken Objekt, meldete der Check „wieder OK“. Die Ausnahme beginnt jetzt still, und die Glocke sagt „closed by
  an exception“.
