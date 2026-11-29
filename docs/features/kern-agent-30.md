<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-30 — Agent: ein systemctl-Weg mit Ausgabe und Timeout

Roadmap: R-0705 (REF)

## Problem / Motivation
Der Linux-Agent ruft `systemctl` an zwei Stellen selbst auf. Der FRP-Sync (`internal/frpc/platform_linux.go`, `systemctl`)
hat seit R-0641 ein Timeout, verwirft aber die Ausgabe: ein fehlschlagender Aufruf meldet nur `exit status 1`, auch
wenn `frpc.service` mit `systemctl mask frpc` gesperrt ist, den Notaus, den `docs/admin/agent-deployment.html` nennt.
`service install` und `service uninstall` (`internal/service/service_linux.go`) rufen `daemon-reload`, `stop` und
`disable` über `exec.Command(...).Run()` ohne Timeout und ohne Ausgabe auf; `EnableTimer` hat einen dritten, eigenen
Timeout-Weg. Die Timer-Aktivierung an drei Stellen hat R-0641 schon auf `service.EnableTimer` zusammengelegt.

## Ziel & Nicht-Ziele
- Ziel: ein Paket `internal/systemd` (Linux) mit `Run(ctx, timeout, args...)` auf `execx.Run`. Ein Fehler trägt die
  Meldung von systemctl (stderr, gekürzt) hinter dem Exit-Status, bleibt per `errors.As` ein `*exec.ExitError` und
  meldet ein Timeout als `context.DeadlineExceeded`.
- FRP-Sync, `EnableTimer`, `Install` und `Uninstall` laufen darüber; jede systemctl-Zeile des Agents hat ein Timeout.
- Nicht-Ziel: die lesenden systemctl-Aufrufe des Monitorings (`internal/monitor/services_linux.go`, schon über
  `runWithTimeout`), FreeBSD (`service`/rc.d), Windows; die deutschen Meldungen von `service install` (Altbestand).

## Betroffene Komponenten & Dateien
`apps/agent/internal/systemd/` (neu), `apps/agent/internal/frpc/platform_linux.go`, `apps/agent/internal/service/service_linux.go`
samt Tests; Doku `docs/admin/agent-deployment.html` (DE+EN), `changelog.d/kern-agent-30.md`.

## Datenmodell / API / Migrationen
Keine. Kein Wire-Format, keine Server-API.

## Externe Integrationen
systemctl(1): Fehlermeldungen auf stderr, `is-active` mit Exit-Codes > 0 für jeden Zustand außer aktiv.

## Trade-offs & Alternativen
- `CombinedOutput` statt stderr aus `ExitError.Stderr`: `execx.Run` nutzt `Output()`, das stderr in
  `ExitError.Stderr` sammelt; so bleibt ein Exec-Weg (WaitDelay, Timeout-Semantik). Empfehlung: execx.
- Eigenes Paket statt Helfer in `frpc`: `service` und `frpc` brauchen ihn beide, `service` importiert `frpc` nicht.

## Risiken & Rollback
Verhalten bleibt gleich bis auf längere Fehlermeldungen und ein Timeout bei install/uninstall. Rollback: Revert.

## Doku-Impact
`agent-deployment.html` DE+EN: beim Notaus `systemctl mask frpc` nennt das Agent-Log die Meldung von systemctl.
Changelog unter `### Changed`.

## Offene Fragen
Keine.
