# kern-agent-37 — Agent-Monitoring: Sammler robuster, Lastabwurf begrenzt, Kleinigkeiten

Zug aus dem Projekt-Audit 2026-12-09 (Abschnitte AGM, AGT): R-1961, R-1962, R-1963, R-1964, R-2028, R-2029,
R-2030, R-2031, R-2156, R-2157, R-2158, R-2159, R-2160, R-2153. Alle von Kevin am 2026-12-09 angenommen.

Nicht in diesem Zug (nach `tasks/kern-agent-39.md`): R-2150 (überlappt `execx.go` mit `feature/kern-agent-38`,
PR #792), R-2152 (ändert `apps/agent/build-deb.sh`, den Kevin einreiht), R-2154 (Frage an Kevin: Rotationspfad des
Release-Schlüssels), R-2021 (deb-Upgrade; soll mit R-2468 für rpm zusammen fahren, R-2468 wartet auf Kevin).

## Problem je Zeile

- **R-1961** `internal/monitor/temperatures.go:22-25`: gopsutil gibt bei einem einzelnen unlesbaren Sensor die
  übrigen Werte zusammen mit einem `*sensors.Warnings` zurück; der Sammler verwirft dann alles, ohne Logzeile.
- **R-2029** `temperatures.go:32-37`: `SensorKey` ist hwmon-Name plus Label; zwei NVMe-Laufwerke (oder zwei CPU-Sockel
  ohne Label) ergeben denselben Namen, der Server sieht eine Reihe statt zwei.
- **R-1962** `internal/monitor/scquery.go:100-121`, `services_windows.go:36`: das Dienste-Inventar liest die Etiketten
  der `sc query`-Ausgabe (`SERVICE_NAME:`, `STATE` …); ist die Ausgabe übersetzt, bleibt das Inventar leer, ohne Fehler.
- **R-1963** `internal/monitor/disks_other.go:11-28`, aufgerufen im Kernsammler `resources` (`report.go:82-87`):
  `disk.Usage` auf einem hängenden Netzlaufwerk kehrt nicht zurück; im langlebigen Windows-Dienst blockiert das jeden
  weiteren Lauf.
- **R-1964** `internal/monitor/loadgate.go:16-22`, `:103-105`: unter 10 % verfügbarem RAM wirft der Agent ab dem
  zweiten Lauf Plugins, Proben und Erkennung ab; ein Host, der dauerhaft so voll ist (Datenbank, ZFS), bekommt sie
  nie wieder.
- **R-2028** `internal/monitor/services_linux.go:49-50`: der Fehler von `systemctl list-unit-files` wird verworfen;
  `enabled_inactive` ist dann leer wie bei einem gesunden Host.
- **R-2030** `internal/monitor/system_linux.go:217-220`: `needs-restarting -r` läuft auf RPM-Hosts in jedem
  Fünf-Minuten-Lauf im Kernsammler, ohne Drossel.
- **R-2031** `internal/monitor/collector.go:209-230`: außerhalb von Linux zählen die Netzsummen jeden
  Nicht-Loopback-Adapter; unter Windows mit Hyper-V-vSwitch oder Teaming zählt derselbe Verkehr doppelt.
- **R-2156** `internal/monitor/smart.go:109-124`: ein `smartctl` je Gerät gleichzeitig, ohne Obergrenze.
- **R-2159** `collector.go:79`, `hostfacts.go:35`, `smart.go:101-103`: Kommentare belegen Verhalten mit überholten
  Ständen (gopsutil v4.26.5, 60-s-Budget).
- **R-2157** `internal/discovery/discovery.go:691-725`, `internal/monitor/plan.go:47-57`: der Agent prüft als root die
  Existenz der Marker-Pfade, die der Plan nennt, und meldet sie zurück (ein Existenz-Orakel für jeden Pfad); der
  gespeicherte Plan gilt ohne Höchstalter.
- **R-2158** `internal/monitor/send/send.go:51`: `serverID` steht unkodiert im Report-Pfad, im Plan-Pfad kodiert.
- **R-2160** `internal/opnsense/parse.go:375-385`: `"id": null` oder `""` ergibt den Dienstnamen `name[]`.
- **R-2153** `systemd/adminhelper-agent.timer:8`: `Persistent=true` wirkt nur mit `OnCalendar=`; Kommentare in
  `systemd/adminhelper-agent.service:11,18` verweisen auf eine „dynamic unit“ in `service_linux.go`, die es nicht gibt,
  `internal/httpclient/httpclient.go:27` auf ein `OnFailure`, das keine Unit setzt.

## Ziel und Nicht-Ziele

Ziel: jede Zeile behoben, mit Test (BUG: erst rot). Nicht-Ziele: neue Metriken, Änderungen am Report-Format über das
hinaus, was eine Zeile braucht, `report.go` (überlappt PR #792), Paketierung (`build-*.sh`).

## Ansatz und Trade-offs (Entscheidungen der Session)

- **R-1961:** Teilergebnis behalten, wenn der Fehler ein `*sensors.Warnings` ist, und einmal je Lauf mit Zahl der
  Warnungen loggen; ein anderer Fehler bleibt „keine Sensoren“.
- **R-2029:** doppelte Namen bekommen in Lesereihenfolge `_2`, `_3` … angehängt. gopsutil gibt das hwmon-Verzeichnis
  nicht heraus; ein eigener sysfs-Leser wäre stabiler über Neustarts (hwmon-Nummern können wandern), kostet aber eine
  zweite Implementierung. Empfehlung: Suffix, Grenze im Code-Kommentar.
- **R-1962:** Dienste über die Windows-Dienst-API (`golang.org/x/sys/windows`, `EnumServicesStatusEx`) statt über `sc
  query`; Status, Exit-Codes und Anzeigename kommen als Zahlen und Felder, unabhängig von der Sprache. Der
  plattformfreie Teil (`scServiceHealth`) bekommt eine strukturierte Liste statt Text, damit er weiter auf jedem OS
  getestet wird.
- **R-1963:** `disk.Usage` je Partition mit Frist in einer Goroutine; eine hängende Partition wird ausgelassen und
  bleibt im Prozess gemerkt, bis ihr Aufruf zurückkehrt (keine zweite Goroutine auf denselben Mount).
- **R-1964:** Lastabwurf mit Pflichtlauf: nach einer Stunde ununterbrochenen Abwurfs misst jeder vierte Lauf wieder
  alles (Plugins, Proben, Erkennung). Gilt für jeden Grund, nicht nur RAM. Alternative (Speicherdruck über PSI statt
  fester Grenze) misst besser, gibt es aber nicht auf jedem Kernel und nicht unter Windows.
- **R-2028:** schlägt `list-unit-files` fehl, fehlt `enabled_inactive` im Block (nicht leer) und es gibt eine Logzeile.
- **R-2030:** das Ergebnis von `needs-restarting -r` gilt eine Stunde (im Report-Zustand gemerkt, wie andere Zähler).
- **R-2031:** unter Windows zählen nur Hardware-Adapter (`MIB_IF_ROW2.InterfaceAndOperStatusFlags.HardwareInterface`
  über `GetIfTable2Ex`); ein Team- oder vSwitch-Adapter ist keiner, seine Mitglieder sind es. Andere Systeme wie bisher.
- **R-2156:** höchstens vier `smartctl` gleichzeitig (Semaphor).
- **R-2157:** Marker-Pfade unter privaten Bäumen (`/home`, `/root`, `/tmp`, `/var/tmp`, `/dev/shm`, `/run/user`,
  `/run/media`, `/var/lib/lxc`, `/var/lib/vz`, `/var/lib/machines`, `/var/lib/containers`,
  `/var/lib/docker/overlay2`, `/var/lib/docker/volumes`, `/var/lib/incus`, `/var/lib/lxd`, `/var/spool/cron`, `/var/mail`, `/proc/<pid>`, `/proc/self`, `/proc/thread-self`) lehnt
  der Agent ab (wie heute schon `\` und `:`), ebenso einen Pfad, dessen Link-Ziel dort liegt, und einen unter dem Link-Ziel eines Baums, der selbst ein Link ist; `/proc`, `/sys` und
  `/dev` bleiben sonst prüfbar, weil Katalog-Marker dort liegen (Entscheidung T9 im Ledger); der gespeicherte Plan gilt höchstens sieben Tage, danach laufen ohne neuen Plan keine
  Proben.
- **R-2158:** `url.PathEscape(serverID)` wie im Plan-Pfad.
- **R-2160:** leere oder `null`-ID ergibt den Namen ohne Klammern.
- **R-2153:** `Persistent=true` entfällt; die Kommentare nennen die echten Stellen (die Unit-Datei ist die einzige; der
  Exit-Code färbt die Unit rot, ein `OnFailure` gibt es nicht).

## Betroffene Dateien

`apps/agent/internal/monitor/`: `temperatures.go`, `scquery.go`, `services_windows.go`, `disks_other.go`,
`loadgate.go`, `services_linux.go`, `system_linux.go`, `collector.go`, neue `netphys_windows.go`/`netphys_other.go`,
`smart.go`, `hostfacts.go`, `plan.go`, `send/send.go`, je mit Tests; `apps/agent/internal/discovery/discovery.go`;
`apps/agent/internal/opnsense/parse.go`; `apps/agent/systemd/adminhelper-agent.{timer,service}`;
`apps/agent/internal/httpclient/httpclient.go` (nur Kommentar).

Kein Datenmodell, keine API, keine Migration. Report-Format: unverändert bis auf `enabled_inactive`, das bei einem
Fehler fehlt statt leer zu sein (der Monitoring-Dienst liest ein fehlendes Feld schon als „nicht erhoben“).

## Risiken und Rollback

Windows-Teile (R-1962, R-1963, R-2031) laufen nur im PR-Job `agent-windows`; eine falsche API-Nutzung zeigt sich dort.
R-2157 ist Risikopfad (`internal/discovery/*`), `security` je Task; ebenso `httpclient.go` in R-2153. Jede Task ist
einzeln zurücknehmbar.

## Doku-Impact

Agent-Monitoring-Doku DE+EN (Temperaturen, Lastabwurf, gespeicherter Plan, Marker-Pfade, Windows-Dienste) und
`changelog.d/kern-agent-37.md`, gebündelt in der Doku-Task.

## Offene Fragen

Keine aus Kevins Bereich; die Werte (vier smartctl, eine Stunde, sieben Tage, jeder vierte Lauf) sind
Implementierungsentscheidungen und stehen im Ledger unter `## Entscheidungen`.
