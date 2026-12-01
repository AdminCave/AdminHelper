### Security

- **Web und Desktop: Dev-Abhaengigkeiten mit Advisory:** `cross-spawn` 7.1.2 (GHSA-ghv9-86vm-4v8m) ersetzt die
  betroffene Version in den Lockfiles von `apps/web`, `apps/desktop/ui` und `apps/desktop/e2e`, `minimatch` 11.0.10
  (GHSA-g3hv-75wg-m249) in `apps/web` und `apps/desktop/ui`; beide stecken nur in Dev-Werkzeugen (Lint, in
  `apps/desktop/e2e` auch das wdio-Setup), nicht im ausgelieferten Bundle.
