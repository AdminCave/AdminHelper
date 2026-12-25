### Added

- **Monitoring: Reiter Objekte:** Alles, was die Checks bewerten, steht in einer Liste ueber alle Server, das
  Schlechteste zuerst, mit Suche, Filter und Schublade.
- **Monitoring: Querschnitte:** Neun Ansichten ueber alle Server: Platten, Pools, Mounts, Container, Dienste,
  Zertifikate, Domains, Updates und Backups. Jede Zeile zeigt den Zustand und die wichtigsten Kennzahlen, die Details
  stehen in der Schublade.
- **Monitoring: Backups:** Ausgenommene und gestoppte Gaeste bleiben sichtbar, mit ihrem Grund. Die Ansicht zeigt den
  Zeitpunkt der letzten Sicherung, den Ablageort und die Pruefung.
- **Monitoring: Ausnahme fuer den ganzen Cluster:** Eine Ausnahme fuer das Backup eines Gastes gilt auf jedem Knoten
  des Proxmox-Clusters, auch nach einem Umzug des Gastes. Die API kennt dafuer `scope_kind` `cluster`.
- **Monitoring: Ausnahme direkt in der Zeile:** Platten, Pools, Mounts, Container, Dienste, Backups und der Reiter
  Objekte haben je Zeile einen Knopf zum Anlegen und Aufheben einer Ausnahme. Fuer einen Dienst wirkt sie bisher nur im
  Modus `auto`.
- **Monitoring: SMART je Platte:** Die Schublade zeigt das Urteil des Laufwerks, die Sektoren, Temperatur und
  Abnutzung mit ihren Schwellen, dazu die Rohdaten.
- **Monitoring: Verbinden:** Der Kopf der Server-Seite startet eine Verbindung zum Server, bei mehreren mit Auswahl.
- **Monitoring: Verlauf und Dienste auf der Server-Seite:** Der Verlauf der Kennzahlen und die Liste aller Dienste
  stehen jetzt auf der Server-Seite.
- **Monitoring: Metriken fuer nicht bewertete Gaeste:** `proxmox_backup_excluded` und `proxmox_backup_stopped` zaehlen
  die ausgenommenen und die gestoppten Gaeste eines Backup-Checks.

### Changed

- **Monitoring: Problem ohne Objekt:** Hat ein Check ein Problem, das keines seiner Objekte traegt (ein OOM-Kill,
  abgeworfene Last, ein Docker-Daemon, der nicht antwortet), steht der Check selbst als Objekt neben ihnen.
- **Monitoring: Kennzahl einer Zeile:** Zeilen und Kacheln der Server-Seite zeigen die Kennzahl, die den Zustand
  ausloest, nicht mehr immer die erste. Eine Platte mit schwebenden Sektoren zeigte bisher ihre Temperatur.
- **Monitoring: Grund fuer ausbleibende Meldungen:** Host down, Wartungsfenster oder stiller Check stehen im Kopf der
  Schublade und der Server-Seite.

### Removed

- **Monitoring: bisherige Server-Ansicht:** Der Schalter „Bisherige Ansicht“ entfaellt, die Server-Seite und die
  Querschnitte zeigen alles, was sie zeigte. Die Reiter Backups, Zertifikate und Updates sind Ansichten im Reiter
  Querschnitte.

### Fixed

- **Desktop: waagerechte Scrollbalken:** Sie sind so schmal wie die senkrechten und verdecken keine Tabellenzeile mehr.
