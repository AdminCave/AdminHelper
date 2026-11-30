# kern-agent-32 — Alter eines Backups, das in der Oberfläche von Nextcloud AIO startet

Roadmap: R-1837.

## Problem
Die App-Sicht `nextcloud_aio` (`apps/agent/internal/probe/app_nextcloud_aio.go`) erkennt ein laufendes Backup an der
Markierung `daily_backup_running` des täglichen Backups oder am laufenden Container `nextcloud-aio-borgbackup`.
`backup_age_s` kommt aber nur aus der Markierung. Ein Backup, das in der Oberfläche von AIO gestartet wird, legt keine
Markierung an: Es hat das Alter 0. Hängt es, warnt der Check `aio` (Regel `backup_age_s > 21600`) nie, und der
Status-Check ruht unbegrenzt.

## Ziel und Nicht-Ziele
- `backup_age_s` ist das Alter des laufenden Backups: das größere aus dem Alter der Markierung und der Laufzeit des
  Containers `nextcloud-aio-borgbackup` (`State.StartedAt` aus `docker inspect`, das die Sicht schon liest). Beim
  täglichen Backup entsteht die Markierung vor dem Start des Containers, das Ergebnis bleibt also wie bisher.
- Kein Backup, oder eine Startzeit, die sich nicht lesen lässt: wie bisher (0 bzw. nur die Markierung). Eine
  Startzeit in der Zukunft zählt wie die Markierung als 0.
- Nicht-Ziel: neue Felder, neue Regeln oder eine neue Version des Moduls; die Regel von sechs Stunden bleibt.

## Betroffene Komponenten und Dateien
agent: `internal/probe/app_nextcloud_aio.go`, `internal/probe/app_nextcloud_aio_test.go`. Doku: Docstring von
`apps/monitoring/app/catalog/modules/nextcloud_aio.py`, `docs/developer/agent.html` und `docs/admin/monitoring.html`
(DE + EN), `changelog.d/kern-agent-32.md`.

## Datenmodell / API / Migrationen
Keine. Das Feld `backup_age_s` bleibt, nur sein Wert ändert sich in diesem Fall.

## Externe Integrationen
`docker inspect` liefert `State.StartedAt` als RFC 3339 mit Nanosekunden; der Sensor `container`
(`sensor_local.go`) liest es schon so.

## Trade-offs und Alternativen
- Empfohlen: Startzeit des Containers, kein zusätzlicher Aufruf.
- Alternative: Alter der Logdatei des Backups im Volume lesen. Verworfen: ein Lesen im Container mehr und ein Pfad,
  den AIO jederzeit ändern kann.

## Risiken und Rollback
Ein Container `nextcloud-aio-borgbackup`, der lange läuft (etwa bei einem sehr großen ersten Backup), warnt jetzt
nach sechs Stunden; das ist der gewollte Fall. Rollback: Revert des Commits.

## Doku-Impact
Die Beschreibung der Sicht in der Entwicklerdoku und die Zeile von `nextcloud-aio` in der Monitoring-Doku nennen die
Quelle des Alters. `docs/admin/monitoring.html` ändern auch `feature/ops-19` und `feature/kern-monitoring-57`, an
anderen Stellen; die Doku-Task fährt nach deren Merge.

## Offene Fragen
Keine.
