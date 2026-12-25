### Changed

- **Agent (Windows):** Ein Update, das nach dem Start nicht gesund wurde, versucht der Agent nach 24 Stunden erneut;
  jeder weitere Fehlschlag verdoppelt den Abstand bis auf 30 Tage. Bisher blieb die Version fuer immer ausgelassen.
  Das gilt, sobald der installierte Agent diese Version traegt.
- **Agent (Windows):** Neben `frpc.exe` liegt jetzt der Lizenztext von frp (`LICENSE-frpc.txt`).

### Fixed

- **Agent (Pakete):** Ein Upgrade startet auch eine Unit neu, die laeuft, aber nicht eingeschaltet ist; sie lief sonst
  mit dem alten Binary weiter.
- **Agent:** Die Netzsumme einer Hyper-V- oder Azure-VM mit beschleunigtem Netz zaehlt den Verkehr nicht mehr doppelt.
  Die Summe kann nach dem Update einmal springen.
- **Agent (Windows):** Der Stand des Zeitabgleichs kommt jetzt an (`time_synchronized`); bisher blieb er leer, und die
  Pruefung des Zeitabgleichs hatte dort keine Werte.
- **Agent:** Ein haengendes Laufwerk haelt den Bericht nur noch kurz auf: hoechstens 5 Sekunden bei der Laufwerksliste
  und hoechstens 5 Sekunden bei der Belegung. Ein haengender Mount verzoegert auch die Diensterkennung nicht mehr und
  betrifft nur die Dienste, die auf ihm liegen.
- **Agent:** Ein Thin-Pool im Zustand `Error` gilt als ausgefallen. Dienste mit Umlauten im Namen werden in
  Absturz-Ereignissen von Windows erkannt, und ein Temperatursensor ohne Messwert verschiebt die Namen der anderen nicht.
- **Agent:** Weicht die oeffentliche CA-Kopie fuer apt vom gespeicherten Buendel ab, gleicht der naechste Lauf sie an.
  Die UrBackup-Pruefung meldet sich nur mit der Rundenzahl an, die UrBackup selbst verwendet.
