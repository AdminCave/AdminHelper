# Monitoring: Kappung der Mount- und Sensor-Serien je Server

Roadmap R-2006 (Zug kern-monitoring-63).

## Problem
Der Push-Handler (`apps/monitoring/app/routers/agent.py`, `_report_lines`) schreibt je gemeldetem Mount `monitor_agent_disk_percent` und je Sensor `monitor_agent_temp` mit dem Namen als Tag. Die Länge dieser Tag-Werte ist nicht begrenzt. Die Zahl der Einträge ist zwar je Report begrenzt (`capped_objects`, 500), nicht aber die Zahl der verschiedenen Namen eines Servers über die Zeit. Ein überlanger Wert kann außerdem eine Zeile erzeugen, die VictoriaMetrics ablehnt, und die Zeilen anderer Server teilen sich denselben Batch.

## Ziel und Nicht-Ziele
- Ziel: Ein Tag-Wert `mount` oder `sensor` über `MAX_TAG_CHARS` (256 Zeichen) wird nicht geschrieben. Die Serie entfällt; der Wert wird nicht gekürzt, weil gekürzte Namen verschiedene Objekte in eine Serie legen würden.
- Ziel: Je Server und Art (`mount`, `sensor`) schreibt der Push-Handler höchstens `MAX_SERIES_NAMES` (100) verschiedene Namen innerhalb von 24 Stunden. Ein neuer Name darüber entfällt, bekannte Namen schreiben weiter. Der Speicher dafür liegt im Prozess und beginnt nach einem Neustart leer.
- Ein Entfallen wird höchstens einmal je Server, Art und Stunde als Warnung geloggt.
- Nicht-Ziel: Die Bewertung durch `agent_resources` ändert sich nicht. Die Kappung betrifft nur die Zeitreihen des Push-Handlers.
- Nicht-Ziel: Andere Tag-Quellen (Check-Namen, SMART-Geräte) bleiben unverändert.

## Betroffene Komponenten und Dateien
- `apps/monitoring/app/routers/agent.py` (`_report_lines`, Schleifen über `disks` und `temperatures`, heute Zeilen 417 bis 428).
- `apps/monitoring/tests/test_agent_report.py`.
- `docs/developer/monitoring.html` und `docs/en/developer/monitoring.html` (Absatz zum Push-Handler).
- `changelog.d/kern-monitoring-63.md`.

## Datenmodell, API, Migrationen
Keine. Das Line-Protocol bleibt unverändert, es entfallen nur Zeilen.

## Trade-offs
- Entfallen statt Kürzen: Kürzen würde Namen zusammenlegen und Verläufe vermischen.
- Speicher im Prozess statt Abfrage an VictoriaMetrics: Der Speicher kostet nichts je Report. Nach einem Neustart zählt das Fenster neu; das genügt, weil die Kappung die Zahl je Fenster begrenzt.
- 100 Namen je Art: Das liegt weit über den Mounts und Sensoren eines üblichen Hosts. Ein Host mit mehr verliert den Verlauf der Namen über der Grenze, die Bewertung aber nicht.

## Risiken und Rollback
Gering. Ein Host mit mehr als 100 echten Mounts verliert Verlaufsdaten über der Grenze. Rollback: den Task-Commit revertieren.

## Doku-Impact
Der Absatz zum Push-Handler im Entwickler-Kapitel Monitoring (DE und EN) nennt beide Grenzen. Dazu ein Changelog-Fragment.

## Offene Fragen
Keine.
