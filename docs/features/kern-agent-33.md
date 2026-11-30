# kern-agent-33 — `service install` nur noch für Windows und FreeBSD

Roadmap: R-0707 (Kevin 2026-11-30: angenommen, Linux-Weg entfernen)

## Problem / Motivation
Unter Linux schreibt `adminhelper-agent service install` eigene systemd-Units nach `/etc/systemd/system` und kopiert
das Binary nach `/usr/local/bin`. Das ist ein zweiter Installationsweg neben den Paketen (deb/rpm) und
`scripts/agent-install.sh`: ohne `frpc.service`, mit einer Unit-Kopie im Go-Code
(`serviceUnitText`, nur über `TestServiceUnitMatchesPackagedUnit` gegen `apps/agent/systemd/` gehalten) und mit
einem Binary, das `os.WriteFile` an Ort und Stelle schreibt. Die Admin-Doku nennt den Befehl nur für Windows und
FreeBSD, die README noch für Linux.

## Ziel & Nicht-Ziele
- Ziel: Unter Linux bricht `service install` mit einer Meldung ab, die auf die Pakete und
  `scripts/agent-install.sh` verweist, und ändert nichts am Host. Windows und FreeBSD bleiben unverändert.
- Nicht-Ziel: `service uninstall` unter Linux (bleibt), die Units der Pakete, `EnableTimer`.

## Betroffene Komponenten & Dateien
- `apps/agent/internal/service/service_linux.go` (`Install`, `serviceUnitText` entfällt)
- `apps/agent/internal/service/service_linux_test.go` (Drift-Test entfällt mit dem Zwilling; neuer Test der Ablehnung)
- Doku: `README.md`, `docs/admin/agent-deployment.html`, `docs/en/admin/agent-deployment.html`,
  `docs/developer/agent.html`, `docs/en/developer/agent.html`, `changelog.d/kern-agent-33.md`

## Datenmodell / API / Migrationen
Keine. Die CLI behält den Befehl; unter Linux endet er mit Exit ungleich 0.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
- Units per `go:embed` aus `apps/agent/systemd/` teilen, `frpc.service` dazu, Binary atomar: zwei Wege bleiben,
  mehr Code und Tests. Kevin hat sich am 2026-11-30 für das Entfernen entschieden.

## Risiken & Rollback
Wer Linux-Hosts bisher per `service install` eingerichtet hat, behält seine Units (der Befehl entfernt nichts);
`service uninstall` räumt sie weiter ab. Rollback: Revert des Task-Commits.

## Doku-Impact
README (Schnellstart und Befehlstabelle), Befehlstabelle der Admin-Doku und die Entwickler-Doku des Agents (DE+EN),
Changelog.

## Offene Fragen
Keine.
