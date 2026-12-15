### Changed

- **Agent-CLI:** `provision --token` und `monitor init --api-key` sind veraltet. Sie funktionieren weiter, warnen
  aber auf stderr und fehlen in der Hilfe; ein Wert als Argument steht in der Prozessliste. Stattdessen
  `--token-stdin` bzw. `--api-key-stdin` (R-2024).
