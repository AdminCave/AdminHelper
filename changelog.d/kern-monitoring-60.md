### Changed

- **Monitoring: Listen einer Check-Config:** jeder Eintrag einer Objektliste (etwa `ignore_mounts`) ist hoechstens
  4096 Zeichen lang; laengere lehnt die API mit 422 ab. Listen und Ausnahmen eines Checks werden in linearer Zeit
  zusammengesetzt und aufgeteilt, auch bei vielen Ausnahmen.

### Fixed

- **Monitoring-Ausnahmen: Bedingung auf kleine Kennzahlwerte:** eine Bedingung auf einen Wert unter 0.0001 greift jetzt:
  der Dienst vergleicht Zahlen in der Schreibweise des Desktops (`0.00001` statt `1e-05`).
- **Monitoring-Ausnahmen: Bedingung ohne Objekt:** ist das Objekt einer Bedingung weg, steht die Ausnahme unter
  „Zur Pruefung“ mit dem Grund, dass das Objekt der Bedingung weg ist, statt still fuer immer zu ruhen.
- **Desktop: Objekt-Schublade:** greift eine Ausnahme auf einer Regel des Checks, sagt der Abschnitt Ausnahme nicht
  mehr „Keine Ausnahme.“, sondern nennt die ausgenommenen Regeln.
