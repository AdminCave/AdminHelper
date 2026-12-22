# kern-agent-40 — Agent-Pakete legen ihre systemd-Units nach `/usr/lib/systemd/system`

Roadmap: R-2152 (Kevin 2026-12-09: angenommen; Kevin 2026-12-22: Heavy scenario darf die Session fahren)

## Problem / Motivation
deb und rpm installieren `frpc.service`, `adminhelper-agent.service` und `adminhelper-agent.timer` nach
`/etc/systemd/system` (`apps/agent/build-deb.sh:16,37`, `apps/agent/build-rpm.sh:26,40`,
`apps/agent/rpm/adminhelper-agent.spec:36,43-45,50-52`). Das Verzeichnis gehört dem Admin: Paket-Units gehören nach
`/usr/lib/systemd/system`, damit Admin-Overrides unter `/etc` Vorrang haben und `systemctl mask frpc` (Notaus aus
`docs/admin/agent-deployment.html`) eine Verknüpfung nach `/dev/null` anlegen kann, statt an der Paketdatei unter
`/etc/systemd/system/frpc.service` zu scheitern.

## Ziel & Nicht-Ziele
- Ziel: beide Pakete liefern die drei Units unter `/usr/lib/systemd/system`; nach einem Upgrade von einem Paket mit
  Units unter `/etc` sind Timer und (provisioniert) frpc weiter aktiviert und laufen, ohne Verknüpfung ins Leere.
- Nicht-Ziel: das Upgrade-Verhalten von `prerm` (R-2021, kern-agent-41), die Aufräumschleife der `srm-*`-Units
  (bleibt, sie räumt Units alter Pakete unter `/etc`), `scripts/agent-install.sh` (installiert die Pakete).

## Betroffene Komponenten & Dateien
- `apps/agent/build-deb.sh`, `apps/agent/build-rpm.sh` (Zielverzeichnis von `copy_units`)
- `apps/agent/rpm/adminhelper-agent.spec` (`%install`, `%files`, `%posttrans`)
- `apps/agent/deb/DEBIAN/postinst` (Aktivierung)
- `apps/agent/cmd/adminhelper-agent/packaging_deb_test.go`, `packaging_rpm_test.go`
- `changelog.d/kern-agent-40.md`

## Datenmodell / API / Migrationen
Keine. Die Unit-Namen bleiben; nur der Ort der Paketdateien wandert.

## Externe Integrationen
systemd, `systemd.unit(5)`: Suchpfad der System-Units, `/etc/systemd/system` vor `/usr/lib/systemd/system`;
`systemctl(1)` `reenable` = `disable` + `enable`. Dass `/usr/lib/systemd/system` auch auf Debian-Systemen ohne
usr-Merge (Stretch/Buster) im Suchpfad steht, ist **nicht verifiziert**; die Upgrade-Probe im Heavy-Lauf prüft es
auf den Pool-Vorlagen.

## Upgrade
`systemctl enable` hat beim alten Paket Verknüpfungen wie
`/etc/systemd/system/timers.target.wants/adminhelper-agent.timer → /etc/systemd/system/adminhelper-agent.timer`
angelegt. Das Upgrade entfernt die alte Datei (deb beim Entpacken, rpm beim Löschen des alten Pakets nach dem neuen
`%post`); die Verknüpfung zeigt dann ins Leere, und ein `enable` auf die neue Datei kann an ihr scheitern. Deshalb
aktiviert deb `postinst configure` und rpm `%posttrans` (beide laufen nach dem Entfernen der alten Dateien) mit
`systemctl reenable`, das die alten Verknüpfungen entfernt und neue auf den gültigen Pfad setzt; gestartet wird
danach getrennt (`reenable` kennt `--now` laut `systemctl(1)` nicht). Bedingungen bleiben wie heute: der Timer
immer, frpc nur mit `/etc/frp/frpc.toml`.

## Trade-offs & Alternativen
- Alte Verknüpfungen von Hand umbiegen (`ln -sf`): verdoppelt, was `systemctl` weiß; verworfen.
- `%{_unitdir}` im Spec statt des festen Pfads: braucht `systemd-rpm-macros` im Build-Container; der feste Pfad ist
  auf allen Zielen gleich. Empfehlung: fester Pfad.

## Risiken & Rollback
- Ein Downgrade auf ein altes Paket legt die Units wieder unter `/etc`; dessen `postinst`/`%post` aktiviert mit
  `enable` und trifft dann auf Verknüpfungen nach `/usr/lib` — nicht Teil dieses Vorhabens.
- Rollback: Revert des Commits; ein Upgrade danach räumt mit `reenable` genauso zurück.

## Heavy
`scenario --rpm` und eine Upgrade-Probe alt → neu für deb und rpm auf Lane-VMs: altes Paket (main) installieren,
aktivieren, neues Paket darüber, dann `systemctl is-enabled`, `is-active`, keine Verknüpfung ins Leere unter
`/etc/systemd/system/*.wants/`, Neustart des Timers nach `daemon-reload`.

## Doku-Impact
Keine Seite nennt den Ort der Paket-Units; die Meldung `Unit /etc/systemd/system/frpc.service is masked` in
`agent-deployment.html` bleibt richtig (die Mask-Verknüpfung liegt immer unter `/etc`). Nur
`changelog.d/kern-agent-40.md`.

## Offene Fragen
Keine.
