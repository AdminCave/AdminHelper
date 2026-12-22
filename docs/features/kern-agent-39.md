<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-39 — Agent: execx mit Schranken für Lesen, Ausgabe und Enkelprozesse

Roadmap: R-2150 (REF). R-2152, R-2154 und R-2021 fahren nicht mit (siehe unten).

## Problem / Motivation
`execx` ist der eine Weg, auf dem der Agent externe Werkzeuge startet (`apps/agent/internal/execx/execx.go`).
Drei Lücken (Projekt-Audit 2026-12-09, AGT-10):
- `runReader` liest über `StdoutPipe` (`execx.go:197`). `WaitDelay` wirkt erst in `cmd.Wait()` und schließt eine
  `StdoutPipe` nicht. Hält ein Enkelprozess außerhalb der getöteten Gruppe stdout offen, endet `read(out)` bzw. das
  `io.Copy` danach nie, auch nicht zur Zeitgrenze. Unter Windows ist `ownGroup` ein No-op (`execx_other.go`).
- `Run`, `RunEnv` und `RunAs` nehmen die ganze Ausgabe per `cmd.Output()` in den Speicher, ohne Obergrenze.
- Unter Windows tötet der Timeout nur den direkten Prozess; Enkel leben weiter.

Heute ist der einzige Aufrufer von `RunReader` `docker cp … -` (startet keine Kinder); jeder neue Aufrufer erbt die
Lücke.

## Ziel & Nicht-Ziele
- Ziel: `runReader` kehrt spätestens zur Zeitgrenze (plus `WaitDelay`) zurück, auch wenn ein Enkel stdout hält;
  `Run`/`RunEnv`/`RunAs` behalten höchstens eine feste Obergrenze an stdout und melden darüber `ErrOutputLimit`;
  unter Windows beendet der Abbruch den ganzen Prozessbaum (Job-Objekt mit Kill-on-Close, wie
  `internal/frpc/supervisor_windows.go`).
- Nicht-Ziele: `systemctl` mit absolutem Pfad (AGT-10 c; der Agent läuft als Dienst mit festem `PATH` der Unit, eine
  eigene Zeile wäre nötig, wenn gewünscht); Änderungen an `RunCapped*` (haben schon eine Grenze).

## Betroffene Komponenten & Dateien
`apps/agent/internal/execx/execx.go`, `execx_other.go`, neu `execx_windows.go`, `execx_test.go`.

## Datenmodell / API / Migrationen
Keine. Paket-API von `execx` bleibt; neu nur das Verhalten an den Grenzen.

## Externe Integrationen
Go `os/exec` (`StdoutPipe`, `WaitDelay`, `Cancel`), Windows Job Objects über `golang.org/x/sys/windows` (wie im
frpc-Supervisor).

## Trade-offs & Alternativen
- Lesen: `context.AfterFunc(ctx, out.Close)` schließt das Lese-Ende zur Zeitgrenze (Empfehlung). Alternative: Lesen
  in einer eigenen Goroutine mit `select`; hinterließe eine hängende Goroutine.
- Ausgabe-Grenze 16 MiB für `Run`/`RunEnv`/`RunAs`: großzügig für die Aufrufer (systemctl, Allowlist-Werkzeuge der
  Collector und Sonden), schützt vor einer Endlos-Ausgabe. Darüber `ErrOutputLimit` wie `RunCapped`.
- Windows: Job-Objekt je Aufruf statt Prozessgruppe. Der Prozess wird nach `Start` zugewiesen (kurzes Fenster, in dem
  ein Enkel schon entstehen könnte); `CREATE_SUSPENDED` wäre dicht, braucht aber eigenes Resume über die Thread-ID,
  die `os/exec` nicht liefert. Empfehlung: Zuweisung nach `Start`, wie im Supervisor.

## Risiken & Rollback
Eine zu kleine Grenze schnitte legitime Ausgaben ab (Aufrufer geprüft, keiner erwartet über einige MiB). Das
Job-Objekt darf den Agenten selbst nicht einschließen. Rollback: Revert der Task-Commits.

## Doku-Impact
Keine Seite unter `docs/` beschreibt `execx`; nur `changelog.d/kern-agent-39.md`.

## Nicht im Zug
- R-2152 (Units nach `/usr/lib/systemd/system`): ändert die Upgrade-Skripte, die auch R-2021 ändert; fährt mit R-2021
  zusammen (Abhängigkeit AGT-02), im nächsten Zug.
- R-2154 (Rotationspfad des Release-Schlüssels): Frage an Kevin offen.
- R-2021 (deb-Upgrade stoppt Tunnel im prerm): wartet auf Kevins Ja zu R-2468.
