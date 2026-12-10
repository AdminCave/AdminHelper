### Changed

- **Zertifikate: Grenzen der Ausgabe:** Der ca-issuer signiert nur noch CSRs mit einem ECDSA-P-256-Schluessel, wie
  ihn Agent und Desktop erzeugen, und nimmt je Geraet hoechstens 10 Erneuerungen in 24 Stunden an; beides lehnt er
  sonst mit 403 ab.
- **Root-Passphrase: mindestens 20 Zeichen:** Eine neue Root-Passphrase (erster Start, `rotate-root stage`) braucht
  mindestens 20 Zeichen; eine bestehende Root startet weiter wie bisher. Die CLI entfernt Leerraum am Anfang und Ende
  einer eingegebenen Passphrase.
