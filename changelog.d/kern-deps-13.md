### Security

- **Desktop: zbus gehoben:** 5.19.1 und 6.9.0 statt 5.19.0 und 6.3.0 (RUSTSEC-2026-0724: eine D-Bus-Nachricht mit
  unbekanntem Header-Feld trennte das Programm vom Bus; betrifft Linux), dazu
  `field-offset` 0.3.8 statt der zurueckgezogenen 0.3.6; nur das Lockfile, keine Verhaltensaenderung.
