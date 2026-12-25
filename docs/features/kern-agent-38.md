# kern-agent-38 — Agent: systemd-Units nachschärfen, Sonden robuster

Roadmap: R-2025, R-1965, R-2032, R-2033, R-2034, R-2035, R-2036, R-2037, R-2038, R-2161, R-2162.

## Problem / Motivation
Ein Bündel aus dem Projekt-Audit vom 2026-12-09, alles im Agenten:

- **R-2025:** Die mitgelieferten systemd-Units (`apps/agent/systemd/frpc.service`,
  `apps/agent/systemd/adminhelper-agent.service`) nutzen die Sandbox-Direktiven von systemd nur teilweise.
  `frpc.service` hat einen konservativen Satz, `adminhelper-agent.service` nur Ressourcen-Deckel.
- **R-2032:** `callSensor` fängt eine Panic nur in der eigenen Goroutine. Drei Hilfs-Goroutinen haben kein eigenes
  `recover`: `untilDone` in `sensor_local.go`, `wmiQuery.run` in `wmi_windows.go` und `winUpdates` in
  `winviews_windows.go`. Eine Panic dort beendet den ganzen Agenten.
- **R-1965:** Ein Konfigurationstest, den ein Signal beendet (etwa der OOM-Killer unter `MemoryMax`), meldet
  `config_ok=false` statt eines Fehlers der Sonde. Betroffen sind `app_web.go`, `app_conftest.go` und
  `app_samba.go`.
- **R-2033:** Vor systemd 246 beachtet `journalctl --output=cat` die Option `--output-fields` nicht. Der
  `log`-Sensor zählt dann Zeilen der Nachrichten statt Einträge.
- **R-2034:** `pm2 jlist` und `smbstatus` geben unbegrenzt viel Ausgabe in den Speicher des Agenten. Wie viel,
  bestimmen unprivilegierte Nutzer.
- **R-2035:** `runuser` öffnet je Aufruf eine PAM-Sitzung und schreibt dabei zwei auth-Logzeilen je Sonde und
  Intervall.
- **R-2036:** `lvs` liest alle 300 s jedes PV und weckt dabei schlafende Platten.
- **R-2037:** Die Merkliste umgeleiteter Ports (`redirectTTL`, 1 h) lebt nur im Prozess. Im Oneshot-Betrieb ist
  sie beim nächsten Lauf leer.
- **R-2038:** `win_updates` verwirft das Ergebnis einer Suche, die länger als das Zeitlimit läuft. Langsame Hosts
  melden deshalb dauerhaft einen Timeout.
- **R-2161:** `repadmin` wird über den `PATH` gesucht, `appcmd` dagegen über den absoluten Pfad.
- **R-2162:** Der UrBackup-Login nimmt bis zu 10 Mio. PBKDF2-Runden an, die der lokale Dienst vorgibt, und bricht
  dabei nicht über `ctx` ab.

## Ziel & Nicht-Ziele
- Ziel: Jede Zeile ist mit einem Test behoben, der den Fund zeigt. Die Units tragen die zusätzlichen Direktiven,
  und ein Paket-Test hält sie fest.
- Nicht-Ziel: `execx` umbauen (ein Standarddeckel für alle Werkzeuge). Ebenso nicht: `SystemCallFilter` für die
  Agent-Unit, denn die startet fremde Werkzeuge in großer Zahl.

## Betroffene Komponenten & Dateien
Nur `apps/agent`:
- `systemd/`
- `internal/service/service_linux_test.go` und `cmd/adminhelper-agent/packaging_*_test.go` (Unit-Inhalt)
- `internal/probe/`: `sensor_local.go`, `wmi_windows.go`, `winviews_windows.go`, `app_web.go`, `app_conftest.go`,
  `app_samba.go`, `sensor_app.go`, `sensor_log.go`, `app_pm2.go`, `sensor_sql.go`, `app_backup.go`,
  `app_moodle.go`, `host_storage.go`, `guard.go`, `probe.go`
- `internal/execx/`
- `internal/monitor/reportstate.go`

## Datenmodell / API / Migrationen
Keine Server-API. Der Report-Zustand auf dem Host (`reportState`, JSON) bekommt für R-2037 ein optionales Feld.
Ein alter Zustand ohne dieses Feld bleibt lesbar.

## Externe Integrationen
- systemd.exec(5): Sandbox-Direktiven und ihre Mindestversionen. Alte systemd-Versionen ignorieren unbekannte
  Direktiven mit einer Warnung.
- journalctl(1) mit `--output=json` und `--output-fields`.
- dmsetup(8) mit `status --target thin-pool`.
- setpriv(1) bzw. `SysProcAttr.Credential`.

## Trade-offs & Alternativen
- **R-2035:** Die Wahl fällt auf `SysProcAttr.Credential` in `execx` statt `setpriv`: kein zusätzliches Werkzeug,
  und das Zeitlimit trifft das Werkzeug selbst. Dabei entfallen `pam_limits` und die PAM-Umgebung des Zielnutzers;
  `HOME` und `USER` setzt der Agent selbst.
- **R-2036:** `dmsetup status --target thin-pool` statt `lvs`. Es zeigt nur aktive Pools, für die Sicht genügt das.
- **R-2038:** Das letzte Ergebnis bleibt mit Höchstalter im Prozess. Ein laufender Suchlauf wird nicht doppelt
  gestartet.

## Risiken & Rollback
Eine zu enge Unit-Direktive bricht den Tunnel oder einzelne Collector-Werkzeuge erst auf bestimmten Hosts. Deshalb
prüfen ein Szenario-Lauf (Tunnel) und die Collector-Matrix vor dem Merge (Kevin fragt das ab). Jede Task lässt sich
einzeln zurücknehmen.

## Doku-Impact
- Architektur bzw. Betrieb des Agenten DE+EN: der Absatz zur Sandbox der Units und zum Benutzerwechsel ohne
  `runuser`.
- Changelog.

## Offene Fragen
- Läuft vor dem Merge `scenario frp` (Tunnel) und die Collector-Matrix (Sammellauf)? Empfehlung: ja, beides. Das
  verlangt die Notiz zu R-2025.
