# kern-agent-36: Agent-Identität, Paket-Upgrade, Dienst und Health-Gate

Roadmap: R-1960, R-2021, R-2022, R-2023, R-2026, R-2027, R-2149, R-2151, R-2155 (Projekt-Audit 2026-12-09, von
Kevin 2026-12-09 angenommen).

## Problem / Motivation
- **R-1960:** `enroll.Submit` prüft die Antwort des Issuers nur darauf, dass `fullchain` und `chain` nicht leer sind
  (`internal/enroll/enroll.go:124`). `Store` ersetzt danach die funktionierende Identität. Eine fehlerhafte
  200-Antwort (kein PEM, ein Zertifikat zu einem anderen Schlüssel) legt den Agenten still, bis er neu provisioniert
  wird.
- **R-2149:** Der Commit der Identität besteht aus drei Renames (`stageIdentity`, `enroll.go:269`). Bricht der
  Prozess zwischen ihnen ab, löscht `RemoveStaleTemps` beim nächsten Start genau die Dateien, mit denen sich der
  Commit vollenden ließe. Zurück bleibt ein neuer Schlüssel mit altem Zertifikat.
- **R-2021:** Bei einem Upgrade stoppt das deb-`prerm` schon `frpc.service` und den Timer (`deb/DEBIAN/prerm:13`).
  Bricht das Upgrade vor `postinst` ab, bleibt der Host über AdminHelper unerreichbar. Das rpm-Paket ist bereits
  korrigiert (`%preun` tut beim Upgrade nichts, `%posttrans` startet neu).
- **R-2022:** Das Health-Gate des Windows-Selbst-Updates wertet „ein Zyklus ist beendet“ und nicht das Ergebnis
  (`cmd/adminhelper-agent/run_windows.go:24`; `cycle` verwirft den Fehler von `runOnce`, `run.go:34`). Ein Release,
  dessen Sync und Push immer scheitern, gilt als gesund und wird behalten.
- **R-2023:** `service uninstall` lässt unter Linux und FreeBSD den Tunnel (frpc) laufen. Unter Linux löscht es
  außerdem die Unit-Dateien, die dem Paket gehören, und meldet Erfolg, obwohl Schritte scheitern
  (`internal/service/service_linux.go:52`). Das nächste Paket-Upgrade aktiviert den Timer wieder.
- **R-2155:** `service install` unter FreeBSD überschreibt das Binary an Ort und Stelle (`os.WriteFile`,
  `service_freebsd.go:61`). Ein Abbruch hinterlässt ein halbes Binary, das der Cron-Eintrag startet.
- **R-2026:** Die Kette Dienst → abgelöster Helfer → Tausch → Health → Rollback läuft nirgends Ende zu Ende auf
  Windows. Die Unit-Tests prüfen die Glieder einzeln, mit Fakes (`internal/selfupdate/apply_windows.go:187`).
- **R-2027:** In den Agent-Tests warten Stellen mit 2 s Frist auf eine Bedingung (`run_test.go:77` u. a.). Das
  widerspricht `.claude/rules/testing.md` („mindestens 30 s“) und wackelt auf belasteten Runnern.
- **R-2151:** Die Root-Command setzt weder `SilenceUsage` noch `SilenceErrors` (`cmd/adminhelper-agent/main.go:58`).
  Jeder Betriebsfehler druckt die Usage und die Meldung doppelt; unter dem Timer landet das alle 5 min im Journal.

## Ziel & Nicht-Ziele
Ziel: Jede Zeile ist mit einem Test behoben, der den Fund zeigt.

Nicht-Ziele:
- Unit-Pfad `/usr/lib/systemd/system` (R-2152), Timer-Kommentare (R-2153) und `execx` (R-2150): Diese Zeilen
  überschneiden sich mit `feature/kern-agent-38` und fahren in kern-agent-37.
- Rotationspfad des Release-Schlüssels (R-2154): Das ist eine Frage an Kevin, die Zeile fährt in kern-agent-37.

## Betroffene Komponenten & Dateien
Nur `apps/agent` (Go) und die Agent-Doku:
- `internal/enroll/enroll.go` und `internal/enroll/renew.go` (R-1960, R-2149)
- `deb/DEBIAN/prerm` und `deb/DEBIAN/postinst` (R-2021)
- `internal/service/service_linux.go` und `internal/service/service_freebsd.go` (R-2023, R-2155)
- `cmd/adminhelper-agent/run.go`, `run_windows.go` und eine neue plattformneutrale Datei für die Health-Entscheidung
  (R-2022)
- ein Windows-Test unter `internal/selfupdate/` (R-2026)
- die Testdateien mit 2-s-Fristen (R-2027)
- `cmd/adminhelper-agent/main.go` (R-2151)

## Datenmodell / API / Migrationen
Keine. Server, Wire-Format und Issuer-API bleiben, wie sie sind. Neu ist eine Marker-Datei im Identity-Verzeichnis,
die den angefangenen Commit festhält. Sie ist agent-intern und wird nach dem Commit gelöscht.

## Externe Integrationen
- Debian Policy, Ablauf der Maintainer-Skripte beim Upgrade: `prerm upgrade` → Entpacken → `postinst configure
  <alte-Version>` (https://www.debian.org/doc/debian-policy/ap-flowcharts.html). Beim Bau nachlesen.
- systemd `try-restart`.

## Trade-offs & Alternativen
- **R-1960:** Der Agent prüft, dass `fullchain` und `chain` als PEM-Zertifikate parsen, dass der öffentliche
  Schlüssel des Leaf-Zertifikats zum eigenen Schlüssel passt und dass das Leaf gegen `chain` verifiziert. Eine
  Prüfung des CN gegen die Server-ID bleibt draußen: Beim Enrollment kennt nur der Server die ID.
- **R-2149:** Nach dem Stagen und vor dem ersten Rename schreibt der Agent eine Commit-Marker-Datei (fsync) mit den
  drei Temp-Namen. Beim Start fährt `RemoveStaleTemps` einen Commit mit Marker zu Ende (Roll-forward) und löscht nur
  Temps ohne Marker. Die Alternative war eine einzige Datei für Schlüssel und Zertifikat; dafür müssten Format und
  Leser geändert werden (größerer Eingriff).
- **R-2021:** `prerm upgrade` stoppt nichts mehr. `postinst configure` mit alter Version (`$2` gesetzt) startet den
  Timer neu und frpc per `try-restart`, sonst wie bisher. Das ist dieselbe Semantik wie beim rpm.
- **R-2022:** `cycle` meldet sein Ergebnis. Gesund ist der Agent nach dem ersten Zyklus ohne Fehler; ein Zyklus,
  den Stop abbricht, zählt weiter nicht. Die Folge: Ist der Server während des Updates nicht erreichbar, rollt das
  Update zurück, und die Version kommt nach einer Wartezeit wieder dran (seit R-2470: 24 h, je Fehlschlag verdoppelt). Die alte Version funktioniert weiter.
- **R-2023:** Unter Linux stoppt und deaktiviert `service uninstall` den Timer und `frpc.service`. Unit-Dateien
  löscht es nicht mehr (sie gehören dem Paket). Scheitert ein Schritt, liefert es einen Fehler statt der
  Erfolgszeile. Unter FreeBSD stoppt es zusätzlich `adminhelper_frpc` und schaltet es ab. Dass das nächste
  Paket-Upgrade den Timer wieder einschaltet, verhindert T3: Beim Upgrade ruft `postinst` kein `enable` mehr auf.
- **R-2155:** Das Binary wird in eine Temp-Datei im Zielverzeichnis geschrieben, per fsync gesichert und
  umbenannt.
- **R-2026:** Ein Test mit `//go:build windows` registriert einen echten Dienst und spielt die Kette einmal mit
  Erfolg und einmal mit Rollback durch. Er läuft im CI-Job `agent-windows` (Admin-Rechte). Lokal lässt er sich
  nicht fahren; Beleg ist der grüne CI-Job.

## Risiken & Rollback
- R-1960, R-2149 und R-2022 berühren den Weg, auf dem der Agent seine Identität und Updates behält. Ein Fehler
  sperrt Agents aus. Deshalb gibt es je Task Tests mit Gegenprobe, `security` bei Risikopfad und den Sammellauf
  (Enrollment, Renew, upgrade_path).
- Paket-Skripte (R-2021): Der Sammellauf fährt `upgrade_path`.
- Jede Task ist ein einzelner Commit und lässt sich mit `git revert` zurücknehmen.

## Doku-Impact
`docs/admin/agent-deployment.html` (DE und EN): `service uninstall` unter Linux und FreeBSD, Paket-Upgrade.
CHANGELOG über `changelog.d/kern-agent-36.md`. `docs/developer/agent.html` bleibt unberührt (überschneidet sich mit
kern-agent-38).

## Offene Fragen
- R-2154 (nicht in diesem Zug): Wie soll der Release-Schlüssel rotiert werden? Empfehlung: Der Agent akzeptiert eine
  Liste gepinnter Schlüssel, heute mit einem Eintrag; die Rotation steht in `release.md`. Die Zeile fährt nach
  Kevins Antwort in kern-agent-37.
