# kern-agent-32 — Alter eines Backups aus der Oberfläche von Nextcloud AIO — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-32 · Review: am Ende
Spec: docs/features/kern-agent-32.md (Roadmap R-1837)
Heavy: linux-full — apps/agent (Sensor nextcloud_aio)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — nextcloud_aio: backup_age_s auch aus der Startzeit von nextcloud-aio-borgbackup (R-1837)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_nextcloud_aio.go, apps/agent/internal/probe/app_nextcloud_aio_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @20f2c1872 2026-11-30T01:42:20+01:00
Review: am Ende (Branch-Review)
Änderung: Läuft `nextcloud-aio-borgbackup`, zählt seine Laufzeit seit `State.StartedAt` als Alter des Backups; `backup_age_s` ist das größere aus ihr und dem Alter der Markierung, nie unter 0, eine unlesbare Startzeit zählt nicht. Test: Backup aus der Oberfläche ohne Markierung meldet die Laufzeit des Containers (erst rot), tägliches Backup bleibt beim Alter der Markierung, Startzeit in der Zukunft gibt 0.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/probe/
Doku: → T2

### T2 — Doku: Quelle des Backup-Alters, Changelog (R-1837)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/catalog/modules/nextcloud_aio.py, docs/developer/agent.html, docs/en/developer/agent.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/kern-agent-32.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @b163fc0d9 2026-11-30T01:47:31+01:00
Review: am Ende (Branch-Review)
Änderung: Docstring des Moduls, Entwicklerdoku und Monitoring-Doku nennen die Startzeit von `nextcloud-aio-borgbackup` als zweite Quelle von `backup_age_s`. Changelog ohne Umlaute. Vorher `origin/main` hineinmergen, sobald ops-19 und kern-monitoring-57 gemergt sind (dieselbe Seite).
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_catalog_nextcloud_aio.py
Doku: diese Task
Abhängt von: T1

## Entscheidungen
- T2: Die Zeile von nextcloud-aio in docs/admin/monitoring.html liegt fern der Stellen, die ops-19 und kern-monitoring-57 ändern; `git merge-tree` gegen origin/main ist sauber, daher kein Warten auf deren Merge.
