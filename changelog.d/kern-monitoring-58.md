### Security

- **Monitoring: Objektlisten einer Check-Konfiguration begrenzt:** Die Objektlisten (`ignore_mounts`, `ignore`,
  `services`, `ignore_devices`, `exclude_vmids`, `ignore_containers`) nehmen beim Speichern hoechstens 500 Eintraege,
  die Textform von `ignore` hoechstens 16384 Zeichen; doppelte Eintraege werden in linearer Zeit entfernt.
