### Fixed

- **Install und Update: Eigentuemer und Release-Tag:** `install.sh` und `update.sh` entpacken Bundle und Agent-Repo
  mit dem ausfuehrenden Konto als Eigentuemer; `update.sh` nennt Pfade des Installationsverzeichnisses, die einem
  anderen Konto gehoeren, mit dem passenden `chown`-Befehl. Ohne `--ref` nimmt der Installer nur ein Release mit
  einem Tag der Form `vX.Y.Z` und bricht sonst mit Hinweis auf `--ref` ab.
- **Diagnose:** Das Diagnosepaket maskiert die Werte aller Schluessel aus `.env.example`.
- **Deinstallation:** `uninstall.sh` loescht Host-Daten nur mit dem per Digest gepinnten PostgreSQL-Image der
  Installation und ohne Netz; mit `--rmi` entfernt es die Images danach, jedes einmal.
- **Agent-Installation:** Kennt der installierte Agent `--ca-fp` nicht, bricht `agent-install.sh` vor der
  Provisionierung ab und nennt das Server-Update als Weg; der Token bleibt unbenutzt.
