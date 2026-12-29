### Added

- **Provisionierung: offene Tokens widerrufen:** `DELETE /api/servers/{id}/provision/tokens/{token_id}` und der Knopf
  *Widerrufen* im Provisionierungs-Tab entwerten ein Provision-Token. Je Server gilt nur noch das zuletzt erzeugte
  offene Token; ein neues entwertet die noch nicht eingeloesten desselben Servers. Hat der Agent das Token schon
  eingeloest, auch bei gleichzeitiger Aktivierung, antwortet die Route mit 409; der Desktop meldet das und laedt die
  Liste neu.

### Changed

- **FRP: Tunnel-Schluessel rotieren bei Zugriffsverlust:** Wird ein Benutzer geloescht, eines seiner Geraete
  widerrufen, ihm die Admin-Rolle oder eine Server-Zuordnung entzogen, rotiert der Server die `secretKey`s der
  STCP-Tunnel, die er nicht mehr sehen darf. Agents holen die neuen Schluessel beim naechsten Lauf.
- **FRP: Geheimnisse verschluesselt gespeichert:** `auth.token`, Dashboard-Passwort und die Secret-Keys der
  STCP-Tunnel liegen verschluesselt in der Datenbank (Schluessel aus `SECRET_KEY`); das Update verschluesselt die
  vorhandenen Werte. Nach einem Wechsel von `SECRET_KEY` oder einer Wiederherstellung ohne ihn sind sie neu zu setzen
  (Doku: FRP-Tunnel).
- **Provisionierung: Installer passend zur Server-Version:** Die Installationsbefehle im Provisionieren-Fenster laden
  `agent-install.sh` und `agent-install-bsd.sh` aus dem Tag der laufenden Server-Version statt aus `main`.

### Security

- **Geraete-Selbstwiderruf:** Der Server prueft die Herkunft der Anfrage strenger.
