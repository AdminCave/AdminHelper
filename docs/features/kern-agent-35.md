# kern-agent-35 — Agent-CLI: Geheimnisse nicht als Argument

Roadmap: R-2024. R-2025 (systemd-Units) ist in `kern-agent-38` ausgegliedert: sie braucht vor dem Merge einen
Szenario-Lauf (Tunnel) und die Collector-Matrix, beides Kevins Entscheidung.

## Problem / Motivation
`adminhelper-agent provision --token <wert>` und `monitor init --api-key <wert>` nehmen das Geheimnis als
Argument. Es steht dann für die Dauer des Laufs in der Prozessliste und danach in der Shell-History. Die
stdin-Formen (`--token-stdin`, `--api-key-stdin`) gibt es seit Längerem; Paket-Hinweise, Installer und die
Desktop-App nutzen sie schon, die beiden Flags sind aber weiter gleichwertig dokumentiert und still.

## Ziel & Nicht-Ziele
- Ziel: `--token` und `--api-key` werden als veraltet markiert (cobra `MarkDeprecated`): ein Lauf mit ihnen
  funktioniert wie bisher, schreibt aber eine Warnzeile auf stderr; die Hilfe zeigt sie nicht mehr. Die Doku nennt
  nur noch die stdin-Form.
- Nicht-Ziel: die Flags entfernen (fremde Automatisierung und der Installer-Rückfall für alte Agenten nutzen sie
  noch, R-0861); `agent-install.sh` ändern.

## Betroffene Komponenten & Dateien
- `apps/agent/cmd/adminhelper-agent/main.go` (`provisionCmd`, `monitorInitCmd`)
- `apps/agent/cmd/adminhelper-agent/provision_cmd_test.go`, `monitor_init_test.go`
- `docs/admin/agent-deployment.html`, `docs/en/admin/agent-deployment.html` (CLI-Tabelle)
- `changelog.d/kern-agent-35.md`

## Datenmodell / API / Migrationen
Keine. Die CLI bleibt abwärtskompatibel; neu ist nur die Warnzeile.

## Trade-offs & Alternativen
Sofort entfernen bräche fremde Skripte ohne Vorwarnung; nur dokumentieren ließe den Lauf still. Warnen ist der
Schritt, den die Zeile vorschlägt.

## Risiken & Rollback
Ein Skript, das stderr als Fehler wertet, sieht die neue Zeile. Rollback: Commit zurücknehmen.

## Doku-Impact
CLI-Tabelle in `agent-deployment.html` DE+EN: `--token`/`--api-key` als veraltet, stdin-Form zuerst. Changelog.

## Offene Fragen
Keine.
