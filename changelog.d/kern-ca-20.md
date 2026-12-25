### Fixed

- **CA-Issuer:** Die Rotation legt die oeffentlichen Zertifikate immer mit Modus 0644 ab. Bisher verengte ein strenger
  umask den Modus (R-2447).
