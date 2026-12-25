### Changed

- **Gateway laedt erneuerte Zertifikate selbst nach:** Das Gateway prueft alle 60 Sekunden, ob der ca-issuer neues
  TLS-Material geschrieben hat, und laedt es ohne Neustart, sobald `nginx -t` es annimmt. Es startet erst, wenn der
  ca-issuer gesund ist.
- **ca-issuer prueft `DOMAIN` und `EXTRA_SANS`:** Ein `DOMAIN`, der weder IP-Adresse noch gueltiger Hostname ist,
  beendet den Start mit einer Meldung, die den Wert nennt; ein ungueltiger `EXTRA_SANS`-Eintrag fehlt im Zertifikat
  und steht als Warnung im Log. Eine CSR mit unbekanntem Schluesseltyp beantwortet er mit 403.
- **Gateway mit kurzen Timeouts auf `:443`:** Verbindungen ohne vollstaendigen Anfragekopf schliesst es nach 10
  Sekunden, ruhende nach 15 Sekunden, wie auf den Ebenen ohne Zertifikat. Das Access-Log zeigt das Token von
  Webhook-Triggern nicht mehr.
- **Compose-Haertung:** Jeder Dienst laeuft mit `cap_drop: [ALL]` und nur den Capabilities, die sein Start braucht;
  das Gateway sitzt nicht mehr im Default-Netz, und `pg-backup` begrenzt seine Logs wie die uebrigen Dienste. Der
  ca-issuer kommt ohne die Extras von uvicorn aus.
