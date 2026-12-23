### Changed

- **Monitoring, SMART:** Gemeldete nicht korrigierbare Fehler, UDMA-CRC-Fehler und NVMe-Medienfehler zaehlen nur
  noch ab einer Basislinie je Platte. *Basislinie neu lernen* im Check-Dialog eines `smart_health`-Checks quittiert
  bekannte alte Fehler, jeder weitere Anstieg schlaegt wieder an.

### Fixed

- **Monitoring, Templates:** Aenderungen an Alert-Regeln aus einem Template bleiben ueber den naechsten Sync
  erhalten, und eine geloeschte Template-Regel bleibt geloescht, bis sie wiederhergestellt wird.
- **Monitoring, Templates:** Zwei gleichzeitige Syncs legen einen Check oder eine Alert-Regel nicht mehr doppelt an;
  vorhandene Dubletten entfernt das Update.
