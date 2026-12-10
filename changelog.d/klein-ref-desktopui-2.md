### Fixed

- **Desktop: Ansible-Seite mit Wiederholen:** Nach einem Ladefehler bietet die Seite einen Wiederholen-Knopf, und der
  Ladetext ersetzt die Seite nur noch, wenn noch keine Daten da sind.
- **Desktop: Kopfzeile von Terminal und RDP:** Ein langes Ziel wird mit Auslassungspunkten gekuerzt, statt die Knoepfe
  rechts abzuschneiden.
- **Desktop: Sitzungs-Tab abloesen per Tastatur:** Shift+D loest den aktiven Sitzungs-Tab ab.
- **Desktop: Doppelklick-Schutz:** "Token erzeugen" und der manuelle Lauf im Monitoring-Tab sind gesperrt, solange ihre
  Anfrage laeuft; ein Doppelklick erzeugt keinen zweiten Token mehr.
- **Desktop: Bedienung und Barrierefreiheit:** Die Sprachauswahl hat einen zugaenglichen Namen, die Tabs des Verbindungs-Editors
  verweisen auf ihr Panel, und Menues bleiben im Fenster.
- **Desktop: Ports und Sync-Intervall:** Ports ausserhalb von 1 bis 65535 und ein Intervall ausserhalb von 1 bis 1440
  Minuten werden am Feld abgewiesen, nicht erst als Fehler von der Rust-Seite.
- **Desktop: einzelner Messpunkt im Diagramm:** Ein Messpunkt zwischen zwei Luecken wird als kurzer Strich gezeichnet.

### Changed

- **Desktop: Schriftgroessen und Farben aus Tokens:** Terminal, Einstellungen und Verbindungen nutzen die Schriftstufen
  und Theme-Farben statt fester Werte; der Geheimnis-Umschalter zeigt ein Icon statt eines Emojis. Im hellen Theme ist
  die Schrift auf gruenen Knoepfen jetzt weiss statt schwarz, der Schatten der RDP-Leiste ist etwas staerker.
- **Desktop: Build:** Der tote Alias `$modals` entfaellt, die Abdeckung misst auch die Komponenten, und Sourcemaps
  entstehen nur noch in Debug-Builds.
