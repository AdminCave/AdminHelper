### Fixed

- **Agent-Enrollment:** Die Antwort des Issuers wird vor dem Ersetzen der Identitaet geprueft (PEM, eigener Schluessel,
  Kette); eine kaputte Antwort laesst die alte Identitaet stehen (R-1960). Bricht der Agent mitten im Austausch der
  Identitaet ab, vollendet der naechste Start den Austausch, statt halbe Dateien zu loeschen (R-2149).
- **Agent unter Windows:** Das Self-Update behaelt ein Release nur noch, wenn sein erster Zyklus Sync und Push ohne
  Fehler schafft; vorher genuegte ein beliebiger beendeter Zyklus (R-2022).
- **Agent `service uninstall`:** Unter Linux schaltet es Timer, Agent-Service und `frpc.service` ab und meldet einen
  gescheiterten Schritt als Fehler statt als Erfolg; die Units bleiben beim Paket. Unter FreeBSD stoppt es auch den
  Tunnel (R-2023). `service install` legt unter FreeBSD die Binary atomar ab (R-2155).
- **Agent-CLI:** Ein Fehler im Betrieb erscheint einmal und ohne Usage-Text; ein falscher Aufruf zeigt die Usage
  weiter (R-2151).
